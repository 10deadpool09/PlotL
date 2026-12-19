"""Fit a peak and export a PDF for each file, without opening a window.

    python -m plotl --run examples/batch_script.py data1.csv data2.csv
"""

from pathlib import Path

for file in files:  # noqa: F821  (files, plotl and np are provided)
    sheet = plotl.import_file(file)  # noqa: F821
    graph = plotl.plot(sheet, "B", x="A")  # noqa: F821
    result = plotl.fit(sheet, "A", "B", "Gaussian", show=False)  # noqa: F821
    plotl.export(graph, Path(file).with_suffix(".pdf"))  # noqa: F821
    print(Path(file).name, f"center={result.values['center']:.4g}", f"R2={result.r2:.5f}")
