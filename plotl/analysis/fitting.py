"""Curve fitting: polynomial and nonlinear (built-in, multi-peak or custom).

Models are formula strings in ``x`` evaluated by the same safe evaluator as
worksheet formulas; every other name in the formula is a fit parameter.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

import lmfit
import numpy as np
from scipy import signal, stats

from plotl.analysis import Output, get_xy, make_sheet, table
from plotl.core import formulas
from plotl.plotting.spec import Panel, PlotSpec, Series

MODELS = {
    "Linear": "a + b*x",
    "Gaussian": "y0 + height*exp(-4*ln(2)*((x - center)/fwhm)^2)",
    "Lorentzian": "y0 + height/(1 + 4*((x - center)/fwhm)^2)",
    "Pseudo-Voigt": "y0 + height*(eta/(1 + 4*((x - center)/fwhm)^2)"
                    " + (1 - eta)*exp(-4*ln(2)*((x - center)/fwhm)^2))",
    "Exponential decay": "y0 + A*exp(-x/tau)",
    "Exponential growth": "y0 + A*exp(x/tau)",
    "Power law": "a * x^b",
    "Boltzmann sigmoid": "low + (high - low)/(1 + exp((x0 - x)/dx))",
    "Sine": "y0 + A*sin(2*pi*x/period + phase)",
}
BASELINES = {"None": "", "Constant": "y0", "Linear": "y0 + slope*x"}
_SHAPES = {
    "Gaussian": "h{i}*exp(-4*ln(2)*((x - c{i})/w{i})^2)",
    "Lorentzian": "h{i}/(1 + 4*((x - c{i})/w{i})^2)",
}


@dataclass
class Parameter:
    name: str
    value: float = 1.0
    min: float = -np.inf
    max: float = np.inf
    vary: bool = True


def parameter_names(expression: str) -> list[str]:
    """Parameters of a formula, in the order they first appear."""
    used = formulas.names(formulas.parse(expression)) - {"x"} - set(formulas.CONSTANTS)
    positions = {}
    for name in used:
        positions[name] = re.search(rf"(?<![\w.]){re.escape(name)}(?!\w)", expression).start()
    return sorted(used, key=positions.get)


def evaluate(expression: str, x: np.ndarray, values: dict) -> np.ndarray:
    variables = {"x": x, **{k: np.float64(v) for k, v in values.items()}}
    result = formulas.evaluate(formulas.parse(expression), variables)
    return np.broadcast_to(np.asarray(result, float), x.shape)


def polynomial(degree: int) -> str:
    return " + ".join(["c0"] + [f"c{i}*x^{i}" for i in range(1, degree + 1)])


def peak_components(shape: str, count: int, baseline: str) -> list[str]:
    """Each peak of a multi-peak model on its baseline, for drawing."""
    base = BASELINES[baseline]
    parts = [_SHAPES[shape].format(i=i) for i in range(1, count + 1)]
    return [f"{base} + {part}" if base else part for part in parts]


def peaks_model(shape: str, count: int, baseline: str) -> str:
    parts = [_SHAPES[shape].format(i=i) for i in range(1, count + 1)]
    if BASELINES[baseline]:
        parts.insert(0, BASELINES[baseline])
    return " + ".join(parts)


# ---- starting values ----------------------------------------------------
def _peak_shape(x, y):
    """(baseline, height, centre, fwhm) of the dominant peak."""
    base = float(np.percentile(y, 5))
    top = int(np.argmax(y))
    height = float(y[top] - base) or 1.0
    above = x[y - base > height / 2]
    width = float(np.ptp(above)) if len(above) > 1 else float(np.ptp(x)) / 10
    return base, height, float(x[top]), width or 1.0


def _find_centres(x, y, count):
    """Initial (centre, height, width) for several peaks, strongest first."""
    spread = np.ptp(y) or 1.0
    smooth = signal.savgol_filter(y, min(len(y) // 2 * 2 - 1, 11), 3) if len(y) >= 12 else y
    index, info = signal.find_peaks(smooth, prominence=spread * 0.02, width=1)
    order = np.argsort(info["prominences"])[::-1][:count]
    step = np.ptp(x) / max(len(x) - 1, 1)
    found = [(float(x[index[i]]), float(info["prominences"][i]), float(info["widths"][i] * step))
             for i in order]
    # peaks hidden as shoulders: spread the remaining ones over the range
    for i in range(len(found), count):
        centre = x.min() + np.ptp(x) * (i + 0.5) / count
        found.append((float(centre), float(spread / 2), float(np.ptp(x) / (4 * count))))
    return sorted(found)


def guess(model: str, expression: str, x, y, *, count=1) -> list[Parameter]:
    """Reasonable starting parameters for a built-in or multi-peak model."""
    start = {name: Parameter(name) for name in parameter_names(expression)}

    def put(name, value, **limits):
        if name in start:
            start[name] = Parameter(name, float(value), **limits)

    base, height, centre, width = _peak_shape(x, y)
    positive = {"min": 0.0}
    if model in ("Linear", "Polynomial"):
        for name in start:
            put(name, 0.0)
    if model == "Linear":
        slope, intercept = np.polyfit(x, y, 1)
        put("a", intercept)
        put("b", slope)
    elif model in ("Gaussian", "Lorentzian", "Pseudo-Voigt"):
        put("y0", base)
        put("height", height)
        put("center", centre)
        put("fwhm", width, **positive)
        put("eta", 0.5, min=0.0, max=1.0)
    elif model.startswith("Exponential"):
        decay = model.endswith("decay")
        offset = y.min() - 0.01 * (np.ptp(y) or 1.0)
        slope, log_a = np.polyfit(x, np.log(y - offset), 1)
        tau = 1 / abs(slope) if slope else np.ptp(x)
        put("y0", offset)
        put("tau", tau, **positive)
        put("A", np.exp(np.clip(log_a, -50, 50)) if (slope < 0) == decay else np.ptp(y))
    elif model == "Power law":
        ok = (x > 0) & (y > 0)
        if ok.sum() > 1:
            b, log_a = np.polyfit(np.log(x[ok]), np.log(y[ok]), 1)
            put("a", np.exp(log_a))
            put("b", b)
    elif model == "Boltzmann sigmoid":
        rising = y[-len(y) // 4:].mean() >= y[: len(y) // 4 + 1].mean()
        put("low", y.min())
        put("high", y.max())
        put("x0", x[np.argmin(np.abs(y - (y.min() + y.max()) / 2))])
        put("dx", (1 if rising else -1) * (np.ptp(x) / 10 or 1.0))
    elif model == "Sine":
        uniform = np.linspace(x.min(), x.max(), len(x))
        power = np.abs(np.fft.rfft(np.interp(uniform, x, y) - y.mean()))
        freq = np.fft.rfftfreq(len(x), uniform[1] - uniform[0])
        put("y0", y.mean())
        put("A", np.ptp(y) / 2)
        put("period", 1 / freq[1:][np.argmax(power[1:])], **positive)
    elif model == "Peaks":
        put("y0", base)
        put("slope", 0.0)
        for i, (c, h, w) in enumerate(_find_centres(x, y - base, count), 1):
            put(f"h{i}", h, **positive)
            put(f"c{i}", c, min=float(x.min()), max=float(x.max()))
            put(f"w{i}", w or width, **positive)
    return list(start.values())


# ---- fitting ------------------------------------------------------------
@dataclass
class FitResult:
    expression: str
    names: list[str]
    values: dict
    stderr: dict
    covar: np.ndarray | None  # over `free`
    free: list[str]
    n: int
    chi2: float
    r2: float
    adj_r2: float
    converged: bool
    message: str
    at_limit: list[str]

    @property
    def dof(self) -> int:
        return self.n - len(self.free)

    def curve(self, x):
        return evaluate(self.expression, x, self.values)

    def band(self, x, level=0.95):
        """Half-width of the confidence band of the fitted curve."""
        if self.covar is None:
            return np.full(x.shape, np.nan)
        jacobian = np.empty((len(x), len(self.free)))
        for j, name in enumerate(self.free):
            step = self.stderr[name] * 1e-3 or abs(self.values[name]) * 1e-7 or 1e-9
            up = evaluate(self.expression, x, {**self.values, name: self.values[name] + step})
            down = evaluate(self.expression, x, {**self.values, name: self.values[name] - step})
            jacobian[:, j] = (up - down) / (2 * step)
        variance = np.einsum("ij,jk,ik->i", jacobian, self.covar, jacobian)
        return stats.t.ppf(0.5 + level / 2, self.dof) * np.sqrt(np.maximum(variance, 0))


def fit(expression: str, x, y, parameters: list[Parameter], sigma=None) -> FitResult:
    """Least-squares fit. sigma: standard deviation of each y, used as weights."""
    names = parameter_names(expression)
    given = {p.name: p for p in parameters}
    if missing := [n for n in names if n not in given]:
        raise ValueError(f"No starting value for {', '.join(missing)}")
    params = lmfit.Parameters()
    for name in names:
        p = given[name]
        if p.min >= p.max and p.vary:
            raise ValueError(f"{name}: minimum must be below maximum")
        # add() would treat some names as expressions, so set attributes directly
        params.add(name, value=float(np.clip(p.value, p.min, p.max)),
                   min=p.min, max=p.max, vary=p.vary)
    free = [n for n in names if given[n].vary]
    if not free:
        raise ValueError("At least one parameter must be free")
    if len(x) <= len(free):
        raise ValueError(f"Need more than {len(free)} data points, got {len(x)}")

    def residual(current):
        out = y - evaluate(expression, x, current.valuesdict())
        return out / sigma if sigma is not None else out

    if not np.isfinite(residual(params)).all():
        raise ValueError("The model is undefined at the starting values (check them and the X range)")
    try:
        result = lmfit.minimize(residual, params, nan_policy="raise", max_nfev=20000)
    except ValueError as exc:
        raise ValueError(f"Fit failed: {str(exc).splitlines()[0]}") from None

    values = {n: float(result.params[n].value) for n in names}
    covar = None
    if getattr(result, "covar", None) is not None:
        order = [list(result.var_names).index(n) for n in free]
        covar = np.asarray(result.covar)[np.ix_(order, order)]
    stderr = {n: float(result.params[n].stderr) if result.params[n].stderr is not None
              else np.nan for n in names}
    weights = np.ones_like(y) if sigma is None else 1 / sigma**2
    ss_res = float(np.sum(weights * (y - evaluate(expression, x, values)) ** 2))
    ss_tot = float(np.sum(weights * (y - np.average(y, weights=weights)) ** 2))
    r2 = 1 - ss_res / ss_tot if ss_tot > 0 else np.nan
    n, k = len(x), len(free)
    at_limit = [name for name in free
                if np.isclose(values[name], given[name].min, rtol=1e-6, atol=1e-12)
                or np.isclose(values[name], given[name].max, rtol=1e-6, atol=1e-12)]
    return FitResult(expression, names, values, stderr, covar, free, n, ss_res, r2,
                     1 - (1 - r2) * (n - 1) / (n - k), bool(result.success),
                     str(result.message), at_limit)


def report(result: FitResult, model: str, level=0.95, weighted=False) -> str:
    t = stats.t.ppf(0.5 + level / 2, result.dof)
    rows = []
    for name in result.names:
        value, err = result.values[name], result.stderr[name]
        if name not in result.free:
            rows.append([name, value, "fixed", "", ""])
        else:
            rows.append([name, value, err, value - t * err, value + t * err])
    lines = [
        f"Model:      {model}",
        f"Equation:   y = {result.expression}",
        f"Weighting:  {'1/error²' if weighted else 'none'}",
        "",
        table(rows, ["Parameter", "Value", "Std. error", f"{level:.0%} low", f"{level:.0%} high"]),
        "",
        table([["Points", result.n], ["Degrees of freedom", result.dof],
               ["Chi-square (residual sum of squares)", result.chi2],
               ["Reduced chi-square", result.chi2 / result.dof],
               ["R²", result.r2], ["Adjusted R²", result.adj_r2]]),
    ]
    if not result.converged:
        lines.append(f"\nWARNING: the fit did not converge: {result.message}")
    if result.at_limit:
        lines.append(f"\nWARNING: at a limit: {', '.join(result.at_limit)}. "
                     "Errors and bands may be unreliable.")
    if result.covar is None:
        lines.append("\nWARNING: errors could not be estimated (parameters may be redundant "
                     "or have no effect).")
    return "\n".join(lines)


def run(sheet, x_name, y_name, expression, parameters, *, model="Custom", error=None,
        x_from=None, x_to=None, level=0.95, components=()) -> Output:
    """Fit a worksheet column and build the report, result sheet and graph."""
    x, y, sigma = get_xy(sheet, x_name, y_name, x_from, x_to, error)
    result = fit(expression, x, y, parameters, sigma)
    grid = np.linspace(x.min(), x.max(), 500)
    curve, half = result.curve(grid), result.band(grid, level)
    residual = y - result.curve(x)

    xcol = sheet.column(x_name) if x_name else None
    ycol = sheet.column(y_name)
    x_label, x_unit = (xcol.long_name or xcol.name, xcol.unit) if xcol else ("Row", "")
    y_label, y_unit = ycol.long_name or ycol.name, ycol.unit
    columns = [(x_label, x_unit, "X", grid), ("Fit", y_unit, "Y", curve),
               ("Lower", y_unit, "Y", curve - half), ("Upper", y_unit, "Y", curve + half),
               *[(f"Peak {i}", y_unit, "Y", evaluate(part, grid, result.values))
                 for i, part in enumerate(components, 1)],
               (x_label, x_unit, "X", x), (y_label, y_unit, "Y", y),
               ("Residual", y_unit, "Y", residual)]
    out = make_sheet(f"Fit of {y_label}", columns)
    names = [c.name for c in out.columns]
    grid_x, data_x, data_y, res = names[0], names[-3], names[-2], names[-1]
    main = [Series(out, data_y, data_x, "scatter", "#1f77b4", size=4, label=y_label)]
    if np.isfinite(half).all():
        main.append(Series(out, names[2], grid_x, "band", "#d62728", upper=names[3],
                           label=f"{level:.0%} confidence"))
    main.append(Series(out, names[1], grid_x, "line", "#d62728", label="Fit"))
    for i in range(len(components)):
        main.append(Series(out, names[4 + i], grid_x, "line", "#2ca02c", width=1.0,
                           label=f"Peak {i + 1}"))
    plot = PlotSpec([
        Panel(main, x_label=xcol.label() if xcol else "Row", y_label=ycol.label()),
        Panel([Series(out, res, data_x, "scatter", "#555555", size=4)], legend=False,
              x_label=xcol.label() if xcol else "Row", y_label="Residual",
              annotations=[]),
    ])
    text = report(result, model, level, weighted=sigma is not None)
    return Output(f"Fit report: {y_label}", text, out, plot)
