"""Programmatically verify every headline number in report/FINAL_REPORT.md
against live DuckDB queries (sql/q01.sql..q12.sql) and processed CSV outputs.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import duckdb
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "data" / "zippto_clean.duckdb"
SQL_DIR = PROJECT_ROOT / "sql"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
REPORT_PATH = PROJECT_ROOT / "report" / "FINAL_REPORT.md"


def run_check(report_text: str, label: str, expected_substr: str) -> bool:
    ok = expected_substr in report_text
    status = "PASS" if ok else "FAIL"
    print(f"  [{status}] {label}: expected '{expected_substr}'")
    return ok


def main() -> None:
    if not REPORT_PATH.exists():
        print(f"Missing report: {REPORT_PATH}")
        sys.exit(1)

    text = REPORT_PATH.read_text(encoding="utf-8")
    con = duckdb.connect(str(DB_PATH), read_only=True)
    checks: list[bool] = []

    try:
        print("=" * 80)
        print("CONSISTENCY VERIFICATION — report/FINAL_REPORT.md vs. DuckDB & CSVs")
        print("=" * 80)

        # Q1
        q1 = con.execute((SQL_DIR / "q01.sql").read_text(encoding="utf-8")).fetchone()[0]
        checks.append(run_check(text, "Q1 delivered orders", f"{int(q1):,}"))

        # Q2
        q2 = con.execute((SQL_DIR / "q02.sql").read_text(encoding="utf-8")).df()
        for _, r in q2.iterrows():
            checks.append(
                run_check(text, f"Q2 net GMV {r['city']}", f"{r['net_gmv_inr']:,.2f}")
            )

        # Q3
        q3 = con.execute((SQL_DIR / "q03.sql").read_text(encoding="utf-8")).df().iloc[0]
        checks.append(run_check(text, "Q3 night share %", f"{q3['night_order_share_pct']:.2f}%"))
        checks.append(run_check(text, "Q3 night orders", f"{int(q3['night_orders']):,}"))
        checks.append(run_check(text, "Q3 post-launch total", f"{int(q3['total_post_launch_orders']):,}"))

        # Q4
        q4 = con.execute((SQL_DIR / "q04.sql").read_text(encoding="utf-8")).df()
        for _, r in q4.iterrows():
            tag = "Night" if "Night" in r["period"] else "Day"
            checks.append(run_check(text, f"Q4 {tag} AOV", f"{r['aov_gmv_inr']:,.2f}"))

        # Q5
        q5 = con.execute((SQL_DIR / "q05.sql").read_text(encoding="utf-8")).df()
        for _, r in q5.iterrows():
            tag = "Night" if "Night" in r["period"] else "Day"
            checks.append(run_check(text, f"Q5 {tag} on-time %", f"{r['on_time_pct']:.2f}%"))

        # Q6
        q6 = con.execute((SQL_DIR / "q06.sql").read_text(encoding="utf-8")).df()
        for _, r in q6.iterrows():
            tag = "Night" if "Night" in r["period"] else "Day"
            checks.append(
                run_check(text, f"Q6 {tag} CM/order", f"{r['contribution_margin_per_order_inr']:,.2f}")
            )
            checks.append(
                run_check(
                    text,
                    f"Q6 {tag} CM after refund margin",
                    f"{r['cm_per_order_after_refund_margin_inr']:,.2f}",
                )
            )

        # Q7
        q7 = con.execute((SQL_DIR / "q07.sql").read_text(encoding="utf-8")).df()
        worst = q7.iloc[0]
        checks.append(run_check(text, "Q7 worst city", str(worst["city"])))
        for _, r in q7.iterrows():
            checks.append(
                run_check(
                    text,
                    f"Q7 {r['city']} CM/order",
                    f"{r['contribution_margin_per_night_order_inr']:,.2f}",
                )
            )

        # Q8
        q8 = con.execute((SQL_DIR / "q08.sql").read_text(encoding="utf-8")).df().iloc[0]
        checks.append(run_check(text, "Q8 repeat rate %", f"{q8['night_repeat_rate_pct']:.2f}%"))
        checks.append(run_check(text, "Q8 repeat customers", f"{int(q8['repeat_night_customers']):,}"))
        checks.append(run_check(text, "Q8 night customers", f"{int(q8['night_customers']):,}"))

        # Q9
        q9 = con.execute((SQL_DIR / "q09.sql").read_text(encoding="utf-8")).df()
        for _, r in q9.iterrows():
            tag = "Night" if "Night" in r["period"] else "Day"
            checks.append(run_check(text, f"Q9 {tag} refund rate %", f"{r['refund_rate_pct']:.2f}%"))
            checks.append(run_check(text, f"Q9 {tag} refunded GMV", f"{r['refunded_gmv_inr']:,.2f}"))

        # Q10
        q10 = con.execute((SQL_DIR / "q10.sql").read_text(encoding="utf-8")).df().iloc[0]
        checks.append(
            run_check(text, "Q10 duplicate rows removed", f"{int(q10['duplicate_order_rows_removed']):,}")
        )

        # Q11
        q11 = con.execute((SQL_DIR / "q11.sql").read_text(encoding="utf-8")).df().iloc[0]
        checks.append(run_check(text, "Q11 UTC raw rows", f"{int(q11['utc_rows_by_z_suffix']):,}"))
        checks.append(run_check(text, "Q11 UTC share %", f"{q11['utc_share_pct']:.2f}%"))

        # Q12
        q12 = con.execute((SQL_DIR / "q12.sql").read_text(encoding="utf-8")).df()
        fd = q12.loc[q12["experiment_group"] == "free_delivery"].iloc[0]
        ct = q12.loc[q12["experiment_group"] == "control"].iloc[0]
        checks.append(
            run_check(text, "Q12 free_delivery orders/user", f"{fd['night_orders_per_assigned_user']:.4f}")
        )
        checks.append(
            run_check(text, "Q12 control orders/user", f"{ct['night_orders_per_assigned_user']:.4f}")
        )
        checks.append(
            run_check(text, "Q12 % lift", f"+{fd['pct_lift_vs_control']:.2f}%")
        )

        # Store-night spine reconciliation
        spine = con.execute(
            "SELECT COUNT(*), SUM(night_store_cost_inr) FROM v_store_night_spine"
        ).fetchone()
        checks.append(run_check(text, "Spine store-nights", f"{int(spine[0]):,}"))
        checks.append(run_check(text, "Spine total cost", f"{spine[1]:,.2f}"))

        # Experiment weekly novelty (Wk 1 and Wk 8)
        wk_df = pd.read_csv(PROCESSED_DIR / "experiment_weekly_lift.csv")
        wk1_lift = wk_df.iloc[0]["lift_pct"]
        wk8_lift = wk_df.iloc[-1]["lift_pct"]
        checks.append(run_check(text, "M4 Week 1 lift", f"+{wk1_lift:.2f}%"))
        checks.append(run_check(text, "M4 Week 8 lift", f"{wk8_lift:.2f}".replace("-", "")))

        # Check no real unquoted "+-" typo anywhere outside inline backticks
        text_no_code = re.sub(r"`[^`]*`", "", text)
        no_plus_minus = "+-" not in text_no_code
        checks.append(no_plus_minus)
        print(f"  [{'PASS' if no_plus_minus else 'FAIL'}] Formatting check: no unquoted '+-' sign typos")

        # Forecast total
        fc_df = pd.read_csv(PROCESSED_DIR / "night_forecast.csv")
        fut = fc_df[fc_df["type"] == "forecast"]
        fc_total = fut["forecast_night_orders"].sum()
        checks.append(run_check(text, "Bonus 2 forecast 28d total", f"{fc_total:,.0f}"))
        checks.append(run_check(text, "Bonus 2 forecast daily avg", f"{fut['forecast_night_orders'].mean():.1f}"))

        # Ensure all 7 required sections exist
        for heading in [
            "CFO Memo (M6)",
            "M1 — Data Quality Audit",
            "M2 — Unit Economics Model",
            "M3 — The 12 Business Questions",
            "M4 — A/B Experiment Readout",
            "M7 — AI Judgment & Verification",
            "Bonus Analyses",
        ]:
            ok = heading in text
            checks.append(ok)
            print(f"  [{'PASS' if ok else 'FAIL'}] Section present: {heading}")

    finally:
        con.close()

    passed = sum(checks)
    total = len(checks)
    print("=" * 80)
    print(f"RESULT: {passed} / {total} consistency checks PASSED")
    print("=" * 80)
    if passed != total:
        sys.exit(1)


if __name__ == "__main__":
    main()
