from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parent.parent
CANDIDATES = [
    ROOT / "data" / "raw" / "parents.xlsb",
    ROOT / "data" / "samples" / "parents.xlsb",
]
path = next((candidate for candidate in CANDIDATES if candidate.exists()), None)
if path is None:
    raise FileNotFoundError(
        "parents.xlsb not found in data/raw/ or data/samples/; "
        "run scripts/pipeline.py first or check the data folder."
    )

book = pd.ExcelFile(path, engine="pyxlsb")

for sheet in book.sheet_names:
    print("\nSheet:", sheet)
    df = pd.read_excel(book, sheet_name=sheet, header=None, nrows=6)
    for i, row in df.iterrows():
        print(f"\nRow {i}:")
        print(row.tolist())
