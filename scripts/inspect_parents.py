import pandas as pd

book = pd.ExcelFile(
    "data/parents.xlsb",
    engine="pyxlsb"
)

for sheet in book.sheet_names:
    print("\nSheet:", sheet)

    df = pd.read_excel(
        book,
        sheet_name=sheet,
        header=None,
        nrows=6
    )

    for i, row in df.iterrows():
        print(f"\nRow {i}:")
        print(row.tolist())