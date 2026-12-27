"""Validation tests for the cleaned Zippto DuckDB database."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "data" / "zippto_clean.duckdb"
AUDIT_PATH = PROJECT_ROOT / "report" / "m1_data_quality_audit.md"

VALID_CITIES = {"Bengaluru", "Mumbai", "Gurugram", "Hyderabad"}
REQUIRED_TABLES = {
    "orders_clean",
    "refunds",
    "customers",
    "stores",
    "riders",
    "experiment_assignment",
    "cost_sheet",
}


@pytest.fixture(scope="module")
def con():
    assert DB_PATH.exists(), f"Missing cleaned database: {DB_PATH}"
    conn = duckdb.connect(str(DB_PATH), read_only=True)
    yield conn
    conn.close()


def test_required_tables_exist(con):
    tables = {row[0] for row in con.execute("SHOW TABLES").fetchall()}
    missing = REQUIRED_TABLES - tables
    assert not missing, f"Missing required tables: {missing}"


def test_audit_report_exists():
    assert AUDIT_PATH.exists(), f"Missing audit report: {AUDIT_PATH}"
    text = AUDIT_PATH.read_text(encoding="utf-8")
    assert "Row Count Before" in text
    assert "Row Count After" in text


def test_zero_duplicate_order_ids(con):
    dup_orders = con.execute(
        "SELECT COUNT(*) - COUNT(DISTINCT order_id) FROM orders_clean"
    ).fetchone()[0]
    assert dup_orders == 0, f"Found {dup_orders} duplicate order_ids in orders_clean"

    dup_refunds = con.execute(
        "SELECT COUNT(*) - COUNT(DISTINCT refund_id) FROM refunds"
    ).fetchone()[0]
    assert dup_refunds == 0, f"Found {dup_refunds} duplicate refund_ids in refunds"


def test_zero_test_orders(con):
    test_orders = con.execute(
        """
        SELECT COUNT(*) FROM orders_clean
        WHERE customer_id = 'C_TEST_QA' OR order_id LIKE 'T%'
        """
    ).fetchone()[0]
    assert test_orders == 0, f"Found {test_orders} test orders in orders_clean"

    orphan_customers = con.execute(
        """
        SELECT COUNT(*) FROM orders_clean o
        LEFT JOIN customers c ON o.customer_id = c.customer_id
        WHERE c.customer_id IS NULL
        """
    ).fetchone()[0]
    assert orphan_customers == 0, f"Found {orphan_customers} orphan customer_ids"


def test_standardized_city_names(con):
    for table in ("orders_clean", "refunds", "customers", "stores", "riders"):
        cities = {
            row[0]
            for row in con.execute(f"SELECT DISTINCT city FROM {table}").fetchall()
        }
        assert cities == VALID_CITIES, f"Invalid cities in {table}: {cities}"

    store_mismatch = con.execute(
        """
        SELECT COUNT(*) FROM orders_clean o
        JOIN stores s ON o.store_id = s.store_id
        WHERE o.city <> s.city
        """
    ).fetchone()[0]
    assert store_mismatch == 0, f"Found {store_mismatch} order/store city mismatches"


def test_valid_ist_timestamps_and_flags(con):
    null_ts = con.execute(
        "SELECT COUNT(*) FROM orders_clean WHERE created_at_ist IS NULL"
    ).fetchone()[0]
    assert null_ts == 0

    bad_hours = con.execute(
        "SELECT COUNT(*) FROM orders_clean WHERE order_hour_ist < 0 OR order_hour_ist > 23"
    ).fetchone()[0]
    assert bad_hours == 0

    # No delivered orders should appear in closed window (04:00-05:59 IST),
    # including rows originally stamped in UTC (legacy_pos)
    closed_window = con.execute(
        "SELECT COUNT(*) FROM orders_clean WHERE order_hour_ist IN (4, 5)"
    ).fetchone()[0]
    assert closed_window == 0, f"Found {closed_window} orders in 04:00-05:59 IST closed window"

    # Spot-check legacy_pos UTC->IST conversion produced zero closed-window orders
    legacy_closed = con.execute(
        """
        SELECT COUNT(*) FROM orders_clean
        WHERE was_utc = TRUE AND order_hour_ist IN (4, 5)
        """
    ).fetchone()[0]
    assert legacy_closed == 0

    # Verify derived is_night matches 00:00-04:00 IST
    night_mismatch = con.execute(
        """
        SELECT COUNT(*) FROM orders_clean
        WHERE is_night <> (EXTRACT(hour FROM created_at_ist) BETWEEN 0 AND 3)
        """
    ).fetchone()[0]
    assert night_mismatch == 0

    # Verify derived is_post_launch matches >= 2026-09-28 00:00:00 IST
    launch_mismatch = con.execute(
        """
        SELECT COUNT(*) FROM orders_clean
        WHERE is_post_launch <> (created_at_ist >= TIMESTAMP '2026-09-28 00:00:00')
        """
    ).fetchone()[0]
    assert launch_mismatch == 0

    # Verify exact 16-week IST range (2026-08-03 06:00 through 2026-11-22 23:59)
    min_ts, max_ts = con.execute(
        "SELECT MIN(created_at_ist), MAX(created_at_ist) FROM orders_clean"
    ).fetchone()
    assert str(min_ts).startswith("2026-08-03 06:")
    assert str(max_ts).startswith("2026-11-22 23:")
    assert con.execute("SELECT MIN(week_num), MAX(week_num) FROM orders_clean").fetchone() == (1, 16)


def test_refund_separation_and_linkage(con):
    neg_orders = con.execute(
        "SELECT COUNT(*) FROM orders_clean WHERE gmv <= 0 OR status <> 'DELIVERED'"
    ).fetchone()[0]
    assert neg_orders == 0

    null_delivered_min = con.execute(
        "SELECT COUNT(*) FROM orders_clean WHERE delivered_minutes IS NULL"
    ).fetchone()[0]
    assert null_delivered_min == 0

    pos_refunds = con.execute(
        "SELECT COUNT(*) FROM refunds WHERE gmv >= 0 OR refund_amount <= 0"
    ).fetchone()[0]
    assert pos_refunds == 0

    unmatched_refunds = con.execute(
        """
        SELECT COUNT(*) FROM refunds r
        LEFT JOIN orders_clean o ON r.order_id = o.order_id
        WHERE o.order_id IS NULL
        """
    ).fetchone()[0]
    assert unmatched_refunds == 0
