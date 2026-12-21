"""The NumPy functions offered in column formulas.

Only numerical functions that give one value per row, or one number, are listed.
Nothing here can touch files or run code: project files store formulas, and they
are evaluated when a project is opened.
"""

from __future__ import annotations

import numpy as np

_MAX_VALUES = 10_000_000  # stops a formula from exhausting memory


def _count(n) -> int:
    n = int(n)
    if not 0 <= n <= _MAX_VALUES:
        raise ValueError(f"The number of values must be between 0 and {_MAX_VALUES}")
    return n


def _whole(function):
    """gcd and lcm: whole numbers only; empty cells stay empty."""

    def apply(a, b):
        a, b = np.broadcast_arrays(np.asarray(a, float), np.asarray(b, float))
        ok = np.isfinite(a) & np.isfinite(b)
        if np.any(a[ok] % 1) or np.any(b[ok] % 1):
            raise ValueError("gcd and lcm need whole numbers")
        out = np.full(a.shape, np.nan)
        out[ok] = function(a[ok].astype("int64"), b[ok].astype("int64"))
        return out

    return apply


def _ediff1d(a):
    return np.concatenate(([np.nan], np.ediff1d(np.asarray(a, float))))


def _roll(a, shift):
    return np.roll(a, int(shift))


def _filtering(function):
    """convolve and correlate, trimmed to the length of the data."""

    def apply(a, window):
        a, window = np.atleast_1d(a).astype(float), np.atleast_1d(window).astype(float)
        if len(window) > len(a):
            raise ValueError("The window is longer than the data")
        return function(a, window, "same")

    return apply


def _average(a, weights=None):
    a = np.asarray(a, float)
    w = np.ones_like(a) if weights is None else np.asarray(weights, float)
    ok = np.isfinite(a) & np.isfinite(w)
    return np.average(a[ok], weights=w[ok])


def _trapezoid(y, x=None):
    y = np.asarray(y, float)
    x = np.arange(len(y), dtype=float) if x is None else np.asarray(x, float)
    ok = np.isfinite(x) & np.isfinite(y)
    return np.trapezoid(y[ok], x[ok])


def _ptp(a):
    return np.nanmax(a) - np.nanmin(a)


def _var(a):
    return np.nanvar(a, ddof=1)  # sample variance, matching std


def _count_nonzero(a):
    a = np.asarray(a, float)
    return np.count_nonzero(a[np.isfinite(a)])


_PLAIN = """arcsin arccos arctan arctan2 arcsinh arccosh arctanh asinh acosh atanh hypot
degrees radians unwrap sinc exp2 expm1 log1p logaddexp logaddexp2 cbrt square power
reciprocal i0 trunc rint fix sign fabs mod fmod remainder copysign heaviside clip maximum
minimum fmax fmin nan_to_num isfinite isinf isclose signbit logical_xor gradient sort argsort
flip interp nancumsum nancumprod nanmean nanmedian nanmin nanmax nansum nanprod
nanpercentile nanquantile""".split()

FUNCTIONS = {name: getattr(np, name) for name in _PLAIN}
FUNCTIONS.update({
    "gcd": _whole(np.gcd), "lcm": _whole(np.lcm), "ediff1d": _ediff1d, "roll": _roll,
    "cumprod": np.nancumprod, "convolve": _filtering(np.convolve),
    "correlate": _filtering(np.correlate),
    "var": _var, "nanvar": _var, "nanstd": lambda a: np.nanstd(a, ddof=1), "ptp": _ptp,
    "prod": np.nanprod, "average": _average, "percentile": np.nanpercentile,
    "quantile": np.nanquantile, "argmax": np.nanargmax, "argmin": np.nanargmin,
    "count_nonzero": _count_nonzero, "trapezoid": _trapezoid,
})


def _arange(rows, start, stop=None, step=1.0):
    if stop is None:
        start, stop = 0.0, start
    _count(max((stop - start) / step, 0))
    return np.arange(start, stop, step)


def _spaced(function):
    return lambda rows, start, stop, n=None: function(start, stop, _count(rows if n is None else n))


def _window(function, *extra):
    def make(rows, n=None, *arguments):
        return function(_count(rows if n is None else n), *(arguments or extra))

    return make


# these receive the number of rows as their first argument
ROW_FUNCTIONS = {
    "linspace": _spaced(np.linspace), "logspace": _spaced(np.logspace),
    "geomspace": _spaced(np.geomspace), "arange": _arange,
    "hanning": _window(np.hanning), "hamming": _window(np.hamming),
    "blackman": _window(np.blackman), "bartlett": _window(np.bartlett),
    "kaiser": _window(np.kaiser, 8.6),
}
