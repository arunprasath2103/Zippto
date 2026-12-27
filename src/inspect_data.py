"""Read-only inspection script for the raw Zippto Night Owl dataset."""

from __future__ import annotations

import json
from pathlib import Path
import pandas as pd

RAW_DIR = Path(__file__).resolve().parent.parent / "data" / "raw"

pd.set_option("display.max_columns", None)
pd.set_option("display.width", 200)
pd.set_option("display.max_colwidth", 80)


def print_header(title: str) -> None:
    print("\n" + "=" * 80)
    print(title)
    print("=" * 80)


def inspect_csv(path: Path) -> pd.DataFrame:
    df = pd.read_csv(path, low_memory=False)
    print_header(f"TABLE: {path.name}")
    print(f"Shape: {df.shape[0]:,} rows x {df.shape[1]} columns")
    print(f"Exact duplicate rows: {df.duplicated().sum():,}")

    schema = pd.DataFrame(
        {
            "column": df.columns,
            "dtype": [str(t) for t in df.dtypes],
            "non_null": df.notna().sum().values,
            "null_count": df.isna().sum().values,
            "null_pct": (df.isna().mean() * 100).round(2).values,
            "n_unique": df.nunique(dropna=True).values,
        }
    )
    print("\nSchema:")
    print(schema.to_string(index=False))

    print("\n5 Sample rows:")
    print(df.head(5).to_string(index=False))
    return df


def print_text_file(path: Path, title: str | None = None) -> None:
    if not path.exists():
        print(f"\n[MISSING] {path}")
        return
    print_header(title or f"FILE: {path.name}")
    print(path.read_text(encoding="utf-8").rstrip())


def run_anomaly_checks(tables: dict[str, pd.DataFrame]) -> None:
    print_header("BASIC ANOMALY & DATA QUALITY CHECKS (READ-ONLY)")

    for name, df in tables.items():
        issues: list[str] = []

        # Duplicate rows
        dup_rows = int(df.duplicated().sum())
        if dup_rows > 0:
            issues.append(f"exact duplicate rows: {dup_rows:,}")

        # Duplicate ID check on first column if it ends with _id
        id_col = df.columns[0]
        if id_col.endswith("_id"):
            dup_ids = int(df[id_col].duplicated().sum())
            null_ids = int(df[id_col].isna().sum())
            if dup_ids > 0:
                issues.append(f"duplicate {id_col}: {dup_ids:,}")
            if null_ids > 0:
                issues.append(f"null {id_col}: {null_ids:,}")

        # Null columns
        null_cols = df.isna().sum()
        null_cols = null_cols[null_cols > 0]
        if not null_cols.empty:
            details = ", ".join(f"{c}={int(v):,}" for c, v in null_cols.items())
            issues.append(f"nulls: {details}")

        # Numeric min/max/negatives
        num_cols = df.select_dtypes(include="number").columns
        neg_details = []
        for col in num_cols:
            neg = int((df[col] < 0).sum())
            if neg > 0:
                neg_details.append(f"{col}={neg:,} (min={df[col].min()})")
        if neg_details:
            issues.append("negative values: " + ", ".join(neg_details))

        # Object column whitespace/casing anomalies
        obj_cols = df.select_dtypes(include="object").columns
        ws_details = []
        case_details = []
        for col in obj_cols:
            s = df[col].dropna().astype(str)
            if s.empty:
                continue
            ws_cnt = int((s != s.str.strip()).sum())
            if ws_cnt > 0:
                ws_details.append(f"{col}={ws_cnt:,}")
            nunique_raw = s.nunique()
            nunique_norm = s.str.strip().str.lower().nunique()
            if nunique_raw > nunique_norm and nunique_raw <= 50:
                case_details.append(
                    f"{col} (raw={nunique_raw}, lower_trim={nunique_norm})"
                )
        if ws_details:
            issues.append("leading/trailing whitespace: " + ", ".join(ws_details))
        if case_details:
            issues.append("case/whitespace variants: " + ", ".join(case_details))

        print(f"\n[{name}]")
        if not issues:
            print("  No basic structural issues detected.")
        else:
            for item in issues:
                print(f"  - {item}")


def main() -> None:
    print_header(f"FILES IN {RAW_DIR}")
    files = sorted(RAW_DIR.iterdir(), key=lambda p: p.name.lower())
    for f in files:
        if f.is_file():
            print(f"  {f.name:<30} {f.stat().st_size:>12,} bytes")

    tables: dict[str, pd.DataFrame] = {}
    for f in files:
        if f.suffix.lower() == ".csv":
            tables[f.name] = inspect_csv(f)

    # Full contents of README.md, questions.md, and cost sheet files
    print_text_file(RAW_DIR / "README.md", "FULL CONTENTS: README.md")
    print_text_file(RAW_DIR / "questions.md", "FULL CONTENTS: questions.md")

    cost_json_path = RAW_DIR / "cost_sheet.json"
    if cost_json_path.exists():
        print_header("FULL CONTENTS: cost_sheet.json")
        parsed = json.loads(cost_json_path.read_text(encoding="utf-8"))
        print(json.dumps(parsed, indent=2))

    print_text_file(RAW_DIR / "cost_rider_by_hour.csv", "FULL CONTENTS: cost_rider_by_hour.csv")

    run_anomaly_checks(tables)


if __name__ == "__main__":
    main()
