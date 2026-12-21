"""Convert Origin .opju projects to older .opj projects (which PlotL can open).

Run with the Python that has the `originpro` package (it needs Origin installed):

    python tools/convert_opju.py FOLDER_OR_FILE [more ...] [--out OUTPUT_FOLDER] [--csv]

Existing output files are never overwritten. Try one file first and open the
result in PlotL. NOT tested against a real Origin installation: if your Origin
cannot save the old format, the script says so, and --csv exports every
worksheet to CSV files instead (PlotL opens those).
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

# ---- Settings: edit these two lines to choose the folders ---------------------
# INPUT_FOLDER: a folder (searched including subfolders) or a single .opju file.
# OUTPUT_FOLDER: where the results go; leave empty to put each next to its source.
# Command-line arguments, if you give any, take priority over these.
INPUT_FOLDER = r""
OUTPUT_FOLDER = r""
# --------------------------------------------------------------------------------

OPJ_SIGNATURE = b"CPYA"  # every .opj file begins with this


def free_path(path: Path) -> Path:
    """Return path, or path with _2, _3 ... added when it already exists."""
    candidate, number = path, 2
    while candidate.exists():
        candidate = path.with_name(f"{path.stem}_{number}{path.suffix}")
        number += 1
    return candidate


def is_opj(path: Path) -> bool:
    try:
        with open(path, "rb") as handle:
            return handle.read(4) == OPJ_SIGNATURE
    except OSError:
        return False


def to_opj(op, source: Path, out_dir: Path) -> str:
    target = free_path(out_dir / (source.stem + ".opj"))
    op.open(str(source))
    op.save(str(target))
    if not target.exists():
        return "failed: Origin did not write a file"
    if not is_opj(target):
        return f"failed: {target.name} was written but is not in the old .opj format"
    return f"ok: {target}"


def to_csv(op, source: Path, out_dir: Path) -> str:
    op.open(str(source))
    written = 0
    for page in op.pages("w"):
        for index, layer in enumerate(page):
            name = f"{source.stem}_{page.name}" + (f"_{index + 1}" if index else "")
            layer.to_df().to_csv(free_path(out_dir / f"{name}.csv"), index=False)
            written += 1
    return f"ok: {written} worksheet(s) written to {out_dir}"


def find_sources(inputs) -> list[Path]:
    found = []
    for item in inputs:
        path = Path(item)
        found += sorted(path.rglob("*.opju")) if path.is_dir() else [path]
    return found


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("inputs", nargs="*", help=".opju files or folders that contain them (default: INPUT_FOLDER at the top of this script)")
    parser.add_argument("--out", help="output folder (default: OUTPUT_FOLDER at the top of this script, else next to each source file)")
    parser.add_argument("--csv", action="store_true", help="export worksheets as CSV instead")
    args = parser.parse_args()

    try:
        import originpro as op
    except ImportError:
        print("The originpro package is not installed (pip install originpro), "
              "and Origin must be installed.")
        return 2

    inputs = args.inputs or ([INPUT_FOLDER] if INPUT_FOLDER else [])
    if not inputs:
        print("No input given: pass a folder or file, or set INPUT_FOLDER at the top of this script.")
        return 1
    sources = find_sources(inputs)
    if not sources:
        print("No .opju files found.")
        return 1
    failures = 0
    try:
        for source in sources:
            out_folder = args.out or OUTPUT_FOLDER
            out_dir = Path(out_folder) if out_folder else source.parent
            out_dir.mkdir(parents=True, exist_ok=True)
            try:
                result = (to_csv if args.csv else to_opj)(op, source, out_dir)
            except Exception as error:  # Origin raises many kinds of errors
                result = f"failed: {error}"
            failures += result.startswith("failed")
            print(f"{source}: {result}")
    finally:
        if hasattr(op, "exit"):
            op.exit()
    print(f"{len(sources) - failures} of {len(sources)} converted.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
