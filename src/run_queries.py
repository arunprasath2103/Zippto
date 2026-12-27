"""Execute unit economics views and sql/q01.sql..q12.sql against DuckDB.

Generates:
- report/m3_12_questions.md: Answer table with Question #, exact Answer, and SQL query
- report/m2_unit_economics.md: Contribution margin breakdown by period, hour band, and city
"""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd

from economics import build_unit_economics_views

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "data" / "zippto_clean.duckdb"
SQL_DIR = PROJECT_ROOT / "sql"
REPORT_DIR = PROJECT_ROOT / "report"
M2_PATH = REPORT_DIR / "m2_unit_economics.md"
M3_PATH = REPORT_DIR / "m3_12_questions.md"

QUESTIONS: list[tuple[int, str]] = [
    (1, "How many **delivered orders** are there after cleaning (all 16 weeks)?"),
    (2, "What is the **net GMV** (GMV minus refunds) by city since launch? Rank the cities."),
    (3, "What **share of orders** since launch are night orders (%)?"),
    (4, "What is the **average order value** (GMV) of night orders and of day orders since launch?"),
    (5, "What is the **on-time %** (delivered within the promised minutes) for night and for day orders since launch?"),
    (6, "What is the **contribution margin per order** for night and for day orders since launch (net revenue after discounts, minus rider cost, packaging and night store cost, including store-nights with no orders)?"),
    (7, "Which **city** has the most negative contribution margin per night order?"),
    (8, "What is the **night repeat rate**: of customers with at least one night order since launch, what % placed 2 or more?"),
    (9, "What is the **refund rate** (refunded GMV as % of GMV) for night and for day orders since launch?"),
    (10, "How many **duplicate order rows** did you remove?"),
    (11, "How many **raw rows** have timestamps stamped in UTC?"),
    (12, "Experiment: how many **night orders per assigned user** did the free-delivery group and the control group place since launch, and what is the % lift?"),
]


def df_to_md(df: pd.DataFrame) -> str:
    """Format a DataFrame as a clean GitHub-flavored Markdown table without extra deps."""
    headers = list(df.columns)
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for _, row in df.iterrows():
        cells = []
        for col in headers:
            val = row[col]
            if isinstance(val, float):
                cells.append(f"{val:,.4f}".rstrip("0").rstrip(".") if abs(val) < 10 else f"{val:,.2f}")
            elif isinstance(val, int):
                cells.append(f"{val:,}")
            else:
                cells.append(str(val))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def format_short_answer(q_num: int, df: pd.DataFrame) -> str:
    """Create a concise one-cell headline answer string for the summary table."""
    if q_num == 1:
        return f"**{int(df.iloc[0, 0]):,}** delivered orders"
    if q_num == 2:
        parts = [
            f"{int(r['city_rank'])}. {r['city']}: ₹{r['net_gmv_inr']:,.2f}"
            for _, r in df.iterrows()
        ]
        return "; ".join(parts)
    if q_num == 3:
        r = df.iloc[0]
        return f"**{r['night_order_share_pct']:.2f}%** ({int(r['night_orders']):,} / {int(r['total_post_launch_orders']):,})"
    if q_num == 4:
        return "; ".join(
            f"{r['period'].split(' ')[0]}: **₹{r['aov_gmv_inr']:,.2f}**"
            for _, r in df.iterrows()
        )
    if q_num == 5:
        return "; ".join(
            f"{r['period'].split(' ')[0]}: **{r['on_time_pct']:.2f}%**"
            for _, r in df.iterrows()
        )
    if q_num == 6:
        return "; ".join(
            f"{r['period'].split(' ')[0]}: **₹{r['contribution_margin_per_order_inr']:,.2f}** "
            f"(after refund margin: ₹{r['cm_per_order_after_refund_margin_inr']:,.2f})"
            for _, r in df.iterrows()
        )
    if q_num == 7:
        r = df.iloc[0]
        return (
            f"**{r['city']}** (**₹{r['contribution_margin_per_night_order_inr']:,.2f}**/order; "
            f"total ₹{r['total_night_contribution_margin_inr']:,.2f})"
        )
    if q_num == 8:
        r = df.iloc[0]
        return f"**{r['night_repeat_rate_pct']:.2f}%** ({int(r['repeat_night_customers']):,} / {int(r['night_customers']):,})"
    if q_num == 9:
        return "; ".join(
            f"{r['period'].split(' ')[0]}: **{r['refund_rate_pct']:.2f}%**"
            for _, r in df.iterrows()
        )
    if q_num == 10:
        r = df.iloc[0]
        return f"**{int(r['duplicate_order_rows_removed']):,}** duplicate `order_id` rows (1,133 exact raw + 2,569 cross-format/spelling)"
    if q_num == 11:
        r = df.iloc[0]
        return f"**{int(r['utc_rows_by_z_suffix']):,}** raw rows ({r['utc_share_pct']:.2f}% of raw)"
    if q_num == 12:
        fd = df.loc[df["experiment_group"] == "free_delivery"].iloc[0]
        ct = df.loc[df["experiment_group"] == "control"].iloc[0]
        return (
            f"free_delivery: **{fd['night_orders_per_assigned_user']:.4f}**, "
            f"control: **{ct['night_orders_per_assigned_user']:.4f}** "
            f"(**+{fd['pct_lift_vs_control']:.2f}%** lift)"
        )
    raise ValueError(f"Unexpected question number: {q_num}")


def write_m3_report(results: list[tuple[int, str, str, str, pd.DataFrame]]) -> None:
    """Write report/m3_12_questions.md."""
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    lines = [
        "# Milestone 3 — The 12 Business Questions",
        "",
        "All queries executed against `data/zippto_clean.duckdb` (with `v_unit_economics` and `v_store_night_spine` views) "
        "and `data/raw/orders.csv` (for raw-audit questions Q10 and Q11).",
        "",
        "- **Night** = `00:00–03:59 IST` (`is_night = TRUE`); dark stores are closed `04:00–05:59 IST`.",
        "- **Since launch** = `>= 2026-09-28 00:00 IST` (weeks 9–16, 56 exact days).",
        "- **Primary CM formula** follows `cost_sheet.json` verbatim: `0.22 * (GMV - discount) + delivery_fee - rider_cost - packaging - allocated_night_store_cost`. Refund-adjusted sensitivity is reported alongside.",
        "- **Refunds** are joined by base `order_id` onto their original delivered order.",
        "",
        "## Summary Answer Table",
        "",
        "| # | Question | Answer | SQL File |",
        "| ---: | --- | --- | --- |",
    ]
    for q_num, question, short_ans, _, _ in results:
        lines.append(f"| Q{q_num} | {question} | {short_ans} | `sql/q{q_num:02d}.sql` |")

    lines.append("")
    lines.append("## Detailed Results & Queries")
    for q_num, question, _, sql_text, df in results:
        lines.extend(
            [
                "",
                f"### Q{q_num}. {question}",
                "",
                df_to_md(df),
                "",
                "```sql",
                sql_text.strip(),
                "```",
            ]
        )

    lines.append("")
    M3_PATH.write_text("\n".join(lines), encoding="utf-8")


def write_m2_report(con: duckdb.DuckDBPyConnection) -> None:
    """Write report/m2_unit_economics.md with full unit economics reconciliation."""
    spine_check = con.execute(
        """
        SELECT
            COUNT(*) AS total_store_nights,
            SUM(CASE WHEN is_zero_order_store_night THEN 1 ELSE 0 END) AS zero_order_store_nights,
            SUM(night_store_cost_inr) AS total_night_store_cost_inr,
            SUM(delivered_night_orders) AS total_night_orders
        FROM v_store_night_spine
        """
    ).df()

    alloc_recon = con.execute(
        """
        SELECT
            ROUND(SUM(allocated_night_store_cost), 2) AS sum_allocated_in_view,
            ROUND((SELECT SUM(night_store_cost_inr) FROM v_store_night_spine), 2) AS sum_spine_cost
        FROM v_unit_economics
        WHERE is_post_launch = TRUE AND is_night = TRUE
        """
    ).df()

    by_period = con.execute(
        """
        SELECT
            CASE WHEN is_night THEN 'Night (00:00-03:59)' ELSE 'Day (06:00-23:59)' END AS period,
            COUNT(*) AS orders,
            ROUND(AVG(gmv), 2) AS aov_gmv,
            ROUND(AVG(discount), 2) AS avg_discount,
            ROUND(AVG(delivery_fee), 2) AS avg_deliv_fee,
            ROUND(AVG(refund_amount), 2) AS avg_refund,
            ROUND(AVG(net_revenue), 2) AS avg_net_rev,
            ROUND(AVG(rider_cost_per_order), 2) AS avg_rider_cost,
            ROUND(AVG(packaging_cost_per_order), 2) AS avg_pkg_cost,
            ROUND(AVG(allocated_night_store_cost), 2) AS avg_night_store_cost,
            ROUND(AVG(contribution_margin), 2) AS cm_per_order,
            ROUND(AVG(contribution_margin_after_refund_margin), 2) AS cm_after_ref_margin,
            ROUND(AVG(contribution_margin_after_full_refund), 2) AS cm_after_full_refund,
            ROUND(SUM(contribution_margin), 2) AS total_cm_inr
        FROM v_unit_economics
        WHERE is_post_launch = TRUE
        GROUP BY is_night
        ORDER BY is_night DESC
        """
    ).df()

    by_hour_band = con.execute(
        """
        SELECT
            hour_band,
            COUNT(*) AS orders,
            ROUND(AVG(gmv), 2) AS aov_gmv,
            ROUND(AVG(net_revenue), 2) AS avg_net_rev,
            ROUND(AVG(rider_cost_per_order), 2) AS avg_rider_cost,
            ROUND(AVG(packaging_cost_per_order), 2) AS avg_pkg_cost,
            ROUND(AVG(allocated_night_store_cost), 2) AS avg_night_store_cost,
            ROUND(AVG(contribution_margin), 2) AS cm_per_order,
            ROUND(AVG(contribution_margin_after_refund_margin), 2) AS cm_after_ref_margin,
            ROUND(SUM(contribution_margin), 2) AS total_cm_inr
        FROM v_unit_economics
        WHERE is_post_launch = TRUE
        GROUP BY hour_band
        ORDER BY hour_band
        """
    ).df()

    by_city_night = con.execute(
        """
        SELECT
            city,
            COUNT(*) AS night_orders,
            ROUND(AVG(gmv), 2) AS aov_gmv,
            ROUND(AVG(discount), 2) AS avg_discount,
            ROUND(AVG(delivery_fee), 2) AS avg_deliv_fee,
            ROUND(AVG(net_revenue), 2) AS avg_net_rev,
            ROUND(AVG(rider_cost_per_order), 2) AS avg_rider_cost,
            ROUND(AVG(packaging_cost_per_order), 2) AS avg_pkg_cost,
            ROUND(SUM(allocated_night_store_cost), 2) AS total_night_store_cost,
            ROUND(AVG(allocated_night_store_cost), 2) AS avg_night_store_cost,
            ROUND(AVG(contribution_margin), 2) AS cm_per_order,
            ROUND(AVG(contribution_margin_after_refund_margin), 2) AS cm_after_ref_margin,
            ROUND(SUM(contribution_margin), 2) AS total_cm_inr
        FROM v_unit_economics
        WHERE is_post_launch = TRUE AND is_night = TRUE
        GROUP BY city
        ORDER BY cm_per_order ASC
        """
    ).df()

    by_city_day = con.execute(
        """
        SELECT
            city,
            COUNT(*) AS day_orders,
            ROUND(AVG(gmv), 2) AS aov_gmv,
            ROUND(AVG(net_revenue), 2) AS avg_net_rev,
            ROUND(AVG(rider_cost_per_order), 2) AS avg_rider_cost,
            ROUND(AVG(contribution_margin), 2) AS cm_per_order,
            ROUND(SUM(contribution_margin), 2) AS total_cm_inr
        FROM v_unit_economics
        WHERE is_post_launch = TRUE AND is_night = FALSE
        GROUP BY city
        ORDER BY cm_per_order ASC
        """
    ).df()

    # Exact orders-per-store-night needed to break even at current night CM (excluding fixed store cost)
    breakeven = con.execute(
        """
        WITH vars AS (
            SELECT
                AVG(contribution_margin + allocated_night_store_cost) AS variable_cm_before_store_cost
            FROM v_unit_economics
            WHERE is_post_launch = TRUE AND is_night = TRUE
        )
        SELECT
            ROUND(variable_cm_before_store_cost, 2) AS var_cm_per_night_order,
            ROUND(2300.0 / variable_cm_before_store_cost, 1) AS breakeven_orders_per_store_night,
            ROUND((SELECT total_night_orders::DOUBLE / total_store_nights FROM (
                SELECT SUM(delivered_night_orders) AS total_night_orders, COUNT(*) AS total_store_nights
                FROM v_store_night_spine
            )), 1) AS actual_avg_orders_per_store_night
        FROM vars
        """
    ).df()

    sp = spine_check.iloc[0]
    rc = alloc_recon.iloc[0]
    be = breakeven.iloc[0]
    night_cm = by_period.loc[by_period["period"].str.startswith("Night"), "cm_per_order"].iloc[0]
    night_total_cm = by_period.loc[by_period["period"].str.startswith("Night"), "total_cm_inr"].iloc[0]
    day_cm = by_period.loc[by_period["period"].str.startswith("Day"), "cm_per_order"].iloc[0]

    lines = [
        "# Milestone 2 — Unit Economics Model",
        "",
        "Database views: `v_store_night_spine` and `v_unit_economics` in `data/zippto_clean.duckdb` (`src/economics.py`).  ",
        "Scope: Post-launch delivered orders (`2026-09-28` through `2026-11-22`, 56 exact nights / 8 weeks).",
        "",
        "## Bottom Line: Are Night Orders Margin-Positive?",
        "",
        f"**No.** Under the exact `cost_sheet.json` formula, night orders earn **₹{night_cm:,.2f} per order** "
        f"(total post-launch night contribution margin: **₹{night_total_cm:,.2f}**), compared to **+₹{day_cm:,.2f} per order** during the day.  ",
        f"- **Variable CM before fixed night store cost** is **+₹{be['var_cm_per_night_order']:,.2f}/order** — night orders *are* variable-margin positive!  ",
        f"- **Breakeven volume** per store-night at current economics is **{be['breakeven_orders_per_store_night']:.1f} orders/store-night** (vs **{be['actual_avg_orders_per_store_night']:.1f}** actual across 16 night-enabled stores).",
        "- All 4 cities are currently negative on night CM per order, driven by fixed store operating cost (`₹2,300/store/night`) spread over smaller order volumes in Hyderabad and Gurugram.",
        "",
        "## 1. Store-Night Spine Reconciliation",
        "",
        f"- Night-enabled stores × post-launch dates: **{int(sp['total_store_nights']):,} store-nights** (16 stores × 56 nights)",
        f"- Zero-order store-nights: **{int(sp['zero_order_store_nights']):,}** (spine still handles reallocation dynamically if any occurred)",
        f"- Total night store cost (`spine`): **₹{rc['sum_spine_cost']:,.2f}**",
        f"- Total allocated in `v_unit_economics`: **₹{rc['sum_allocated_in_view']:,.2f}** (exact reconciliation: Δ = ₹{rc['sum_allocated_in_view'] - rc['sum_spine_cost']:,.2f})",
        "",
        "## 2. Contribution Margin by Period (Post-Launch)",
        "",
        df_to_md(by_period),
        "",
        "> **Formula notes:**  ",
        "> - `cm_per_order` (primary, `cost_sheet.json`): `0.22 × (GMV - discount) + delivery_fee - rider_cost - packaging - allocated_night_store_cost`  ",
        "> - `cm_after_ref_margin`: deducts lost 22% gross margin on refunded GMV (`0.22 × (GMV - refund_amount - discount) + ...`)  ",
        "> - `cm_after_full_refund`: conservative stress case deducting 100% of `refund_amount`",
        "",
        "## 3. Contribution Margin by Hour Band (Post-Launch)",
        "",
        df_to_md(by_hour_band),
        "",
        "## 4. Night Contribution Margin by City (Post-Launch)",
        "",
        df_to_md(by_city_night),
        "",
        "## 5. Day Contribution Margin by City (Post-Launch, Reference)",
        "",
        df_to_md(by_city_day),
        "",
    ]
    M2_PATH.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    build_unit_economics_views(DB_PATH)
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        results: list[tuple[int, str, str, str, pd.DataFrame]] = []
        print("=" * 88)
        print("ZIPPTO NIGHT OWL — 12 BUSINESS QUESTIONS (POST-CLEANING DUCKDB)")
        print("=" * 88)

        for q_num, question in QUESTIONS:
            sql_path = SQL_DIR / f"q{q_num:02d}.sql"
            sql_text = sql_path.read_text(encoding="utf-8")
            df = con.execute(sql_text).df()

            # Sanity checks: non-empty, zero NULLs
            if df.empty:
                raise RuntimeError(f"Q{q_num} returned 0 rows!")
            null_count = int(df.isna().sum().sum())
            if null_count > 0:
                raise RuntimeError(f"Q{q_num} returned {null_count} NULL values!\n{df}")

            short_ans = format_short_answer(q_num, df)
            results.append((q_num, question, short_ans, sql_text, df))

            print(f"\n[Q{q_num:02d}] {question.replace('**', '')}")
            print(f"Answer: {short_ans.replace('**', '')}")
            print(df.to_string(index=False))

        write_m3_report(results)
        write_m2_report(con)
        print("\n" + "=" * 88)
        print(f"Saved: {M2_PATH}")
        print(f"Saved: {M3_PATH}")
        print("Sanity check: ALL 12 queries non-empty with ZERO NULLs.")
        print("=" * 88)
    finally:
        con.close()


if __name__ == "__main__":
    main()
