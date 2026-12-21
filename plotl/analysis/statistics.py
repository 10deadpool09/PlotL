"""Statistical tests on named samples. Each function returns report text."""

from __future__ import annotations

import warnings

import numpy as np
import pandas as pd
from scipy import stats

from plotl.analysis import table

Samples = dict[str, np.ndarray]


def _clean(samples: Samples, minimum=2) -> Samples:
    out = {name: v[np.isfinite(v)] for name, v in samples.items()}
    for name, v in out.items():
        if len(v) < minimum:
            raise ValueError(f"{name}: need at least {minimum} values")
    return out


def _paired(samples: Samples, minimum=3) -> Samples:
    """Keep only rows where every column has a value."""
    keep = np.all([np.isfinite(v) for v in samples.values()], axis=0)
    out = {name: v[keep] for name, v in samples.items()}
    if keep.sum() < minimum:
        raise ValueError(f"Need at least {minimum} complete rows")
    return out


def _count(samples, low, high=None):
    if len(samples) < low or (high and len(samples) > high):
        want = f"exactly {low}" if low == high else f"at least {low}"
        raise ValueError(f"Select {want} column(s) for this test")


def _verdict(p, alpha, yes, no):
    return f"p = {p:.4g} {'<' if p < alpha else '>='} {alpha}: {yes if p < alpha else no}"


DESCRIPTIVE = ["N", "Missing", "Mean", "Std. dev.", "Std. error", "Min", "Q1", "Median",
               "Q3", "Max", "Sum", "Skewness", "Excess kurtosis"]


def describe(samples: Samples) -> dict[str, list[float]]:
    out = {}
    for name, raw in samples.items():
        v = raw[np.isfinite(raw)]
        n = len(v)
        if not n:
            out[name] = [0, len(raw)] + [np.nan] * (len(DESCRIPTIVE) - 2)
            continue
        sd = v.std(ddof=1) if n > 1 else np.nan
        q1, median, q3 = np.percentile(v, [25, 50, 75])
        shape = n > 2 and np.ptp(v) > 0
        out[name] = [n, len(raw) - n, v.mean(), sd, sd / np.sqrt(n), v.min(), q1, median, q3,
                     v.max(), v.sum(), stats.skew(v) if shape else np.nan,
                     stats.kurtosis(v) if shape else np.nan]
    return out


def t_test(samples: Samples, kind="welch", mu=0.0, alpha=0.05) -> str:
    if kind == "one":
        _count(samples, 1, 1)
        (name, v), = _clean(samples).items()
        res = stats.ttest_1samp(v, mu)
        head = f"One-sample t-test of {name} against {mu:g}"
        rows = [["Mean", v.mean()], ["N", len(v)]]
    elif kind == "paired":
        _count(samples, 2, 2)
        (na, a), (nb, b) = _paired(samples).items()
        res = stats.ttest_rel(a, b)
        head = f"Paired t-test: {na} - {nb}"
        rows = [["Mean difference", (a - b).mean()], ["Pairs", len(a)]]
    else:
        _count(samples, 2, 2)
        (na, a), (nb, b) = _clean(samples).items()
        res = stats.ttest_ind(a, b, equal_var=kind == "student")
        label = "Student (equal variances)" if kind == "student" else "Welch"
        head = f"Two-sample t-test ({label}): {na} vs {nb}"
        rows = [[f"Mean {na}", a.mean()], [f"Mean {nb}", b.mean()],
                [f"N {na}", len(a)], [f"N {nb}", len(b)]]
    ci = res.confidence_interval(1 - alpha)
    rows += [["t", res.statistic], ["Degrees of freedom", float(res.df)], ["p (two-sided)", res.pvalue],
             [f"{1 - alpha:.0%} CI low", ci.low], [f"{1 - alpha:.0%} CI high", ci.high]]
    what = "of the mean" if kind == "one" else "of the mean difference"
    return "\n".join([head, "", table(rows), f"(Confidence interval {what}.)", "",
                      _verdict(res.pvalue, alpha, "the difference is significant.",
                               "no significant difference.")])


def anova(samples: Samples, alpha=0.05) -> str:
    """One-way ANOVA, one column per group, with Tukey's comparison of pairs."""
    _count(samples, 2)
    groups = _clean(samples)
    values = list(groups.values())
    everything = np.concatenate(values)
    between = sum(len(v) * (v.mean() - everything.mean()) ** 2 for v in values)
    within = sum(((v - v.mean()) ** 2).sum() for v in values)
    df_b, df_w = len(values) - 1, len(everything) - len(values)
    f, p = stats.f_oneway(*values)
    levene = stats.levene(*values)
    tukey = stats.tukey_hsd(*values)
    ci = tukey.confidence_interval(1 - alpha)
    names = list(groups)
    pairs = [[f"{names[i]} - {names[j]}", values[i].mean() - values[j].mean(),
              ci.low[i, j], ci.high[i, j], tukey.pvalue[i, j]]
             for i in range(len(names)) for j in range(i + 1, len(names))]
    return "\n".join([
        "One-way ANOVA", "",
        table([[n, len(v), v.mean(), v.std(ddof=1)] for n, v in groups.items()],
              ["Group", "N", "Mean", "Std. dev."]), "",
        table([["Between groups", df_b, between, between / df_b, f, p],
               ["Within groups", df_w, within, within / df_w, "", ""],
               ["Total", df_b + df_w, between + within, "", "", ""]],
              ["Source", "DF", "Sum of squares", "Mean square", "F", "p"]), "",
        _verdict(p, alpha, "at least one group mean differs.", "no significant difference."),
        f"Levene test for equal variances: p = {levene.pvalue:.4g}", "",
        "Tukey HSD",
        table(pairs, ["Pair", "Difference", "CI low", "CI high", "p"]),
    ])


def two_way_anova(value: np.ndarray, factor_a, factor_b, names, alpha=0.05) -> str:
    """Two-way ANOVA with interaction (type II sums of squares)."""
    import statsmodels.api as sm
    from statsmodels.formula.api import ols

    frame = pd.DataFrame({"y": value, "a": factor_a, "b": factor_b})
    frame = frame[np.isfinite(frame.y) & (frame.a != "") & (frame.b != "")]
    if frame.a.nunique() < 2 or frame.b.nunique() < 2:
        raise ValueError("Each factor needs at least two levels")
    cells = frame.groupby(["a", "b"]).size()
    if len(cells) < frame.a.nunique() * frame.b.nunique() or len(frame) <= len(cells):
        raise ValueError("Every combination of factor levels needs data, with some replicates")
    model = ols("y ~ C(a, Sum) * C(b, Sum)", data=frame).fit()
    result = sm.stats.anova_lm(model, typ=2)
    labels = [names[1], names[2], f"{names[1]} x {names[2]}", "Residual"]
    rows = [[label, int(r["df"]), r["sum_sq"], r.get("F", np.nan), r.get("PR(>F)", np.nan)]
            for label, (_, r) in zip(labels, result.iterrows())]
    return "\n".join([f"Two-way ANOVA of {names[0]} (type II)", "",
                      table(rows, ["Source", "DF", "Sum of squares", "F", "p"]), "",
                      f"Effects with p < {alpha} are significant."])


def correlation(samples: Samples, method="pearson") -> str:
    _count(samples, 2)
    test = {"pearson": stats.pearsonr, "spearman": stats.spearmanr,
            "kendall": stats.kendalltau}[method]
    names = list(samples)
    pairs = []
    for i, a in enumerate(names):
        for b in names[i + 1:]:
            pair = _paired({a: samples[a], b: samples[b]})
            if np.ptp(pair[a]) == 0 or np.ptp(pair[b]) == 0:
                raise ValueError("Correlation is undefined for a constant column")
            res = test(pair[a], pair[b])
            pairs.append([a, b, len(pair[a]), res.statistic, res.pvalue])
    return "\n".join([f"{method.title()} correlation", "",
                      table(pairs, ["Column 1", "Column 2", "N", "r", "p"])])


def normality(samples: Samples, alpha=0.05) -> str:
    rows = []
    for name, v in _clean(samples, 3).items():
        if np.ptp(v) == 0:
            raise ValueError(f"{name} is constant")
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # accuracy notes for very large or small N
            shapiro = stats.shapiro(v)
            dagostino = stats.normaltest(v).pvalue if len(v) >= 8 else np.nan
        rows.append([name, len(v), shapiro.statistic, shapiro.pvalue, dagostino,
                     "rejected" if shapiro.pvalue < alpha else "not rejected"])
    return "\n".join(["Normality tests", "",
                      table(rows, ["Column", "N", "Shapiro W", "Shapiro p",
                                   "D'Agostino p", f"Normality at {alpha} (Shapiro)"])])


def nonparametric(samples: Samples, test="mannwhitney", alpha=0.05) -> str:
    if test == "mannwhitney":
        _count(samples, 2, 2)
        data = _clean(samples, 1)
        res, title = stats.mannwhitneyu(*data.values()), "Mann-Whitney U test"
    elif test == "wilcoxon":
        _count(samples, 2, 2)
        data = _paired(samples)
        a, b = data.values()
        if np.all(a == b):
            raise ValueError("All differences are zero")
        res, title = stats.wilcoxon(a, b), "Wilcoxon signed-rank test (paired)"
    elif test == "kruskal":
        _count(samples, 2)
        data = _clean(samples, 1)
        res, title = stats.kruskal(*data.values()), "Kruskal-Wallis test"
    else:
        _count(samples, 3)
        data = _paired(samples)
        res, title = stats.friedmanchisquare(*data.values()), "Friedman test"
    return "\n".join([
        title, "",
        table([[n, len(v), float(np.median(v))] for n, v in data.items()], ["Column", "N", "Median"]),
        "", table([["Statistic", float(res.statistic)], ["p", float(res.pvalue)]]), "",
        _verdict(res.pvalue, alpha, "the groups differ significantly.", "no significant difference."),
    ])
