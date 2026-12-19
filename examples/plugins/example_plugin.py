"""Example plugin. Copy it to the plugins folder (Tools > Open plugins folder)."""

import numpy as np


def normalise(x, y):
    return (y - y.min()) / (np.ptp(y) or 1.0)


def list_sheets(plotl):
    plotl.host.add_report("Worksheets", "\n".join(s.name for s in plotl.sheets()))


def register(plotl):
    plotl.add_transform("Normalise 0-1", normalise)
    plotl.add_function("db", lambda a: 10 * np.log10(a))  # in formulas: db(B)
    plotl.add_fit_model("Stretched exponential", "y0 + A*exp(-(x/tau)^beta)")
    plotl.add_menu_action("List worksheets", list_sheets)
