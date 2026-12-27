"""Unit economics SQL views for Zippto Night Owl inside DuckDB.

Creates:
- v_store_night_spine: full CROSS JOIN spine of night_enabled stores x post-launch dates
  (guarantees store-nights with zero orders are included in total night store cost)
- v_unit_economics: order-level unit economics view covering GMV, refunds, discounts,
  delivery fee, net revenue, rider cost, packaging cost, allocated night store cost,
  and contribution margin (both exact cost_sheet.json definition and refund-adjusted).
"""

from __future__ import annotations

from pathlib import Path

import duckdb

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "data" / "zippto_clean.duckdb"

STORE_NIGHT_SPINE_SQL = """
CREATE OR REPLACE VIEW v_store_night_spine AS
WITH bounds AS (
    SELECT
        CAST(MIN(order_date_ist) AS DATE) AS start_date,
        CAST(MAX(order_date_ist) AS DATE) AS end_date
    FROM orders_clean
    WHERE is_post_launch = TRUE
),
post_launch_dates AS (
    SELECT CAST(d AS DATE) AS night_date
    FROM bounds,
         generate_series(bounds.start_date, bounds.end_date, INTERVAL 1 DAY) AS t(d)
),
spine AS (
    SELECT
        s.store_id,
        s.city,
        d.night_date,
        p.night_store_cost_per_store_per_night_inr AS night_store_cost_inr
    FROM stores s
    CROSS JOIN post_launch_dates d
    CROSS JOIN cost_sheet_params p
    WHERE s.night_enabled = TRUE
),
store_night_orders AS (
    SELECT
        store_id,
        CAST(order_date_ist AS DATE) AS night_date,
        COUNT(*) AS delivered_night_orders
    FROM orders_clean
    WHERE is_post_launch = TRUE
      AND is_night = TRUE
    GROUP BY store_id, CAST(order_date_ist AS DATE)
)
SELECT
    sp.store_id,
    sp.city,
    sp.night_date,
    sp.night_store_cost_inr,
    COALESCE(sno.delivered_night_orders, 0) AS delivered_night_orders,
    COALESCE(sno.delivered_night_orders, 0) = 0 AS is_zero_order_store_night
FROM spine sp
LEFT JOIN store_night_orders sno
    ON sp.store_id = sno.store_id
   AND sp.night_date = sno.night_date;
"""

UNIT_ECONOMICS_VIEW_SQL = """
CREATE OR REPLACE VIEW v_unit_economics AS
WITH night_pool AS (
    SELECT
        SUM(night_store_cost_inr) AS total_night_store_cost_inr,
        SUM(CASE WHEN is_zero_order_store_night THEN night_store_cost_inr ELSE 0.0 END)
            AS zero_order_night_store_cost_inr,
        SUM(delivered_night_orders) AS total_post_launch_night_orders
    FROM v_store_night_spine
),
order_base AS (
    SELECT
        o.order_id,
        o.customer_id,
        o.store_id,
        o.rider_id,
        o.city,
        o.created_at_ist,
        CAST(o.order_date_ist AS DATE) AS order_date_ist,
        o.order_hour_ist,
        o.week_num,
        o.is_night,
        o.is_post_launch,
        CASE
            WHEN o.order_hour_ist BETWEEN 0 AND 3 THEN '00:00-03:59 Night'
            WHEN o.order_hour_ist BETWEEN 6 AND 21 THEN '06:00-21:59 Day'
            ELSE '22:00-23:59 Late Evening'
        END AS hour_band,
        o.promo_code,
        o.is_on_time,
        o.gmv,
        o.discount,
        o.delivery_fee,
        COALESCE(r.refund_amount, 0.0) AS refund_amount,
        o.gmv - COALESCE(r.refund_amount, 0.0) AS net_gmv,
        c.gross_margin_on_goods,
        c.rider_cost_per_order,
        c.packaging_cost_per_order,
        -- Exact cost_sheet.json definition: 22% of (GMV - discount) + delivery fee
        c.gross_margin_on_goods * (o.gmv - o.discount) + o.delivery_fee AS net_revenue,
        -- Refund-adjusted net revenue (margin lost on refunded GMV)
        c.gross_margin_on_goods * (o.gmv - COALESCE(r.refund_amount, 0.0) - o.discount)
            + o.delivery_fee AS net_revenue_after_refunds,
        -- Store-night allocation including any zero-order store-nights redistributed across night orders
        CASE
            WHEN o.is_post_launch AND o.is_night THEN
                (sp.night_store_cost_inr / NULLIF(sp.delivered_night_orders, 0))
                + (np.zero_order_night_store_cost_inr / NULLIF(np.total_post_launch_night_orders, 0))
            ELSE 0.0
        END AS allocated_night_store_cost
    FROM orders_clean o
    LEFT JOIN refunds r
        ON o.order_id = r.order_id
    JOIN cost_sheet c
        ON o.order_hour_ist = c.hour
    LEFT JOIN v_store_night_spine sp
        ON o.is_post_launch = TRUE
       AND o.is_night = TRUE
       AND o.store_id = sp.store_id
       AND CAST(o.order_date_ist AS DATE) = sp.night_date
    CROSS JOIN night_pool np
)
SELECT
    *,
    net_revenue
        - rider_cost_per_order
        - packaging_cost_per_order
        - allocated_night_store_cost AS contribution_margin,
    net_revenue_after_refunds
        - rider_cost_per_order
        - packaging_cost_per_order
        - allocated_night_store_cost AS contribution_margin_after_refund_margin,
    net_revenue
        - refund_amount
        - rider_cost_per_order
        - packaging_cost_per_order
        - allocated_night_store_cost AS contribution_margin_after_full_refund
FROM order_base;
"""


def build_unit_economics_views(db_path: Path = DB_PATH) -> None:
    """Create v_store_night_spine and v_unit_economics in DuckDB."""
    con = duckdb.connect(str(db_path))
    try:
        con.execute(STORE_NIGHT_SPINE_SQL)
        con.execute(UNIT_ECONOMICS_VIEW_SQL)
    finally:
        con.close()


if __name__ == "__main__":
    build_unit_economics_views()
    print(f"Created v_store_night_spine and v_unit_economics in {DB_PATH}")
