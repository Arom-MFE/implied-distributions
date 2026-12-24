"""Store and read the row tables, one Parquet file per session, and write and read each block's results."""
import json
import re
import shutil
from pathlib import Path

import pandas as pd

from datapull import storage, trading_calendar
from datapull.roots import SETTLEMENT, UNDERLYING
from evaluation import rows

EVALUATION_FOLDER = "evaluation"
# joins the roots of an evaluation in its folder name
ROOTS_SEPARATOR = "_"
ASSET = "options"
NAME = "rows"
METHOD = "evaluation.rows.build"
NAME_PATTERN = r"[a-z0-9_]+"
LOGNORMAL_SUFFIX = "_lognormal"
RESULTS_FOLDER = "results"
PART_SUFFIX = ".part"
OLD_SUFFIX = ".old"
SPEC_FILE = "_spec.json"
COVERAGE_FILE = "coverage.csv"
MEASURES_FILE = "measures.csv"
BUCKETS_FILE = "bucket_shares.csv"
COMPARISON_PREFIX = "against_"
CSV_SUFFIX = ".csv"
# CSV gives these columns back as object and float, so they are typed again on reading
READ_TYPES = {"inside_range": "boolean", "buckets": "Int64"}


def source_name(source_run: str, source: str) -> str:
    """The folder name of a source: the density run for fitted, the run plus _lognormal for lognormal."""
    if source == rows.FITTED:
        return source_run
    if source == rows.LOGNORMAL:
        return source_run + LOGNORMAL_SUFFIX
    raise ValueError(f"source must be one of {rows.SOURCES}, got {source!r}")


def source_folder(output_dir, evaluation_name: str, source_name: str) -> Path:
    """<output_dir>/evaluation/<evaluation_name>/<source_name>; both names lowercase letters, digits and underscores."""
    for label, value in (("evaluation name", evaluation_name), ("source name", source_name)):
        if not isinstance(value, str) or not re.fullmatch(NAME_PATTERN, value):
            raise ValueError(f"{label} must be lowercase letters, digits and underscores, got {value!r}")
    return Path(output_dir) / EVALUATION_FOLDER / evaluation_name / source_name


def roots_problems(roots, index_symbol) -> list:
    """Problems with the option roots of an evaluation of index_symbol; empty when the list is valid."""
    if not isinstance(roots, list) or not roots or not all(isinstance(root, str) and root for root in roots):
        return [f"roots must be a non-empty list of option roots as text, got {roots!r}"]
    problems = []
    repeated = sorted({root for root in roots if roots.count(root) > 1})
    if repeated:
        problems.append(f"roots given more than once: {repeated}")
    for root in dict.fromkeys(roots):
        if ROOTS_SEPARATOR in root:
            problems.append(f"root {root!r} holds {ROOTS_SEPARATOR!r}, which joins the roots in a folder name")
        if root not in SETTLEMENT or root not in UNDERLYING:
            problems.append(f"root {root!r} has no settle type or index; known roots are {sorted(SETTLEMENT)}")
            continue
        if SETTLEMENT[root] != rows.SCORED_SETTLE:
            problems.append(
                f"root {root} settles {SETTLEMENT[root]}; the evaluation scores {rows.SCORED_SETTLE} contracts only, "
                f"because an AM root settles on the opening print, which is not stored"
            )
        if UNDERLYING[root] != index_symbol:
            problems.append(f"root {root} settles on the index {UNDERLYING[root]}, not on {index_symbol!r}")
    return problems


def table_order(roots: list) -> list:
    """The roots in the order of the root table SETTLEMENT; raise on a root the table does not hold."""
    unknown = [root for root in roots if root not in SETTLEMENT]
    if unknown:
        raise ValueError(f"roots {unknown} are not in the root table; known roots are {sorted(SETTLEMENT)}")
    return [root for root in SETTLEMENT if root in roots]


def roots_folder(roots: list) -> str:
    """The folder name of a roots list: the roots in table order joined with "_", e.g. SPXW_SPXPM_SPXQ."""
    return ROOTS_SEPARATOR.join(table_order(roots))


def stored_roots(output_dir, evaluation_name: str, source_name: str) -> list:
    """The roots whose rows a source of an evaluation holds, read from its one roots folder."""
    options = source_folder(output_dir, evaluation_name, source_name) / ASSET
    found = sorted(path.parent.name for path in options.glob(f"*/{NAME}") if path.is_dir())
    if not found:
        raise ValueError(f"{options} holds no rows folder; run scripts/run_evaluation.py with EVALUATION_NAME "
                         f"{evaluation_name} first")
    if len(found) > 1:
        raise ValueError(f"{options} holds rows under {len(found)} roots folders {found}, where one is expected; "
                         f"one evaluation name holds one roots set, see scripts/run_evaluation.py")
    return found[0].split(ROOTS_SEPARATOR)


def check_one_roots_set(output_dir, evaluation_name: str, roots: list) -> None:
    """Raise when any source folder of the evaluation already holds rows under a roots folder other than roots'."""
    wanted = roots_folder(roots)
    folder = Path(output_dir) / EVALUATION_FOLDER / evaluation_name
    others = sorted({path.parent.name for path in folder.glob(f"*/{ASSET}/*/{NAME}")
                     if path.is_dir() and path.parent.name != wanted})
    if others:
        raise ValueError(
            f"evaluation {evaluation_name} already holds rows under the roots folder {', '.join(others)} in {folder}, "
            f"so it cannot also hold {wanted}; one evaluation name holds one roots set: choose another EVALUATION_NAME"
        )


def spec_problem(folder, asset: str, symbol: str, name: str, spec: dict) -> list:
    """What storage.ensure_spec would refuse, read only: the stored spec when it differs from spec; empty otherwise."""
    try:
        stored = storage.read_spec(folder, asset, symbol, name)
    except FileNotFoundError:
        return []
    # the same JSON round trip ensure_spec makes, so tuples and lists compare as they are stored
    requested = json.loads(json.dumps(spec, sort_keys=True))
    if stored == requested:
        return []
    return [
        f"settings differ from the ones {Path(folder) / asset / symbol / name} was written with:\n"
        f"stored:    {json.dumps(stored, sort_keys=True)}\nrequested: {json.dumps(requested, sort_keys=True)}"
    ]


def rules_spec(spec_args: dict) -> dict:
    """The spec saved with a source's rows."""
    return {"method": METHOD, "args": spec_args}


def rules_problem(output_dir, evaluation_name: str, source_name: str, roots: list, spec_args: dict) -> list:
    """What ensure_rules would refuse, read only; empty when the stored rules match or none are stored."""
    folder = source_folder(output_dir, evaluation_name, source_name)
    return spec_problem(folder, ASSET, roots_folder(roots), NAME, rules_spec(spec_args))


def ensure_rules(output_dir, evaluation_name: str, source_name: str, roots: list, spec_args: dict) -> None:
    """Save the rules with the source's rows on first use; raise if they differ from the stored ones."""
    folder = source_folder(output_dir, evaluation_name, source_name)
    storage.ensure_spec(folder, ASSET, roots_folder(roots), NAME, rules_spec(spec_args))


def write_rows(output_dir, evaluation_name: str, source_name: str, roots: list, table) -> int:
    """Write one file per asof_date under the roots folder, replacing any stored one; returns the sessions written."""
    folder = source_folder(output_dir, evaluation_name, source_name)
    written = 0
    for day, session_rows in table.groupby("asof_date", sort=False):
        storage.write(folder, session_rows.reset_index(drop=True), ASSET, roots_folder(roots), NAME, day,
                      overwrite=True)
        written += 1
    return written


def load_rows(output_dir, evaluation_name: str, source_name: str, roots: list, start, end, columns=None,
              filters=None):
    """Stored rows of the roots folder from start to end in date order; columns and filters go to read_parquet."""
    folder = source_folder(output_dir, evaluation_name, source_name)
    return storage.load(folder, ASSET, roots_folder(roots), NAME, start, end, columns, filters)


def block_folder(output_dir, evaluation_name: str, source_name: str, block) -> Path:
    """<source_folder>/results/<start>_<end>, both dates of the block as YYYY-MM-DD."""
    start, end = (trading_calendar.parse_date(day).isoformat() for day in block)
    return source_folder(output_dir, evaluation_name, source_name) / RESULTS_FOLDER / f"{start}_{end}"


def _part_folder(final: Path) -> Path:
    """The folder a block is written into before it is renamed into place."""
    return final.with_name(final.name + PART_SUFFIX)


def _check_removable(folder: Path, results_folder: Path) -> None:
    """Raise unless folder is a real folder directly inside results_folder."""
    if folder.is_symlink() or not folder.is_dir() or folder.resolve().parent != results_folder.resolve():
        raise ValueError(f"refusing to remove {folder}: only a folder directly inside {results_folder} may be removed")


def _remove_folder(folder: Path, results_folder: Path) -> None:
    """Remove folder and everything in it; raise unless it is a real folder directly inside results_folder."""
    _check_removable(folder, results_folder)
    shutil.rmtree(folder)


def _remove_leftover(folder: Path, results_folder: Path, reason: str) -> None:
    """Remove a folder left by a stopped run: the guard first, then a printed line with reason, then the removal."""
    _check_removable(folder, results_folder)
    print(f"removing {folder}: {reason}")
    shutil.rmtree(folder)


def open_block(output_dir, evaluation_name: str, source_name: str, block) -> Path:
    """Make an empty .part folder for a block, removing one left by a stopped run; returns it."""
    final = block_folder(output_dir, evaluation_name, source_name, block)
    part = _part_folder(final)
    if part.exists():
        _remove_leftover(part, source_folder(output_dir, evaluation_name, source_name) / RESULTS_FOLDER,
                         "left by a run that stopped before the block was complete")
    part.mkdir(parents=True)
    return part


def close_block(output_dir, evaluation_name: str, source_name: str, block) -> Path:
    """Replace the block folder by its complete .part folder; returns the block folder."""
    final = block_folder(output_dir, evaluation_name, source_name, block)
    part = _part_folder(final)
    old = final.with_name(final.name + OLD_SUFFIX)
    results_folder = source_folder(output_dir, evaluation_name, source_name) / RESULTS_FOLDER
    if not part.is_dir():
        raise ValueError(f"{part} does not exist; open_block must come before close_block")
    if old.exists():
        _remove_leftover(old, results_folder, "left by a run that stopped while replacing the block")
    replacing = final.exists()
    if replacing:
        _check_removable(final, results_folder)
        final.rename(old)
    # a reader sees the old block or the new one, never a half-written one; it is missing only between the two renames
    part.rename(final)
    if replacing:
        _remove_folder(old, results_folder)
    return final


def comparison_file(other_name: str) -> str:
    """File name of a block's comparison against the source other_name."""
    return f"{COMPARISON_PREFIX}{other_name}{CSV_SUFFIX}"


def _read_table(file_path) -> pd.DataFrame:
    """One results CSV with inside_range as nullable bool and buckets as nullable int where present."""
    frame = pd.read_csv(file_path)
    return frame.astype({column: kind for column, kind in READ_TYPES.items() if column in frame})


def _comparison(folder: Path, args: dict):
    """The fitted source's comparison against its lognormal source, or None when the folder has none."""
    if args["source"] != rows.FITTED:
        return None
    file_path = folder / comparison_file(source_name(args["source_run"], rows.LOGNORMAL))
    return _read_table(file_path) if file_path.is_file() else None


def load_block(output_dir, evaluation_name: str, source_name: str, block) -> dict:
    """One block's results: spec (the args of _spec.json), coverage, measures, bucket_shares and comparison or None."""
    folder = block_folder(output_dir, evaluation_name, source_name, block)
    if not folder.is_dir():
        raise ValueError(
            f"no results for block {block!r} of {source_name}: {folder} does not exist; add the block to BLOCKS in "
            f"scripts/run_evaluation.py and run it"
        )
    args = json.loads((folder / SPEC_FILE).read_text())["args"]
    return {
        "spec": args, "coverage": _read_table(folder / COVERAGE_FILE),
        "measures": _read_table(folder / MEASURES_FILE), "bucket_shares": _read_table(folder / BUCKETS_FILE),
        "comparison": _comparison(folder, args),
    }


def write_table(folder, file_name: str, frame) -> None:
    """Write frame as CSV with no index; floats keep their full precision."""
    frame.to_csv(Path(folder) / file_name, index=False)


def write_block_spec(folder, spec: dict) -> None:
    """Write the record of what a block's results depend on as _spec.json, with sorted keys."""
    (Path(folder) / SPEC_FILE).write_text(json.dumps(spec, sort_keys=True, indent=2) + "\n")
