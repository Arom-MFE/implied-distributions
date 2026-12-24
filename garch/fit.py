"""One GJR-GARCH(1,1) fit by Gaussian quasi-likelihood with the arch library, checked against the package's own filter."""
import math

import arch
import numpy as np
from arch import arch_model

from garch import model, shocks

LIBRARY = "arch"
# the library is fitted on returns in percent, where its optimizer is well scaled
PERCENT = 100.0
# largest relative difference allowed between the library's variances and the own filter's
FILTER_TOLERANCE = 1e-8
LIBRARY_NAMES = {"mu": "mu", "omega": "omega", "alpha": "alpha[1]", "gamma": "gamma[1]", "beta": "beta[1]"}


def library_fit(window_returns, start_variance: float):
    """The arch result of a constant mean, GJR(1,1), normal fit on the returns in percent, started from start_variance."""
    specification = arch_model(window_returns * PERCENT, mean="constant", vol="garch", p=1, o=1, q=1, dist="normal",
                               rescale=False)
    return specification.fit(disp="off", show_warning=False, backcast=start_variance * PERCENT ** 2)


def parameters(result) -> dict:
    """mu, omega, alpha, gamma and beta in return units."""
    values = {name: float(result.params[library_name]) for name, library_name in LIBRARY_NAMES.items()}
    values["mu"] /= PERCENT
    values["omega"] /= PERCENT ** 2
    return values


def library_check(window_returns, params: dict, start_variance: float, result) -> dict:
    """The own filter against the library on the window: largest relative variance difference and both log-likelihoods."""
    residuals = window_returns - params["mu"]
    own = model.variances(residuals, params, start_variance)[:-1]
    library = np.asarray(result.conditional_volatility, dtype=float) ** 2 / PERCENT ** 2
    return {
        "largest_relative_difference": float(np.max(np.abs(own / library - 1))),
        "own_log_likelihood": model.log_likelihood(residuals, own),
        # the library's value is in percent units; a scale of 100 adds ln(100) per return
        "library_log_likelihood": float(result.loglikelihood) + len(window_returns) * math.log(PERCENT),
    }


def parameter_problems(params: dict) -> list:
    """Parameters that are not finite or break omega > 0, alpha >= 0, alpha + gamma >= 0, beta >= 0."""
    missing = [name for name in model.PARAMETERS if not math.isfinite(params[name])]
    if missing:
        return [f"not finite: {', '.join(missing)}"]
    problems = []
    if params["omega"] <= 0:
        problems.append(f"omega {params['omega']!r} is not above 0")
    if params["alpha"] < 0:
        problems.append(f"alpha {params['alpha']!r} is below 0")
    if params["alpha"] + params["gamma"] < 0:
        problems.append(f"alpha + gamma {params['alpha'] + params['gamma']!r} is below 0")
    if params["beta"] < 0:
        problems.append(f"beta {params['beta']!r} is below 0")
    return problems


def fit_row(task: dict) -> dict:
    """Fit one window and return its row; raise naming the fit date when the fit or its parameters fail a check."""
    fit_date, window_returns = task["fit_date"], task["window_returns"]
    start_variance = float(np.var(window_returns))
    result = library_fit(window_returns, start_variance)
    if result.convergence_flag != 0:
        raise ValueError(f"fit date {fit_date}: the fit did not converge, optimizer status {result.convergence_flag}: "
                         f"{result.optimization_result.message}")
    params = parameters(result)
    problems = parameter_problems(params)
    if problems:
        raise ValueError(f"fit date {fit_date}: " + "; ".join(problems))
    check = library_check(window_returns, params, start_variance, result)
    if not check["largest_relative_difference"] < FILTER_TOLERANCE:
        raise ValueError(f"fit date {fit_date}: own filter and library variances differ by "
                         f"{check['largest_relative_difference']:.3g} relative, above {FILTER_TOLERANCE}")
    variances = model.variances(window_returns - params["mu"], params, start_variance)[:-1]
    raw = shocks.raw_shocks(window_returns, params["mu"], variances)
    kappa = shocks.NORMAL_KAPPA if task["shocks"] == shocks.NORMAL else shocks.kappa(shocks.standardized(raw))
    persistence = model.persistence(params, kappa)
    if not persistence < 1:
        raise ValueError(f"fit date {fit_date}: persistence {persistence!r} is not below 1")
    return {
        "fit_date": fit_date, "first_return_date": task["first_return_date"],
        "last_return_date": task["last_return_date"], "returns": len(window_returns), "start_variance": start_variance,
        **params, "log_likelihood": check["library_log_likelihood"], "kappa": kappa, "persistence": persistence,
        "long_run_variance": model.long_run_variance(params, persistence), "raw_pool_mean": float(raw.mean()),
        "raw_pool_sd": float(raw.std()), "library": LIBRARY, "library_version": arch.__version__,
    }
