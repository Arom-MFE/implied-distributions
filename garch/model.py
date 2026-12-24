"""The GJR-GARCH(1,1) variance rule with a constant mean, its Gaussian log-likelihood, and its long-run quantities."""
import math

import numpy as np

PARAMETERS = ("mu", "omega", "alpha", "gamma", "beta")


def variances(residuals, params: dict, start_variance: float) -> np.ndarray:
    """Variance of each residual's session, then of the session after the last: n + 1 values, return units squared."""
    omega, alpha, gamma, beta = (params[name] for name in ("omega", "alpha", "gamma", "beta"))
    values = np.empty(len(residuals) + 1)
    # the arch library's start: the lagged square and variance are the start variance, half of the square below zero
    variance = omega + alpha * start_variance + gamma * 0.5 * start_variance + beta * start_variance
    values[0] = variance
    for position, residual in enumerate(np.asarray(residuals, dtype=float).tolist()):
        square = residual * residual
        # the terms in the order the library adds them
        variance = omega + alpha * square + (gamma * square if residual < 0 else 0.0) + beta * variance
        values[position + 1] = variance
    return values


def next_variances(params: dict, residuals, variance):
    """The rule for many paths at once: next variance from this session's residual and variance."""
    below = (residuals < 0).astype(float)
    return params["omega"] + (params["alpha"] + params["gamma"] * below) * residuals ** 2 + params["beta"] * variance


def log_likelihood(residuals, variance) -> float:
    """Gaussian log-likelihood of residuals with these variances."""
    residuals, variance = np.asarray(residuals, dtype=float), np.asarray(variance, dtype=float)
    return float(-0.5 * np.sum(math.log(2 * math.pi) + np.log(variance) + residuals ** 2 / variance))


def persistence(params: dict, kappa: float) -> float:
    """alpha + gamma * kappa + beta, kappa the mean of e^2 below zero over the shocks."""
    return params["alpha"] + params["gamma"] * kappa + params["beta"]


def long_run_variance(params: dict, persistence_value: float) -> float:
    """omega / (1 - persistence), per session."""
    return params["omega"] / (1 - persistence_value)
