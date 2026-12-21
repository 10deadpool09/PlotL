"""Signal and spectrum processing on (x, y) data sorted by x."""

from __future__ import annotations

import numpy as np
from scipy import integrate, interpolate, ndimage, signal, sparse
from scipy.sparse.linalg import spsolve

from plotl.analysis import table


def _odd_window(window: int, n: int) -> int:
    window = int(window) | 1
    if window > n:
        raise ValueError(f"The window ({window}) is longer than the data ({n} points)")
    return window


def smooth(y, method="savgol", window=11, order=3, sigma=2.0):
    if method == "gaussian":
        return ndimage.gaussian_filter1d(y, sigma)
    window = _odd_window(window, len(y))
    if method == "moving":
        return ndimage.uniform_filter1d(y, window, mode="reflect")
    if method == "median":
        return ndimage.median_filter(y, window, mode="reflect")
    if order >= window:
        raise ValueError("The polynomial order must be smaller than the window")
    return signal.savgol_filter(y, window, order)


def baseline(x, y, method="als", smoothness=1e5, asymmetry=0.01, degree=3):
    """Estimate the background under the peaks."""
    n = len(y)
    if n < 5:
        raise ValueError("Need at least 5 points")
    if method == "line":
        return np.interp(x, [x[0], x[-1]], [y[0], y[-1]])
    if method == "polynomial":  # iteratively clip peaks, then refit
        fit = np.polynomial.Polynomial.fit
        work = y.astype(float)
        for _ in range(200):
            base = fit(x, work, degree)(x)
            clipped = np.minimum(work, base)
            if np.allclose(clipped, work, rtol=1e-6, atol=1e-9):
                break
            work = clipped
        return base
    # asymmetric least squares (Eilers & Boelens)
    diff = sparse.diags([1.0, -2.0, 1.0], [0, 1, 2], shape=(n - 2, n), format="csc")
    penalty = smoothness * (diff.T @ diff)
    weights = np.ones(n)
    for _ in range(30):
        base = spsolve((sparse.diags(weights) + penalty).tocsc(), weights * y)
        updated = np.where(y > base, asymmetry, 1 - asymmetry)
        if np.array_equal(updated, weights):
            break
        weights = updated
    return base


def find_peaks(x, y, prominence_percent=5.0, min_distance=0.0, negative=False):
    """Peaks as dicts of position, height, prominence, fwhm and area above base."""
    data = -y if negative else y
    spread = np.ptp(data)
    if len(y) < 3 or spread == 0:
        return []
    step = np.median(np.diff(x)) or 1.0
    index, info = signal.find_peaks(
        data, prominence=spread * prominence_percent / 100,
        distance=max(1, int(round(min_distance / step))))
    if not len(index):
        return []
    _, _, left, right = signal.peak_widths(
        data, index, rel_height=0.5,
        prominence_data=(info["prominences"], info["left_bases"], info["right_bases"]))
    points = np.arange(len(x))
    peaks = []
    for i, peak in enumerate(index):
        lo, hi = info["left_bases"][i], info["right_bases"][i]
        base = np.interp(x[lo:hi + 1], [x[lo], x[hi]], [data[lo], data[hi]])
        area = integrate.trapezoid(data[lo:hi + 1] - base, x[lo:hi + 1])
        peaks.append({
            "position": float(x[peak]), "height": float(y[peak]),
            "prominence": float(info["prominences"][i]),
            "fwhm": float(np.interp(right[i], points, x) - np.interp(left[i], points, x)),
            "area": float(area),
        })
    return peaks


def uniform(x, y):
    """Resample onto evenly spaced x if needed. Returns (x, y, step, resampled)."""
    if len(x) < 4:
        raise ValueError("Need at least 4 points")
    x, keep = np.unique(x, return_index=True)
    y = y[keep]
    steps = np.diff(x)
    if np.allclose(steps, steps.mean(), rtol=1e-3, atol=0):
        return x, y, float(steps.mean()), False
    even = np.linspace(x[0], x[-1], len(x))
    return even, np.interp(even, x, y), float(even[1] - even[0]), True


def fft(x, y, window="none", remove_mean=True):
    """One-sided spectrum: (frequency, amplitude, phase, resampled)."""
    x, y, step, resampled = uniform(x, y)
    data = y - y.mean() if remove_mean else y
    taper = np.ones(len(y)) if window == "none" else signal.get_window(window, len(y))
    spectrum = np.fft.rfft(data * taper) / taper.sum()
    spectrum[1:] *= 2  # one-sided amplitude
    if len(y) % 2 == 0:
        spectrum[-1] /= 2  # the Nyquist bin is not doubled
    return np.fft.rfftfreq(len(y), step), np.abs(spectrum), np.angle(spectrum), resampled


def butterworth(x, y, kind="lowpass", low=0.1, high=0.2, order=4):
    """Zero-phase filter. Cutoffs are in cycles per x unit."""
    x, y, step, resampled = uniform(x, y)
    nyquist = 0.5 / step
    cut = {"lowpass": low, "highpass": low}.get(kind, [low, high])
    values = np.atleast_1d(cut)
    if values.min() <= 0 or values.max() >= nyquist or np.any(np.diff(values) <= 0):
        raise ValueError(f"Cutoffs must be increasing and between 0 and {nyquist:.6g}")
    sos = signal.butter(order, cut, btype=kind, fs=1 / step, output="sos")
    padding = min(len(y) - 1, 3 * (2 * len(sos) + 1))
    return x, signal.sosfiltfilt(sos, y, padlen=padding), resampled


def interpolate_data(x, y, method="pchip", points=500):
    x, inverse = np.unique(x, return_inverse=True)
    y = np.bincount(inverse, weights=y) / np.bincount(inverse)  # average repeated x
    if len(x) < (5 if method == "akima" else 4 if method == "cubic" else 2):
        raise ValueError("Not enough distinct X values for this method")
    new = np.linspace(x[0], x[-1], points)
    if method == "linear":
        return new, np.interp(new, x, y)
    maker = {"cubic": interpolate.CubicSpline, "pchip": interpolate.PchipInterpolator,
             "akima": interpolate.Akima1DInterpolator}[method]
    return new, maker(x, y)(new)


def differentiate(x, y, order=1):
    if len(x) < 3 or np.any(np.diff(x) == 0):
        raise ValueError("Differentiation needs at least 3 points with distinct X values")
    for _ in range(order):
        y = np.gradient(y, x)
    return y


def integrate_data(x, y):
    """(cumulative integral, total) by the trapezoidal rule."""
    cumulative = integrate.cumulative_trapezoid(y, x, initial=0)
    return cumulative, float(cumulative[-1])


def peak_table(peaks) -> str:
    keys = ["position", "height", "prominence", "fwhm", "area"]
    return table([[i] + [p[k] for k in keys] for i, p in enumerate(peaks, 1)],
                 ["#", "Position", "Height", "Prominence", "FWHM", "Area"])
