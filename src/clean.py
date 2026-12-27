"""Deterministic cleaning pipeline for the Zippto Night Owl dataset.

Reads raw files from data/raw/, fixes all data quality issues (mixed UTC/IST
timestamps, city spelling variants, duplicate order_ids, internal test orders,
refund and cancelled separation), saves cleaned tables into
data/zippto_clean.duckdb, and writes report/m1_data_quality_audit.md.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = PROJECT_ROOT / "data" / "raw"
DB_PATH = PROJECT_ROOT / "data" / "zippto_clean.duckdb"
AUDIT_PATH = PROJECT_ROOT / "report" / "m1_data_quality_audit.md"

IST_TZ = "Asia/Kolkata"
LAUNCH_TS_IST = pd.Timestamp("2026-09-28 00:00:00")
DATA_START_DATE = pd.Timestamp("2026-08-03")

CITY_MAP: dict[str, str] = {
    "bengaluru": "Bengaluru",
    "bangalore": "Bengaluru",
    "blr": "Bengaluru",
    "mumbai": "Mumbai",
    "bombay": "Mumbai",
    "gurugram": "Gurugram",
    "gurgaon": "Gurugram",
    "hyderabad": "Hyderabad",
    "hyd": "Hyderabad",
}

CANONICAL_CITIES = sorted(set(CITY_MAP.values()))


def normalize_timestamps_to_ist(df: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Convert mixed UTC (legacy_pos) and IST (app) timestamps to naive IST."""
    out = df.copy()
    is_utc_source = out["source_system"] == "legacy_pos"
    is_utc_z = out["created_at"].astype(str).str.endswith("Z")
    if not (is_utc_source == is_utc_z).all():
        mismatches = int((is_utc_source != is_utc_z).sum())
        raise ValueError(
            f"source_system=='legacy_pos' disagrees with trailing 'Z' on {mismatches} rows."
        )

    utc_raw_count = int(is_utc_source.sum())
    created_ist = pd.Series(pd.NaT, index=out.index, dtype="datetime64[ns]")

    created_ist.loc[is_utc_source] = (
        pd.to_datetime(out.loc[is_utc_source, "created_at"], utc=True)
        .dt.tz_convert(IST_TZ)
        .dt.tz_localize(None)
    )
    created_ist.loc[~is_utc_source] = pd.to_datetime(
        out.loc[~is_utc_source, "created_at"], format="%Y-%m-%d %H:%M:%S"
    )

    if created_ist.isna().any():
        raise ValueError(f"Failed to parse {int(created_ist.isna().sum())} timestamps.")

    out["created_at_raw"] = out["created_at"]
    out["was_utc"] = is_utc_source.astype(bool)
    out["created_at_ist"] = created_ist
    out["order_hour_ist"] = out["created_at_ist"].dt.hour.astype("int16")
    out["order_date_ist"] = out["created_at_ist"].dt.normalize()
    out["is_night"] = (out["order_hour_ist"] >= 0) & (out["order_hour_ist"] < 4)
    out["is_post_launch"] = out["created_at_ist"] >= LAUNCH_TS_IST
    out["week_num"] = (
        ((out["order_date_ist"] - DATA_START_DATE).dt.days // 7) + 1
    ).astype("int16")
    return out, utc_raw_count


def normalize_cities(
    df: pd.DataFrame, stores: pd.DataFrame
) -> tuple[pd.DataFrame, int, pd.DataFrame]:
    """Normalize city spelling variants, casing, and whitespace using CITY_MAP."""
    out = df.copy()
    raw_city_counts = (
        out["city"]
        .value_counts(dropna=False)
        .rename_axis("raw_city")
        .reset_index(name="raw_rows")
    )
    city_key = out["city"].astype(str).str.strip().str.lower()
    mapped = city_key.map(CITY_MAP)
    if mapped.isna().any():
        unknown = sorted(out.loc[mapped.isna(), "city"].astype(str).unique().tolist())
        raise ValueError(f"Unmapped city values found: {unknown}")

    raw_city_counts["canonical_city"] = (
        raw_city_counts["raw_city"].astype(str).str.strip().str.lower().map(CITY_MAP)
    )
    raw_city_counts["changed"] = (
        raw_city_counts["raw_city"] != raw_city_counts["canonical_city"]
    )
    raw_city_counts = raw_city_counts.sort_values(
        ["canonical_city", "changed", "raw_rows"], ascending=[True, True, False]
    ).reset_index(drop=True)

    changed_count = int((out["city"] != mapped).sum())
    out["city_raw"] = out["city"]
    out["city"] = mapped

    # Cross-check against stores dimension
    store_city = out[["store_id", "city"]].merge(
        stores[["store_id", "city"]],
        on="store_id",
        how="left",
        suffixes=("_order", "_store"),
    )
    mismatches = int((store_city["city_order"] != store_city["city_store"]).sum())
    if mismatches > 0:
        raise ValueError(f"Order city disagrees with store city on {mismatches} rows.")

    return out, changed_count, raw_city_counts


def deduplicate_orders(df: pd.DataFrame) -> tuple[pd.DataFrame, dict[str, Any]]:
    """Verify normalized equivalence and deduplicate deterministically on order_id."""
    exact_raw_dups = int(
        df.drop(
            columns=[
                "created_at_raw",
                "was_utc",
                "created_at_ist",
                "order_hour_ist",
                "order_date_ist",
                "is_night",
                "is_post_launch",
                "week_num",
                "city_raw",
            ]
        )
        .assign(created_at=df["created_at_raw"], city=df["city_raw"])
        .duplicated()
        .sum()
    )

    # Confirm all duplicate order_ids match on every normalized business column
    dup_groups = df[df.duplicated("order_id", keep=False)]
    business_cols = [
        "customer_id",
        "store_id",
        "rider_id",
        "city",
        "created_at_ist",
        "status",
        "gmv",
        "discount",
        "delivery_fee",
        "promo_code",
        "promised_minutes",
        "delivered_minutes",
        "is_test",
    ]
    n_conflicting = int(
        dup_groups.groupby("order_id")[business_cols]
        .nunique(dropna=False)
        .gt(1)
        .any(axis=1)
        .sum()
    )
    if n_conflicting > 0:
        raise ValueError(
            f"Found {n_conflicting} duplicate order_ids with conflicting business values."
        )

    # Deterministic tie-breaker: prefer 'app' (native IST) over 'legacy_pos' (UTC)
    source_rank = {"app": 0, "legacy_pos": 1}
    sorted_df = (
        df.assign(_src_rank=df["source_system"].map(source_rank))
        .sort_values(["order_id", "_src_rank", "created_at_raw"], kind="mergesort")
        .drop(columns=["_src_rank"])
    )

    dup_mask = sorted_df.duplicated(subset=["order_id"], keep="first")
    removed = sorted_df.loc[dup_mask]
    deduped = sorted_df.loc[~dup_mask].copy().reset_index(drop=True)

    stats = {
        "rows_before": int(len(df)),
        "rows_after": int(len(deduped)),
        "total_removed": int(len(removed)),
        "exact_raw_dups": exact_raw_dups,
        "cross_format_dups": int(len(removed) - exact_raw_dups),
        "removed_by_status": {
            k: int(v) for k, v in removed["status"].value_counts().sort_index().items()
        },
        "removed_test_dups": int(removed["is_test"].sum()),
        "removed_non_test_dups": int((~removed["is_test"]).sum()),
    }
    return deduped, stats


def build_cost_tables() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Load cost_sheet.json and cost_rider_by_hour.csv into structured tables."""
    cost_params = json.loads((RAW_DIR / "cost_sheet.json").read_text(encoding="utf-8"))
    rider_hourly = pd.read_csv(RAW_DIR / "cost_rider_by_hour.csv")

    params_df = pd.DataFrame(
        [
            {
                "gross_margin_on_goods": float(cost_params["gross_margin_on_goods"]),
                "packaging_cost_per_order": float(cost_params["packaging_cost_per_order"]),
                "night_store_cost_per_store_per_night_inr": float(
                    cost_params["night_store_cost_per_store_per_night_inr"]
                ),
                "notes": str(cost_params["notes"]),
            }
        ]
    )

    cost_sheet_df = rider_hourly.copy()
    cost_sheet_df["gross_margin_on_goods"] = float(cost_params["gross_margin_on_goods"])
    cost_sheet_df["packaging_cost_per_order"] = float(
        cost_params["packaging_cost_per_order"]
    )
    cost_sheet_df["night_store_cost_per_store_per_night_inr"] = float(
        cost_params["night_store_cost_per_store_per_night_inr"]
    )
    cost_sheet_df["is_night_hour"] = (cost_sheet_df["hour"] >= 0) & (
        cost_sheet_df["hour"] < 4
    )
    return cost_sheet_df, params_df, rider_hourly


def write_audit_report(
    audit_rows: list[dict[str, Any]],
    raw_city_counts: pd.DataFrame,
    dup_stats: dict[str, Any],
    refund_stats: dict[str, Any],
    table_counts: list[tuple[str, int, str]],
) -> None:
    """Write structured Markdown Data Quality Audit to report/m1_data_quality_audit.md."""
    AUDIT_PATH.parent.mkdir(parents=True, exist_ok=True)

    lines: list[str] = [
        "# Milestone 1 — Data Quality Audit",
        "",
        "Source: `data/raw/orders.csv` and dimension files (`zippto_night_owl_v1.1.zip`).  ",
        "Pipeline: `src/clean.py` (deterministic, reproducible).  ",
        "Output database: `data/zippto_clean.duckdb`.",
        "",
        "## 1. Summary Audit Table",
        "",
        "| Issue | Rows Affected | Fix Applied | Row Count Before | Row Count After |",
        "| --- | ---: | --- | ---: | ---: |",
    ]
    for r in audit_rows:
        lines.append(
            f"| {r['issue']} | {r['rows_affected']:,} | {r['fix_applied']} "
            f"| {r['before']:,} | {r['after']:,} |"
        )

    lines.extend(
        [
            "",
            "## 2. Duplicate Order Breakdown (Question 10)",
            "",
            f"- **Total duplicate `order_id` rows removed:** **{dup_stats['total_removed']:,}**",
            f"  - Exact raw duplicate rows (identical across all raw columns): **{dup_stats['exact_raw_dups']:,}**",
            f"  - Cross-system / city-spelling duplicate rows (identical after normalization): **{dup_stats['cross_format_dups']:,}**",
            "- Removed by status: "
            + ", ".join(f"`{k}` = {v:,}" for k, v in dup_stats["removed_by_status"].items()),
            f"- Of the {dup_stats['total_removed']:,} removed duplicates: **{dup_stats['removed_non_test_dups']:,}** non-test and **{dup_stats['removed_test_dups']:,}** test (`is_test = True`).",
            "- Verification: **0** duplicate `order_id` pairs had conflicting business values after city and IST normalization. Deterministic tie-breaker keeps `app` (native IST) over `legacy_pos` (UTC).",
            "",
            "## 3. City Spelling Normalization",
            "",
            "| Raw City Value | Canonical City | Raw Rows | Normalized? |",
            "| --- | --- | ---: | :---: |",
        ]
    )
    for _, row in raw_city_counts.iterrows():
        raw_repr = f"`{row['raw_city']}`"
        flag = "Yes" if row["changed"] else "No"
        lines.append(
            f"| {raw_repr} | {row['canonical_city']} | {int(row['raw_rows']):,} | {flag} |"
        )

    lines.extend(
        [
            "",
            "## 4. Refund Linkage Verification",
            "",
            f"- Deduplicated non-test refund rows: **{refund_stats['refund_rows']:,}**",
            f"- Matched to `orders_clean.order_id` after stripping `-R` suffix: **{refund_stats['matched_orders']:,} / {refund_stats['refund_rows']:,}** (100%)",
            f"- Total refunded GMV (all 16 weeks, signed negative): **₹{refund_stats['total_refund_gmv']:,.2f}**",
            f"- Full refunds (`abs(refund) == order gmv`): **{refund_stats['full_refunds']:,}**; Partial refunds: **{refund_stats['partial_refunds']:,}**",
            f"- Cross-window note: **{refund_stats['cross_window_night_mismatch']:,}** refund rows have a refund timestamp in a different night/day window than their original delivered order. Both `created_at_ist` (refund event time) and `order_id` (linking to original order attributes) are preserved in `refunds`.",
            "",
            "## 5. Cleaned DuckDB Tables (`data/zippto_clean.duckdb`)",
            "",
            "| Table | Row Count | Notes |",
            "| --- | ---: | --- |",
        ]
    )
    for name, cnt, note in table_counts:
        lines.append(f"| `{name}` | {cnt:,} | {note} |")

    lines.append("")
    AUDIT_PATH.write_text("\n".join(lines), encoding="utf-8")


def run_pipeline() -> dict[str, Any]:
    """Execute the full cleaning pipeline and persist outputs."""
    # Load raw tables
    orders_raw = pd.read_csv(RAW_DIR / "orders.csv", low_memory=False)
    customers = pd.read_csv(RAW_DIR / "customers.csv")
    stores = pd.read_csv(RAW_DIR / "stores.csv")
    riders = pd.read_csv(RAW_DIR / "riders.csv")
    experiment = pd.read_csv(RAW_DIR / "experiment_assignment.csv")
    cost_sheet, cost_params, cost_rider_by_hour = build_cost_tables()

    # Parse dimension date columns
    customers["signup_date"] = pd.to_datetime(customers["signup_date"]).dt.normalize()
    experiment["assigned_at"] = pd.to_datetime(experiment["assigned_at"]).dt.normalize()

    audit_rows: list[dict[str, Any]] = []
    n_raw = int(len(orders_raw))

    # 1. Timestamp normalization (UTC -> IST)
    orders_ts, utc_raw_count = normalize_timestamps_to_ist(orders_raw)
    audit_rows.append(
        {
            "issue": "Mixed UTC and IST timestamps (`legacy_pos` UTC vs `app` IST)",
            "rows_affected": utc_raw_count,
            "fix_applied": "Converted UTC rows (`source_system='legacy_pos'`, trailing `Z`) to naive `Asia/Kolkata` (`created_at_ist`); derived `is_night` (00:00–04:00 IST) and `is_post_launch` (>= 2026-09-28 00:00 IST)",
            "before": n_raw,
            "after": int(len(orders_ts)),
        }
    )

    # 2. City spelling normalization
    orders_city, city_changed_count, raw_city_counts = normalize_cities(
        orders_ts, stores
    )
    audit_rows.append(
        {
            "issue": "City spelling, casing & trailing-whitespace variants (13 → 4 cities)",
            "rows_affected": city_changed_count,
            "fix_applied": "Trimmed, lowercased, and mapped via explicit `CITY_MAP` to `Bengaluru`, `Mumbai`, `Gurugram`, `Hyderabad`; verified 100% match with `stores.city`",
            "before": int(len(orders_city)),
            "after": int(len(orders_city)),
        }
    )

    # 3. Deduplication on order_id
    orders_dedup, dup_stats = deduplicate_orders(orders_city)
    audit_rows.append(
        {
            "issue": "Duplicate `order_id` rows (1,133 exact raw + 2,569 cross-system/spelling)",
            "rows_affected": dup_stats["total_removed"],
            "fix_applied": "Verified zero conflicting business values after normalization; deterministically kept `app` over `legacy_pos` and dropped duplicate `order_id` rows",
            "before": dup_stats["rows_before"],
            "after": dup_stats["rows_after"],
        }
    )

    # 4. Remove internal/QA/test orders
    raw_test_count = int(orders_raw["is_test"].sum())
    dedup_test_mask = (
        orders_dedup["is_test"].astype(bool)
        | (orders_dedup["customer_id"] == "C_TEST_QA")
        | orders_dedup["order_id"].astype(str).str.startswith("T")
    )
    n_before_test = int(len(orders_dedup))
    n_test_removed = int(dedup_test_mask.sum())
    orders_real = orders_dedup.loc[~dedup_test_mask].copy().reset_index(drop=True)
    audit_rows.append(
        {
            "issue": f"Internal / QA test orders (`is_test=True`, `C_TEST_QA`; {raw_test_count:,} in raw, {dup_stats['removed_test_dups']:,} already dropped as duplicates)",
            "rows_affected": n_test_removed,
            "fix_applied": "Filtered out all rows flagged `is_test=True` / `C_TEST_QA` / `T*` prefix",
            "before": n_before_test,
            "after": int(len(orders_real)),
        }
    )

    # Validate foreign keys on all real orders
    for fk_col, ref_df, ref_col in [
        ("customer_id", customers, "customer_id"),
        ("store_id", stores, "store_id"),
        ("rider_id", riders, "rider_id"),
    ]:
        orphans = int((~orders_real[fk_col].isin(ref_df[ref_col])).sum())
        if orphans > 0:
            raise ValueError(f"Found {orphans} orphan {fk_col} rows after test removal.")

    # 5. Separate cancelled orders and refunds from delivered orders
    n_before_split = int(len(orders_real))
    cancelled_raw = orders_real.loc[orders_real["status"] == "CANCELLED"].copy()
    refunds_raw = orders_real.loc[orders_real["status"] == "REFUNDED"].copy()
    delivered_raw = orders_real.loc[orders_real["status"] == "DELIVERED"].copy()

    # Build orders_clean (DELIVERED only)
    orders_clean = delivered_raw.copy().reset_index(drop=True)
    orders_clean["is_on_time"] = (
        orders_clean["delivered_minutes"] <= orders_clean["promised_minutes"]
    )
    order_cols = [
        "order_id",
        "customer_id",
        "store_id",
        "rider_id",
        "city",
        "created_at_ist",
        "order_date_ist",
        "order_hour_ist",
        "week_num",
        "is_night",
        "is_post_launch",
        "source_system",
        "was_utc",
        "status",
        "gmv",
        "discount",
        "delivery_fee",
        "promo_code",
        "promised_minutes",
        "delivered_minutes",
        "is_on_time",
    ]
    orders_clean = orders_clean[order_cols]

    # Build refunds table linked cleanly to orders_clean.order_id
    if not refunds_raw["order_id"].str.endswith("-R").all():
        raise ValueError("Not all REFUNDED order_ids end with '-R'.")
    refunds = refunds_raw.copy().reset_index(drop=True)
    refunds["refund_id"] = refunds["order_id"]
    refunds["order_id"] = refunds["refund_id"].str.slice(stop=-2)
    refunds["refund_amount"] = -refunds["gmv"]

    # Join parent order time flags onto refunds for transparent analysis
    parent_lookup = orders_clean[
        ["order_id", "created_at_ist", "is_night", "is_post_launch", "gmv"]
    ].rename(
        columns={
            "created_at_ist": "order_created_at_ist",
            "is_night": "order_is_night",
            "is_post_launch": "order_is_post_launch",
            "gmv": "order_gmv",
        }
    )
    refunds = refunds.merge(parent_lookup, on="order_id", how="left")
    matched_orders = int(refunds["order_gmv"].notna().sum())
    if matched_orders != len(refunds):
        raise ValueError(
            f"Only {matched_orders}/{len(refunds)} refunds matched a delivered order."
        )

    refund_stats = {
        "refund_rows": int(len(refunds)),
        "matched_orders": matched_orders,
        "total_refund_gmv": float(refunds["gmv"].sum()),
        "full_refunds": int(
            (refunds["refund_amount"].round(2) == refunds["order_gmv"].round(2)).sum()
        ),
        "partial_refunds": int(
            (refunds["refund_amount"].round(2) < refunds["order_gmv"].round(2)).sum()
        ),
        "cross_window_night_mismatch": int(
            (refunds["is_night"] != refunds["order_is_night"]).sum()
        ),
    }

    refund_cols = [
        "refund_id",
        "order_id",
        "customer_id",
        "store_id",
        "rider_id",
        "city",
        "created_at_ist",
        "order_date_ist",
        "order_hour_ist",
        "is_night",
        "is_post_launch",
        "order_created_at_ist",
        "order_is_night",
        "order_is_post_launch",
        "source_system",
        "was_utc",
        "status",
        "gmv",
        "refund_amount",
        "order_gmv",
    ]
    refunds = refunds[refund_cols]

    cancelled_cols = [
        "order_id",
        "customer_id",
        "store_id",
        "rider_id",
        "city",
        "created_at_ist",
        "order_date_ist",
        "order_hour_ist",
        "week_num",
        "is_night",
        "is_post_launch",
        "source_system",
        "was_utc",
        "status",
        "gmv",
        "discount",
        "delivery_fee",
        "promo_code",
        "promised_minutes",
    ]
    orders_cancelled = cancelled_raw[cancelled_cols].copy().reset_index(drop=True)

    audit_rows.append(
        {
            "issue": "Cancelled orders (`status='CANCELLED'`, null `delivered_minutes`)",
            "rows_affected": int(len(orders_cancelled)),
            "fix_applied": "Separated into `orders_cancelled` so `orders_clean` holds delivered orders only",
            "before": n_before_split,
            "after": int(n_before_split - len(orders_cancelled)),
        }
    )
    audit_rows.append(
        {
            "issue": "Negative refund rows (`status='REFUNDED'`, `order_id` suffix `-R`, negative `gmv`)",
            "rows_affected": int(len(refunds)),
            "fix_applied": "Separated into `refunds` table linked by base `order_id` (100% matched to `orders_clean`); preserved signed `gmv` and `refund_amount`",
            "before": int(n_before_split - len(orders_cancelled)),
            "after": int(len(orders_clean)),
        }
    )

    # Save into DuckDB (atomic rebuild)
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if DB_PATH.exists():
        DB_PATH.unlink()

    con = duckdb.connect(str(DB_PATH))
    try:
        tables_to_write = [
            ("orders_clean", orders_clean),
            ("refunds", refunds),
            ("orders_cancelled", orders_cancelled),
            ("customers", customers),
            ("stores", stores),
            ("riders", riders),
            ("experiment_assignment", experiment),
            ("cost_sheet", cost_sheet),
            ("cost_sheet_params", cost_params),
            ("cost_rider_by_hour", cost_rider_by_hour),
        ]
        for table_name, df in tables_to_write:
            con.register("_tmp_df", df)
            con.execute(f"CREATE TABLE {table_name} AS SELECT * FROM _tmp_df")
            con.unregister("_tmp_df")
    finally:
        con.close()

    table_counts = [
        ("orders_clean", len(orders_clean), "Delivered, deduped, non-test orders (IST)"),
        ("refunds", len(refunds), "Refund rows linked by base `order_id`"),
        ("orders_cancelled", len(orders_cancelled), "Non-test cancelled orders (funnel reference)"),
        ("customers", len(customers), "Customer dimension"),
        ("stores", len(stores), "Store dimension (16 night-enabled, 12 day-only)"),
        ("riders", len(riders), "Rider dimension"),
        ("experiment_assignment", len(experiment), "Free-delivery vs control assignment"),
        ("cost_sheet", len(cost_sheet), "Hourly rider costs + margin/packaging/night-store parameters"),
        ("cost_sheet_params", len(cost_params), "1-row JSON cost parameters"),
        ("cost_rider_by_hour", len(cost_rider_by_hour), "24-hour rider cost lookup"),
    ]

    write_audit_report(
        audit_rows=audit_rows,
        raw_city_counts=raw_city_counts,
        dup_stats=dup_stats,
        refund_stats=refund_stats,
        table_counts=table_counts,
    )

    summary = {
        "raw_orders": n_raw,
        "utc_raw_rows": utc_raw_count,
        "city_rows_changed": city_changed_count,
        "duplicate_rows_removed": dup_stats["total_removed"],
        "test_rows_removed_after_dedup": n_test_removed,
        "orders_clean": int(len(orders_clean)),
        "refunds": int(len(refunds)),
        "orders_cancelled": int(len(orders_cancelled)),
        "db_path": str(DB_PATH),
        "audit_path": str(AUDIT_PATH),
    }
    print(json.dumps(summary, indent=2))
    return summary


if __name__ == "__main__":
    run_pipeline()
