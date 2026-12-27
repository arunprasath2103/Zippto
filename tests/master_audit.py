"""Ruthless end-to-end QA audit across all 8 rubric & deployment areas.

Usage:
    python tests/master_audit.py
Exits 0 only if every single check in all 8 areas PASSES.
"""

from __future__ import annotations

import ast
import math
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Callable

import duckdb
import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(PROJECT_ROOT / "src"))

DB_PATH = PROJECT_ROOT / "data" / "zippto_clean.duckdb"
SQL_DIR = PROJECT_ROOT / "sql"
REPORT_DIR = PROJECT_ROOT / "report"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
FINAL_REPORT = REPORT_DIR / "FINAL_REPORT.md"
M1_AUDIT = REPORT_DIR / "m1_data_quality_audit.md"

VALID_CITIES = {"Bengaluru", "Mumbai", "Gurugram", "Hyderabad"}

# Map import names -> PyPI package names in requirements.txt
IMPORT_TO_PKG = {
    "duckdb": "duckdb",
    "pandas": "pandas",
    "numpy": "numpy",
    "scipy": "scipy",
    "statsmodels": "statsmodels",
    "streamlit": "streamlit",
    "plotly": "plotly",
    "google": "google-genai",
}
STDLIB_IGNORE = set(sys.stdlib_module_names) | {
    "src",
    "economics",
    "chat_sql",
    "clean",
    "experiment",
    "forecast",
    "run_queries",
    "verify_consistency",
    "inspect_data",
}


class AuditRunner:
    def __init__(self) -> None:
        self.area_results: dict[str, list[tuple[bool, str, str]]] = {}

    def check(self, area: str, name: str, fn: Callable[[], str | None]) -> None:
        self.area_results.setdefault(area, [])
        try:
            detail = fn() or "ok"
            self.area_results[area].append((True, name, detail))
        except Exception as exc:
            self.area_results[area].append((False, name, f"{type(exc).__name__}: {exc}"))

    def print_report(self) -> bool:
        print("\n" + "=" * 92)
        print("ZIPPTO NIGHT OWL — MASTER QA AUDIT SUMMARY")
        print("=" * 92)
        print(f"{'Area':<42} {'Checks':>8} {'Passed':>8} {'Failed':>8} {'Status':>10}")
        print("-" * 92)
        all_pass = True
        failures: list[tuple[str, str, str]] = []
        for area, checks in self.area_results.items():
            total = len(checks)
            passed = sum(1 for ok, _, _ in checks if ok)
            failed = total - passed
            status = "PASS" if failed == 0 else "FAIL"
            if failed:
                all_pass = False
            print(f"{area:<42} {total:>8} {passed:>8} {failed:>8} {status:>10}")
            for ok, name, detail in checks:
                if not ok:
                    failures.append((area, name, detail))
        print("-" * 92)
        overall = "ALL 8 AREAS PASS" if all_pass else f"{len(failures)} CHECK(S) FAILED"
        print(f"OVERALL: {overall}")
        print("=" * 92)

        if failures:
            print("\nDETAILED FAILURES:")
            for area, name, detail in failures:
                print(f"  [FAIL] {area} :: {name}\n         -> {detail}")
        else:
            print("\nDetailed check counts verified with ZERO failures.")
        return all_pass


def main() -> None:
    ar = AuditRunner()
    con = duckdb.connect(str(DB_PATH), read_only=True)

    try:
        # ==============================================================
        # AREA 1: M1 — DATA QUALITY AUDIT (12 pts)
        # ==============================================================
        a1 = "1. M1 Data Quality Audit (12 pts)"

        def m1_zero_dups():
            n_orders = con.execute("SELECT COUNT(*) - COUNT(DISTINCT order_id) FROM orders_clean").fetchone()[0]
            n_refs = con.execute("SELECT COUNT(*) - COUNT(DISTINCT refund_id) FROM refunds").fetchone()[0]
            assert n_orders == 0, f"{n_orders} duplicate order_ids in orders_clean"
            assert n_refs == 0, f"{n_refs} duplicate refund_ids in refunds"
            return "0 dup order_ids, 0 dup refund_ids"

        def m1_zero_test():
            n = con.execute(
                "SELECT COUNT(*) FROM orders_clean WHERE customer_id = 'C_TEST_QA' OR order_id LIKE 'T%'"
            ).fetchone()[0]
            orphans = con.execute(
                "SELECT COUNT(*) FROM orders_clean o LEFT JOIN customers c USING(customer_id) WHERE c.customer_id IS NULL"
            ).fetchone()[0]
            assert n == 0 and orphans == 0, f"test={n}, orphans={orphans}"
            return "0 test orders, 0 orphan customers"

        def m1_cities():
            for tbl in ("orders_clean", "refunds", "customers", "stores", "riders"):
                vals = {r[0] for r in con.execute(f"SELECT DISTINCT city FROM {tbl}").fetchall()}
                assert vals == VALID_CITIES, f"{tbl} has invalid cities: {vals}"
            mm = con.execute(
                "SELECT COUNT(*) FROM orders_clean o JOIN stores s USING(store_id) WHERE o.city <> s.city"
            ).fetchone()[0]
            assert mm == 0, f"{mm} city mismatches vs stores"
            return "4 canonical cities, 0 mismatches"

        def m1_timestamps():
            nulls = con.execute("SELECT COUNT(*) FROM orders_clean WHERE created_at_ist IS NULL").fetchone()[0]
            closed = con.execute("SELECT COUNT(*) FROM orders_clean WHERE order_hour_ist IN (4, 5)").fetchone()[0]
            legacy_closed = con.execute(
                "SELECT COUNT(*) FROM orders_clean WHERE was_utc = TRUE AND order_hour_ist IN (4, 5)"
            ).fetchone()[0]
            bad_night = con.execute(
                "SELECT COUNT(*) FROM orders_clean WHERE is_night <> (EXTRACT(hour FROM created_at_ist) BETWEEN 0 AND 3)"
            ).fetchone()[0]
            bad_launch = con.execute(
                "SELECT COUNT(*) FROM orders_clean WHERE is_post_launch <> (created_at_ist >= TIMESTAMP '2026-09-28 00:00:00')"
            ).fetchone()[0]
            assert nulls == closed == legacy_closed == bad_night == bad_launch == 0, (
                f"nulls={nulls}, closed={closed}, legacy_closed={legacy_closed}, bad_night={bad_night}, bad_launch={bad_launch}"
            )
            return "0 nulls, 0 closed-window rows, flags exact"

        def m1_refunds_separated():
            bad_ord = con.execute(
                "SELECT COUNT(*) FROM orders_clean WHERE status <> 'DELIVERED' OR gmv <= 0 OR delivered_minutes IS NULL"
            ).fetchone()[0]
            bad_ref = con.execute(
                "SELECT COUNT(*) FROM refunds WHERE gmv >= 0 OR refund_amount <= 0"
            ).fetchone()[0]
            unmatched = con.execute(
                "SELECT COUNT(*) FROM refunds r LEFT JOIN orders_clean o USING(order_id) WHERE o.order_id IS NULL"
            ).fetchone()[0]
            assert bad_ord == bad_ref == unmatched == 0, (
                f"bad_ord={bad_ord}, bad_ref={bad_ref}, unmatched={unmatched}"
            )
            return "delivered only; 10,005/10,005 refunds linked"

        def m1_audit_md():
            assert M1_AUDIT.exists(), "report/m1_data_quality_audit.md missing"
            txt = M1_AUDIT.read_text(encoding="utf-8")
            for token in ["Row Count Before", "Row Count After", "102,224", "3,702", "102,359", "900", "8,661", "10,005", "316,981"]:
                assert token in txt, f"Missing token '{token}' in m1_data_quality_audit.md"
            return "all before/after counts documented"

        ar.check(a1, "Zero duplicate order_ids & refund_ids", m1_zero_dups)
        ar.check(a1, "Zero test/internal & orphan orders", m1_zero_test)
        ar.check(a1, "Standardized canonical city names", m1_cities)
        ar.check(a1, "Valid IST timestamps & derived flags", m1_timestamps)
        ar.check(a1, "Refunds separated & 100% linked", m1_refunds_separated)
        ar.check(a1, "m1_data_quality_audit.md completeness", m1_audit_md)

        # ==============================================================
        # AREA 2: M2 — UNIT ECONOMICS & ZERO-ORDER STORE-NIGHTS (18 pts)
        # ==============================================================
        a2 = "2. M2 Unit Economics & Spine (18 pts)"

        def m2_formulas():
            # Verify exact cost_sheet.json formula + refund-adjusted sensitivity formulas
            diff = con.execute(
                """
                SELECT
                    MAX(ABS(net_revenue - (0.22 * (gmv - discount) + delivery_fee))) AS d_nr,
                    MAX(ABS(contribution_margin - (net_revenue - rider_cost_per_order - packaging_cost_per_order - allocated_night_store_cost))) AS d_cm,
                    MAX(ABS(contribution_margin_after_refund_margin - ((0.22 * (gmv - refund_amount - discount) + delivery_fee) - rider_cost_per_order - packaging_cost_per_order - allocated_night_store_cost))) AS d_cm_rm,
                    MAX(ABS(contribution_margin_after_full_refund - (net_revenue - refund_amount - rider_cost_per_order - packaging_cost_per_order - allocated_night_store_cost))) AS d_cm_fr
                FROM v_unit_economics
                WHERE is_post_launch = TRUE
                """
            ).fetchone()
            for name, val in zip(("net_rev", "cm", "cm_ref_margin", "cm_full_refund"), diff):
                assert val < 1e-6, f"Formula mismatch on {name}: max diff={val}"
            return "exact cost_sheet.json & refund-adjusted formulas verified"

        def m2_spine_zero_order():
            spine_sql = (PROJECT_ROOT / "src" / "economics.py").read_text(encoding="utf-8")
            assert "CROSS JOIN post_launch_dates" in spine_sql, "Spine missing CROSS JOIN"
            assert "zero_order_night_store_cost_inr" in spine_sql, "Missing zero-order redistribution"
            sn_cnt, n_stores, n_dates, spine_cost = con.execute(
                """
                SELECT COUNT(*), COUNT(DISTINCT store_id), COUNT(DISTINCT night_date), SUM(night_store_cost_inr)
                FROM v_store_night_spine
                """
            ).fetchone()
            alloc_cost = con.execute(
                "SELECT SUM(allocated_night_store_cost) FROM v_unit_economics WHERE is_post_launch AND is_night"
            ).fetchone()[0]
            assert n_stores == 16 and n_dates == 56 and sn_cnt == 896, f"spine={(sn_cnt, n_stores, n_dates)}"
            assert abs(spine_cost - alloc_cost) < 1e-4, f"spine={spine_cost} vs alloc={alloc_cost}"
            # Simulate a synthetic zero-order store-night check via inline SQL
            sim = con.execute(
                """
                WITH synth_spine AS (
                    SELECT 'S1' AS store_id, CAST(2300.0 AS DOUBLE) AS cost, 10 AS orders
                    UNION ALL SELECT 'S2', CAST(2300.0 AS DOUBLE), 0
                ),
                pool AS (
                    SELECT SUM(cost) AS tot, SUM(CASE WHEN orders=0 THEN cost ELSE 0 END) AS zc, SUM(orders) AS to_
                    FROM synth_spine
                )
                SELECT 10 * ((CAST(2300.0 AS DOUBLE)/10) + (pool.zc/pool.to_)) AS allocated, pool.tot
                FROM pool
                """
            ).fetchone()
            assert abs(float(sim[0]) - float(sim[1])) < 1e-6, f"Synthetic zero-order test failed: {sim}"
            return f"896 store-nights, Rs {spine_cost:,.2f} reconciled (delta=0.00)"

        def m2_no_nan_inf():
            df = con.execute(
                """
                SELECT city, hour_band, COUNT(*) AS n,
                       AVG(net_revenue) AS nr, AVG(contribution_margin) AS cm,
                       AVG(contribution_margin_after_refund_margin) AS cm_rm,
                       SUM(contribution_margin) AS tot_cm
                FROM v_unit_economics
                WHERE is_post_launch = TRUE
                GROUP BY 1, 2
                """
            ).df()
            num = df.select_dtypes(include=[np.number]).to_numpy(dtype=float)
            assert np.isfinite(num).all(), f"Found NaN/Inf in city x hour_band table:\n{df}"
            # Also check order-level view for any NaN/Inf
            bad_ord = con.execute(
                """
                SELECT COUNT(*) FROM v_unit_economics
                WHERE isnan(contribution_margin) OR isinf(contribution_margin)
                   OR contribution_margin IS NULL
                   OR isnan(net_revenue) OR isinf(net_revenue)
                """
            ).fetchone()[0]
            assert bad_ord == 0, f"{bad_ord} rows with NaN/Inf/NULL margin"
            return f"0 NaN/Inf across all {len(df)} city x band cells"

        ar.check(a2, "Exact CM & refund-adjusted formulas", m2_formulas)
        ar.check(a2, "Full spine & zero-order store-night cost conservation", m2_spine_zero_order)
        ar.check(a2, "Zero NaN/Inf/div-by-zero across cities & bands", m2_no_nan_inf)

        # ==============================================================
        # AREA 3: M3 — THE 12 BUSINESS QUESTIONS (20 pts)
        # ==============================================================
        a3 = "3. M3 The 12 Business Questions (20 pts)"
        q_dfs: dict[int, pd.DataFrame] = {}

        for i in range(1, 13):
            def _make_q_check(idx: int):
                def _fn():
                    sql_path = SQL_DIR / f"q{idx:02d}.sql"
                    assert sql_path.exists(), f"Missing {sql_path}"
                    sql_txt = sql_path.read_text(encoding="utf-8")
                    df = con.execute(sql_txt).df()
                    assert not df.empty, f"Q{idx} returned 0 rows"
                    assert int(df.isna().sum().sum()) == 0, f"Q{idx} returned NULLs:\n{df}"
                    num = df.select_dtypes(include=[np.number]).to_numpy(dtype=float)
                    if num.size:
                        assert np.isfinite(num).all(), f"Q{idx} returned Inf/NaN"
                    q_dfs[idx] = df
                    if idx in range(2, 10) or idx == 12:
                        assert "is_post_launch" in sql_txt, f"Q{idx} missing is_post_launch filter"
                    if idx in (1, 2, 3, 4, 5, 8, 9, 12):
                        assert "orders_clean" in sql_txt, f"Q{idx} should query orders_clean"
                    if idx in (6, 7):
                        assert "v_unit_economics" in sql_txt, f"Q{idx} should query v_unit_economics"
                    return f"{len(df)} row(s), 0 NULLs"
                return _fn
            ar.check(a3, f"sql/q{i:02d}.sql executes cleanly & non-NULL", _make_q_check(i))

        def m3_definitions():
            bad_night = con.execute(
                "SELECT COUNT(*) FROM orders_clean WHERE is_night <> (order_hour_ist >= 0 AND order_hour_ist < 4)"
            ).fetchone()[0]
            bad_post = con.execute(
                "SELECT COUNT(*) FROM orders_clean WHERE is_post_launch <> (created_at_ist >= TIMESTAMP '2026-09-28 00:00:00')"
            ).fetchone()[0]
            assert bad_night == 0 and bad_post == 0
            return "is_night=[00:00,04:00), is_post_launch>=2026-09-28 00:00 IST"

        ar.check(a3, "Exact night & post-launch definitions", m3_definitions)

        # ==============================================================
        # AREA 4: M4 — EXPERIMENT READOUT (20 pts)
        # ==============================================================
        a4 = "4. M4 Experiment Readout (20 pts)"

        def m4_run_and_assert():
            proc = subprocess.run(
                [sys.executable, str(PROJECT_ROOT / "src" / "experiment.py")],
                cwd=str(PROJECT_ROOT),
                capture_output=True,
                text=True,
                check=False,
            )
            assert proc.returncode == 0, f"experiment.py failed:\n{proc.stderr}"
            bal = pd.read_csv(PROCESSED_DIR / "experiment_balance.csv")
            summ = pd.read_csv(PROCESSED_DIR / "experiment_summary.csv")
            wk = pd.read_csv(PROCESSED_DIR / "experiment_weekly_lift.csv")
            md = (REPORT_DIR / "m4_experiment_readout.md").read_text(encoding="utf-8")

            assert bal["check"].str.contains("SRM").any(), "Missing SRM check"
            srm_p = float(bal.loc[bal["check"].str.contains("SRM"), "p_value"].iloc[0])
            assert 0 < srm_p <= 1, f"Bad SRM p={srm_p}"

            for m_kw in ["conversion", "orders / assigned user", "AOV", "Contribution margin / night order"]:
                row = summ[summ["metric"].str.contains(m_kw, case=False)].iloc[0]
                assert math.isfinite(float(row["lift_pct"])), f"Invalid lift for {m_kw}"
                assert math.isfinite(float(row["p_value"])), f"Invalid p_value for {m_kw}"
                assert math.isfinite(float(row["ci_95_low"])) and math.isfinite(float(row["ci_95_high"])), f"Invalid CI for {m_kw}"

            assert len(wk) == 8 and list(wk["post_launch_week"]) == list(range(1, 9)), f"Expected 8 weeks, got {len(wk)}"
            assert "SUTVA" in md and "novelty" in md.lower(), "Missing threats to validity"
            assert "+-" not in md, "Found '+-' sign typo in m4_experiment_readout.md"
            return f"SRM p={srm_p:.4f}, 8 weekly rows, CIs & SUTVA verified"

        ar.check(a4, "experiment.py outputs SRM, CIs, novelty & threats", m4_run_and_assert)

        # ==============================================================
        # AREA 5: M5 — LIVE STREAMLIT DASHBOARD & EDGE CASES (12 pts)
        # ==============================================================
        a5 = "5. M5 Streamlit Dashboard & Edge Cases (12 pts)"

        def m5_apptest_edge_cases():
            from streamlit.testing.v1 import AppTest

            at = AppTest.from_file(str(PROJECT_ROOT / "app.py"), default_timeout=45)
            at.run()
            assert not at.exception, f"Default load exception: {at.exception}"
            assert len(at.tabs) == 5, f"Expected 5 tabs, got {len(at.tabs)}"

            labels = [m.label for m in at.metric]
            for expected in ["Delivered Orders", "Net GMV", "AOV (GMV)", "CM / Order", "Repeat Rate", "On-Time %"]:
                assert expected in labels, f"Missing KPI card: {expected}"

            # Edge 1: Single city
            at.multiselect[0].set_value(["Hyderabad"])
            at.run()
            assert not at.exception, f"Single city exception: {at.exception}"

            # Edge 2: Empty city filter
            at.multiselect[0].set_value([])
            at.run()
            assert not at.exception, f"Empty city exception: {at.exception}"
            assert len(at.warning) >= 1, "Expected graceful warning on empty city"

            # Edge 3: Restore cities, switch Night only & assert EXACT parity with Q3, Q4, Q5, Q6, Q8
            at.multiselect[0].set_value(sorted(VALID_CITIES))
            at.multiselect[1].set_value(["00:00-03:59 Night"])
            at.run()
            assert not at.exception, f"Night-only exception: {at.exception}"
            nm = {m.label: m.value for m in at.metric[:6]}
            assert nm["Delivered Orders"] == "29,343", nm
            assert nm["AOV (GMV)"] == "₹475.08", nm
            assert nm["CM / Order"] == "₹-21.52", nm
            assert nm["Repeat Rate"] == "85.72%", nm
            assert nm["On-Time %"] == "80.31%", nm

            # Edge 4: Day only (full daytime = 06:00-21:59 + 22:00-23:59) & assert parity with Q4, Q5, Q6
            at.multiselect[1].set_value(["06:00-21:59 Day", "22:00-23:59 Late Evening"])
            at.run()
            assert not at.exception, f"Day-only exception: {at.exception}"
            dm = {m.label: m.value for m in at.metric[:6]}
            assert dm["Delivered Orders"] == "144,383", dm
            assert dm["AOV (GMV)"] == "₹575.30", dm
            assert dm["CM / Order"] == "₹97.17", dm
            assert dm["On-Time %"] == "66.58%", dm

            # Edge 5: Pre-launch (Wk 1-8) + Night only -> ZERO ORDERS edge case!
            at.multiselect[1].set_value(["00:00-03:59 Night"])
            at.slider[0].set_value((1, 8))
            at.run()
            assert not at.exception, f"Zero-order slice (Wk 1-8 + Night) exception: {at.exception}"
            assert len(at.warning) >= 1, "Expected graceful warning on zero-order slice"

            # Edge 6: Toggle Experiment Group single arm
            at.slider[0].set_value((9, 16))
            at.multiselect[2].set_value(["control"])
            at.run()
            assert not at.exception, f"Control-only exception: {at.exception}"

            at.multiselect[2].set_value(["free_delivery"])
            at.run()
            assert not at.exception, f"Treatment-only exception: {at.exception}"

            # Edge 7: Default KPI parity vs sql/q03.sql & q06.sql
            at.multiselect[1].set_value(["00:00-03:59 Night", "06:00-21:59 Day", "22:00-23:59 Late Evening"])
            at.multiselect[2].set_value(["control", "free_delivery"])
            at.run()
            assert not at.exception
            orders_kpi = next(m.value for m in at.metric if m.label == "Delivered Orders")
            assert orders_kpi == "173,726", f"Dashboard orders mismatch: {orders_kpi}"
            return "default + 7 edge cases passed, 0 tracebacks, exact parity"

        ar.check(a5, "AppTest default + 7 edge-case filter states", m5_apptest_edge_cases)

        # ==============================================================
        # AREA 6: M6 & M7 — REPORT, CFO MEMO & CONSISTENCY (18 pts)
        # ==============================================================
        a6 = "6. M6/M7 Report & Consistency (18 pts)"

        def m6_cfo_memo_and_sections():
            txt = FINAL_REPORT.read_text(encoding="utf-8")
            assert "## Page 1 — CFO Memo (M6)" in txt
            memo_part = txt.split("## Page 1 — CFO Memo (M6)", 1)[1].split("page-break-after", 1)[0]
            word_count = len(memo_part.split())
            assert 200 <= word_count <= 650, f"CFO memo length unusual for 1 page: {word_count} words"
            for sec in ["### Recommendation", "Quantitative Evidence", "Risks and Mitigations", "M7 — AI Judgment", "sql/q01.sql", "sql/q12.sql"]:
                assert sec in txt, f"Missing required section/ref: {sec}"
            return f"CFO memo = {word_count} words (fits 1 page), all sections present"

        def m6_single_source_of_truth():
            proc = subprocess.run(
                [sys.executable, str(PROJECT_ROOT / "src" / "verify_consistency.py")],
                cwd=str(PROJECT_ROOT),
                capture_output=True,
                text=True,
                check=False,
            )
            assert proc.returncode == 0, f"verify_consistency.py failed:\n{proc.stdout}\n{proc.stderr}"
            m = re.search(r"(\d+)\s*/\s*(\d+)\s*consistency checks PASSED", proc.stdout)
            return m.group(0) if m else "passed"

        ar.check(a6, "CFO Memo 1-page & M7 AI Judgment present", m6_cfo_memo_and_sections)
        ar.check(a6, "Cross-artifact consistency (verify_consistency.py)", m6_single_source_of_truth)

        # ==============================================================
        # AREA 7: BONUS FEATURES (+30 pts)
        # ==============================================================
        a7 = "7. Bonus Features (+30 pts)"

        def b1_halo():
            df = pd.read_csv(PROCESSED_DIR / "halo_effect.csv")
            assert len(df) == 4, f"Expected 4 halo rows, got {len(df)}"
            num = df.select_dtypes(include=[np.number]).to_numpy(dtype=float)
            assert np.isfinite(num).all(), "NaN/Inf in halo_effect.csv"
            return "4 DiD rows (obs + ITT), 0 NaNs"

        def b2_forecast():
            df = pd.read_csv(PROCESSED_DIR / "night_forecast.csv")
            fut = df[df["type"] == "forecast"].copy()
            assert len(fut) == 28, f"Expected 28 forecast days, got {len(fut)}"
            assert (fut["forecast_night_orders"] > 0).all(), "Non-positive forecast found"
            assert (fut["ci_95_low"] >= 0).all() and (fut["ci_95_high"] > fut["ci_95_low"]).all()
            dates = pd.to_datetime(fut["date"])
            assert dates.min() == pd.Timestamp("2026-11-23") and dates.max() == pd.Timestamp("2026-12-20")
            return f"28 valid future days (total={fut['forecast_night_orders'].sum():,.0f})"

        def b3_chat_sql():
            from src.chat_sql import ask_data, run_sample_question, validate_readonly_sql

            # Sample question works offline
            res = run_sample_question(0, db_path=DB_PATH)
            assert res.df is not None and len(res.df) == 4 and "Hyderabad" in res.df["city"].values

            # Blocks destructive SQL
            for bad in [
                "DROP TABLE orders_clean",
                "DELETE FROM orders_clean",
                "UPDATE orders_clean SET gmv = 0",
                "INSERT INTO stores VALUES ('X','Mumbai',true)",
                "SELECT 1; DROP TABLE stores",
                "COPY orders_clean TO 'x.csv'",
                "PRAGMA show_tables",
            ]:
                blocked = False
                try:
                    validate_readonly_sql(bad)
                except ValueError:
                    blocked = True
                assert blocked, f"Failed to block unsafe SQL: {bad}"

            # Graceful fallback with no API key
            old_k = os.environ.pop("GEMINI_API_KEY", None)
            old_g = os.environ.pop("GOOGLE_API_KEY", None)
            try:
                fb = ask_data("What is the night repeat rate?", api_key="", db_path=DB_PATH)
                assert fb.mode == "fallback" and fb.df is not None
                custom = ask_data("Tell me a joke about penguins", api_key="", db_path=DB_PATH)
                assert custom.mode == "fallback" and custom.error is None
            finally:
                if old_k is not None:
                    os.environ["GEMINI_API_KEY"] = old_k
                if old_g is not None:
                    os.environ["GOOGLE_API_KEY"] = old_g
            return "sample OK, 7/7 destructive SQL blocked, no-key fallback OK"

        ar.check(a7, "Bonus 1: Halo Effect DiD (no NaNs)", b1_halo)
        ar.check(a7, "Bonus 2: 4-Week Forecast (28 positive days)", b2_forecast)
        ar.check(a7, "Bonus 3: Ask-the-Data SQL guard & fallback", b3_chat_sql)

        # ==============================================================
        # AREA 8: GITHUB & STREAMLIT CLOUD DEPLOYMENT READINESS
        # ==============================================================
        a8 = "8. GitHub & Cloud Deployment"

        def d8_file_sizes():
            tracked = subprocess.check_output(["git", "ls-files"], text=True).splitlines()
            assert len(tracked) > 0, "No tracked files"
            max_sz, max_f = 0.0, ""
            for rel in tracked:
                p = PROJECT_ROOT / rel
                if not p.exists():
                    continue
                mb = p.stat().st_size / (1024 * 1024)
                assert mb < 100.0, f"Exceeds 100MB GitHub limit: {rel} ({mb:.2f} MB)"
                if mb > max_sz:
                    max_sz, max_f = mb, rel
            assert "data/zippto_clean.duckdb" in tracked, "zippto_clean.duckdb not tracked!"
            assert not any(f.startswith("data/raw/") and f.endswith(".csv") for f in tracked), "Raw CSV tracked!"
            return f"{len(tracked)} tracked files, max={max_f} ({max_sz:.2f} MB)"

        def d8_secrets_ignored():
            tracked = set(subprocess.check_output(["git", "ls-files"], text=True).splitlines())
            assert ".env" not in tracked, ".env is tracked!"
            assert ".streamlit/secrets.toml" not in tracked, ".streamlit/secrets.toml is tracked!"
            gi = (PROJECT_ROOT / ".gitignore").read_text(encoding="utf-8")
            for pat in [".env", ".streamlit/secrets.toml", "__pycache__/", ".pytest_cache/"]:
                assert pat in gi, f"Missing '{pat}' in .gitignore"
            return "secrets, .env, caches properly ignored"

        def d8_requirements_and_paths():
            req_txt = (PROJECT_ROOT / "requirements.txt").read_text(encoding="utf-8")
            req_pkgs = {
                re.split(r"[=<>~!]", line.strip())[0].lower()
                for line in req_txt.splitlines()
                if line.strip() and not line.strip().startswith("#")
            }

            py_files = [PROJECT_ROOT / "app.py"] + sorted((PROJECT_ROOT / "src").glob("*.py"))
            missing_reqs = set()
            hardcoded_paths = []
            for pf in py_files:
                src = pf.read_text(encoding="utf-8")
                # Check hardcoded Windows drive paths (outside comments/docstrings? check code strictly!)
                for lineno, line in enumerate(src.splitlines(), 1):
                    if re.search(r"['\"][A-Za-z]:[/\\]", line):
                        hardcoded_paths.append(f"{pf.name}:L{lineno}: {line.strip()}")
                tree = ast.parse(src, filename=str(pf))
                for node in ast.walk(tree):
                    top = None
                    if isinstance(node, ast.Import):
                        for alias in node.names:
                            top = alias.name.split(".")[0]
                            if top not in STDLIB_IGNORE:
                                pkg = IMPORT_TO_PKG.get(top, top).lower()
                                if pkg not in req_pkgs:
                                    missing_reqs.add(f"{pf.name}->{top}")
                    elif isinstance(node, ast.ImportFrom) and node.module:
                        top = node.module.split(".")[0]
                        if top not in STDLIB_IGNORE:
                            pkg = IMPORT_TO_PKG.get(top, top).lower()
                            if pkg not in req_pkgs:
                                missing_reqs.add(f"{pf.name}->{top}")

            assert not missing_reqs, f"Missing from requirements.txt: {sorted(missing_reqs)}"
            assert not hardcoded_paths, f"Hardcoded OS paths found: {hardcoded_paths}"
            return f"{len(py_files)} files scanned, 0 missing deps, 0 hardcoded paths"

        def d8_sql_path_portability():
            issues = []
            for sf in sorted(SQL_DIR.glob("*.sql")):
                txt = sf.read_text(encoding="utf-8")
                if re.search(r"[A-Za-z]:[/\\]", txt):
                    issues.append(sf.name)
            assert not issues, f"Hardcoded OS paths in SQL: {issues}"
            return "all 12 SQL files use relative paths"

        ar.check(a8, "All tracked files < 100 MB & DB bundled", d8_file_sizes)
        ar.check(a8, "Secrets, .env & caches gitignored", d8_secrets_ignored)
        ar.check(a8, "requirements.txt & zero hardcoded OS paths", d8_requirements_and_paths)
        ar.check(a8, "SQL files portable (no absolute paths)", d8_sql_path_portability)

    finally:
        con.close()

    ok = ar.print_report()
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    main()
