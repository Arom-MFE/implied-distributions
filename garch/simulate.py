"""One trade date: the variance state, the shock pool, the paths from the next session on, and each row's values."""
import numpy as np

from garch import model, shocks

DAILY_COLUMNS = [
    "asof_date", "fit_date", "close", "log_return", "variance", "next_variance", "pool_size", "raw_pool_mean",
    "raw_pool_sd", "kappa", "persistence", "bandwidth",
]


def generator(seed: int, trade_date) -> np.random.Generator:
    """A generator from the seed and the trade date alone, so a date's draws depend on nothing else."""
    return np.random.default_rng([seed, int(trade_date.strftime("%Y%m%d"))])


def day_state(task: dict) -> tuple:
    """(daily state row, shocks of the date): the filter from the fit window's first return through the trade date."""
    fit, returns = task["fit"], task["returns"]
    params = {name: fit[name] for name in model.PARAMETERS}
    variances = model.variances(returns - params["mu"], params, fit["start_variance"])
    raw = shocks.raw_shocks(returns, params["mu"], variances[:-1])
    pool = shocks.standardized(raw)
    historical = task["settings"]["shocks"] == shocks.HISTORICAL
    kappa = shocks.kappa(pool) if historical else shocks.NORMAL_KAPPA
    persistence = model.persistence(params, kappa)
    if not persistence < 1:
        raise ValueError(f"trade date {task['trade_date']}: persistence {persistence!r} with fit date "
                         f"{fit['fit_date']} is not below 1")
    distribution = shocks.distribution(task["settings"]["shocks"], pool, task["settings"]["density_grid_step"])
    state = {
        "asof_date": task["trade_date"], "fit_date": fit["fit_date"], "close": task["close"],
        "log_return": float(returns[-1]), "variance": float(variances[-2]), "next_variance": float(variances[-1]),
        "pool_size": len(pool) if historical else 0, "raw_pool_mean": float(raw.mean()), "raw_pool_sd": float(raw.std()),
        "kappa": kappa, "persistence": persistence,
        "bandwidth": distribution["bandwidth"] if historical else np.nan,
    }
    return state, distribution


def draw(rng, distribution: dict, paths: int) -> np.ndarray:
    """One shock per path: from the pool with replacement, or standard normal."""
    if distribution["kind"] == shocks.NORMAL:
        return rng.standard_normal(paths)
    pool = distribution["pool"]
    return pool[rng.integers(0, len(pool), size=paths)]


def values_at(distribution: dict, mu: float, total, sigma, target: float) -> tuple:
    """(chance, density) of the summed log return at target: averages over paths of G(y) and g(y) / sigma, last day."""
    y = (target - mu - total) / sigma
    return float(np.mean(shocks.chance_below(distribution, y))), float(np.mean(shocks.density_at(distribution, y) / sigma))


def _row_values(distribution: dict, mu: float, total, sigma, targets: dict, rows) -> dict:
    """u, density, q_forward and q_spot of the rows at one distance, each target computed once."""
    found = {}

    def at(target):
        if target not in found:
            found[target] = values_at(distribution, mu, total, sigma, target)
        return found[target]

    values = {}
    for row in rows:
        u, density = at(float(targets["close_target"][row]))
        forward = float(targets["forward_target"][row])
        values[row] = (u, density, at(forward)[0] if np.isfinite(forward) else np.nan, at(0.0)[0])
    return values


def path_values(task: dict, distribution: dict, next_variance: float) -> dict:
    """Arrays u, density, q_forward, q_spot of the task's targets, from the paths of the date's generator."""
    targets, settings = task["targets"], task["settings"]
    params = {name: task["fit"][name] for name in model.PARAMETERS}
    distances = np.asarray(targets["distance"], dtype=int)
    by_distance = {int(h): np.flatnonzero(distances == h).tolist() for h in np.unique(distances)}
    found = {}
    if 1 in by_distance:
        # distance one needs no path: every path has R = 0 and the next session's variance
        found.update(_row_values(distribution, params["mu"], 0.0, float(np.sqrt(next_variance)), targets, by_distance[1]))
    longest = int(distances.max()) if len(distances) else 0
    if longest > 1:
        rng = generator(settings["seed"], task["trade_date"])
        total = np.zeros(settings["paths"])
        variance = np.full(settings["paths"], next_variance)
        for steps in range(1, longest):
            residuals = np.sqrt(variance) * draw(rng, distribution, settings["paths"])
            total = total + params["mu"] + residuals
            variance = model.next_variances(params, residuals, variance)
            # after h - 1 steps: each path's summed return so far and its sigma for day h
            if steps + 1 in by_distance:
                found.update(_row_values(distribution, params["mu"], total, np.sqrt(variance), targets,
                                         by_distance[steps + 1]))
    ordered = [found[row] for row in range(len(distances))]
    return {name: np.array([values[index] for values in ordered], dtype=float)
            for index, name in enumerate(("u", "density", "q_forward", "q_spot"))}


def date_result(task: dict) -> dict:
    """The daily state of a trade date and, when it has targets, their values."""
    state, distribution = day_state(task)
    values = path_values(task, distribution, state["next_variance"]) if task["targets"] is not None else None
    return {"trade_date": task["trade_date"], "state": state, "values": values}
