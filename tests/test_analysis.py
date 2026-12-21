from __future__ import annotations

import os

import numpy as np
import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from plotl.analysis import fitting, get_xy, make_sheet, signals, statistics  # noqa: E402
from plotl.analysis.operations import OPERATIONS  # noqa: E402

rng = np.random.default_rng(0)


def gauss(x, c, w, h):
    return h * np.exp(-4 * np.log(2) * ((x - c) / w) ** 2)


def spectrum():
    x = np.linspace(400, 700, 301)
    y = gauss(x, 500, 30, 100) + gauss(x, 600, 50, 60) + 10 + rng.normal(0, 0.5, x.size)
    s = make_sheet("s", [("x", "nm", "X", x), ("y", "counts", "Y", y),
                         ("y2", "counts", "Y", y * 0.5 + rng.normal(0, 1, x.size))])
    return s, x, y


def test_get_xy_respects_mask_filter_and_range():
    s = make_sheet("s", [("x", "", "X", [3.0, 1, 2, 4]), ("y", "", "Y", [30.0, 10, 20, 40])])
    s.set_mask([(2, "B")], True)
    x, y, _ = get_xy(s, "A", "B", x_to=3.5)
    assert x.tolist() == [1, 3] and y.tolist() == [10, 30]
    with pytest.raises(ValueError):
        get_xy(s, "A", "B", x_from=100)


def test_linear_fit_matches_scipy():
    from scipy import stats

    x = np.arange(20.0)
    y = 2 + 3 * x + rng.normal(0, 1, 20)
    result = fitting.fit("a + b*x", x, y, fitting.guess("Linear", "a + b*x", x, y))
    ref = stats.linregress(x, y)
    assert result.values["b"] == pytest.approx(ref.slope)
    assert result.stderr["b"] == pytest.approx(ref.stderr, rel=1e-4)
    assert result.stderr["a"] == pytest.approx(ref.intercept_stderr, rel=1e-4)
    # textbook confidence band of a straight line
    t = stats.t.ppf(0.975, 18)
    s = np.sqrt(result.chi2 / 18)
    expected = t * s * np.sqrt(1 / 20 + (x - x.mean()) ** 2 / ((x - x.mean()) ** 2).sum())
    assert result.band(x) == pytest.approx(expected, rel=1e-4)


@pytest.mark.parametrize("model, truth", [
    ("Gaussian", {"y0": 5, "height": 40, "center": 3, "fwhm": 2}),
    ("Lorentzian", {"y0": 1, "height": 9, "center": 6, "fwhm": 1.5}),
    ("Exponential decay", {"y0": 2, "A": 50, "tau": 2.5}),
    ("Exponential growth", {"y0": 1, "A": 2, "tau": 4}),
    ("Power law", {"a": 2, "b": 1.7}),
    ("Boltzmann sigmoid", {"low": 1, "high": 8, "x0": 5, "dx": 0.7}),
    ("Sine", {"y0": 3, "A": 2, "period": 2.5, "phase": 0.6}),
])
def test_builtin_models_recover_parameters(model, truth):
    expression = fitting.MODELS[model]
    x = np.linspace(0.1, 10, 200)
    y = fitting.evaluate(expression, x, truth)
    result = fitting.fit(expression, x, y, fitting.guess(model, expression, x, y))
    for name, value in truth.items():
        assert result.values[name] == pytest.approx(value, rel=1e-4, abs=1e-4)


def test_custom_fit_limits_fixed_and_errors():
    x = np.linspace(0, 10, 50)
    y = 3 * x + 1
    names = fitting.parameter_names("offset + slope*x + 0*sin(pi*x)")
    assert names == ["offset", "slope"]
    fixed = [fitting.Parameter("offset", 1, vary=False), fitting.Parameter("slope", 1, max=2)]
    result = fitting.fit("offset + slope*x", x, y, fixed)
    assert result.values == pytest.approx({"offset": 1, "slope": 2})
    assert result.at_limit == ["slope"]
    assert "WARNING" in fitting.report(result, "Custom")
    with pytest.raises(ValueError):
        fitting.fit("a*ln(x - 100)", x, y, [fitting.Parameter("a")])


def test_two_peak_fit_with_report_and_graph():
    s, x, y = spectrum()
    expression = fitting.peaks_model("Gaussian", 2, "Constant")
    start = fitting.guess("Peaks", expression, x, y, count=2)
    result = fitting.fit(expression, x, y, start)
    assert result.values["c1"] == pytest.approx(500, abs=0.5)
    assert result.values["w2"] == pytest.approx(50, abs=1)
    out = fitting.run(s, "A", "B", expression, start, model="Peaks")
    assert "c2" in out.report and out.sheet.n_rows == 500 and len(out.plot.panels) == 2


def test_signal_functions():
    x = np.linspace(0, 10, 1001)
    wave = np.sin(2 * np.pi * 3 * x) + 0.2 * np.sin(2 * np.pi * 20 * x)
    freq, amplitude, _, resampled = signals.fft(x[:-1], wave[:-1])
    assert freq[np.argmax(amplitude)] == pytest.approx(3) and not resampled
    assert amplitude.max() == pytest.approx(1, rel=1e-6)
    _, low, _ = signals.butterworth(x, wave, "lowpass", low=8)
    assert np.abs(low - np.sin(2 * np.pi * 3 * x))[100:-100].max() < 0.02
    with pytest.raises(ValueError):
        signals.butterworth(x, wave, "lowpass", low=1000)

    assert signals.differentiate(x, x**2)[5] == pytest.approx(2 * x[5])
    assert signals.integrate_data(x, 2 * x)[1] == pytest.approx(100)
    slope = 0.5 * x + gauss(x, 5, 0.5, 10)
    corrected = slope - signals.baseline(x, slope, "als", smoothness=1e7, asymmetry=0.001)
    assert np.abs(corrected[x < 3]).max() < 0.3 and corrected.max() == pytest.approx(10, abs=0.5)
    (peak,) = signals.find_peaks(x, gauss(x, 5, 0.5, 10))
    assert (peak["position"], peak["fwhm"]) == pytest.approx((5, 0.5), rel=0.01)
    assert peak["area"] == pytest.approx(10 * 0.5 * np.sqrt(np.pi / (4 * np.log(2))), rel=0.01)
    assert signals.smooth(np.arange(20.0), "savgol", 5, 2) == pytest.approx(np.arange(20.0))


@pytest.mark.parametrize("name", [n for n, op in OPERATIONS.items() if op.inputs == "xy"])
def test_every_signal_operation_builds_output(name):
    from plotl.plotting.spec import resolve_panel

    op = OPERATIONS[name]
    s, _, _ = spectrum()
    out = op.run(s, "A", "B", None, None, **{p.name: p.default for p in op.params})
    assert out.report and out.sheet.n_rows
    assert all(resolve_panel(p).traces for p in out.plot.panels)


def test_statistics():
    a, b, c = rng.normal(0, 1, 40), rng.normal(2, 1, 40), rng.normal(0, 1, 40)
    two, three = {"a": a, "b": b}, {"a": a, "b": b, "c": c}
    for kind in ("welch", "student", "paired"):
        assert "significant" in statistics.t_test(two, kind)
    assert "One-sample" in statistics.t_test({"a": a}, "one")
    assert "Tukey" in statistics.anova(three)
    for method in ("pearson", "spearman", "kendall"):
        assert method.title() in statistics.correlation(three, method)
    assert "Shapiro" in statistics.normality(three)
    for test, data in (("mannwhitney", two), ("wilcoxon", two), ("kruskal", three),
                       ("friedman", three)):
        assert "p" in statistics.nonparametric(data, test)
    with pytest.raises(ValueError):
        statistics.t_test(three)
    assert statistics.describe({"a": np.array([1.0, 2, 3, np.nan])})["a"][:3] == [3, 1, 2]
    levels_a = ["x", "y"] * 20
    levels_b = ["p", "p", "q", "q"] * 10
    text = statistics.two_way_anova(a, levels_a, levels_b, ["v", "A", "B"])
    assert "A x B" in text
