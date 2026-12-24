"""Store and read a study's block results beside the evaluation sources: one folder per block, CSV tables and a spec."""
import json
from pathlib import Path

import pandas as pd

from correction import store
from evaluation import store as evaluation_store


def folder_name(source_run: str, study_name: str) -> str:
    """The folder name of a study: the density run, an underscore, the study name."""
    return store.source_name(source_run, study_name)


def study_folder(output_dir, evaluation_name: str, name: str) -> Path:
    """<output_dir>/evaluation/<evaluation_name>/<name>."""
    return evaluation_store.source_folder(output_dir, evaluation_name, name)


def is_source(folder) -> bool:
    """True when folder holds stored rows of any roots folder, so it belongs to a source and not to a study."""
    return any(path.is_dir() for path in (Path(folder) / evaluation_store.ASSET).glob(f"*/{evaluation_store.NAME}"))


def _differing_keys(stored: dict, new: dict) -> list:
    """Keys whose values differ between two spec args, or that only one holds."""
    return sorted(key for key in stored.keys() | new.keys()
                  if key not in stored or key not in new or stored[key] != new[key])


def check_spec(output_dir, evaluation_name: str, name: str, block_args: list) -> None:
    """Raise one ValueError naming each stored block, of (block, args) pairs, whose spec args differ from args."""
    problems = []
    for block, args in block_args:
        folder = evaluation_store.block_folder(output_dir, evaluation_name, name, block)
        if not folder.is_dir():
            continue
        stored = json.loads((folder / evaluation_store.SPEC_FILE).read_text())["args"]
        # a JSON round trip turns tuples into lists, as the stored args have them
        differing = _differing_keys(stored, json.loads(json.dumps(args)))
        if differing:
            problems.append(f"block {block[0]} to {block[1]} in {folder}: {', '.join(differing)}")
    if problems:
        raise ValueError(
            f"{name} holds blocks stored with other settings; choose another study name or the stored settings:\n  "
            + "\n  ".join(problems)
        )


def write_block(output_dir, evaluation_name: str, name: str, block, tables: dict, spec: dict) -> Path:
    """Write each (file name, frame) of tables and the spec into the block folder, replacing it whole."""
    part = evaluation_store.open_block(output_dir, evaluation_name, name, block)
    for file_name, frame in tables.items():
        evaluation_store.write_table(part, file_name, frame)
    evaluation_store.write_block_spec(part, spec)
    return evaluation_store.close_block(output_dir, evaluation_name, name, block)


def load_block(output_dir, evaluation_name: str, name: str, block) -> dict:
    """One stored block: {"spec": the args of its spec, "tables": {file name: frame} for every CSV}."""
    folder = evaluation_store.block_folder(output_dir, evaluation_name, name, block)
    if not folder.is_dir():
        raise ValueError(f"no results for block {block!r} of {name}: {folder} does not exist")
    args = json.loads((folder / evaluation_store.SPEC_FILE).read_text())["args"]
    tables = {path.name: pd.read_csv(path) for path in sorted(folder.glob(f"*{evaluation_store.CSV_SUFFIX}"))}
    return {"spec": args, "tables": tables}
