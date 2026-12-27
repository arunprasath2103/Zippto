-- Q3: What share of orders since launch are night orders (%)?
SELECT
    SUM(CASE WHEN is_night THEN 1 ELSE 0 END) AS night_orders,
    COUNT(*) AS total_post_launch_orders,
    ROUND(
        100.0 * SUM(CASE WHEN is_night THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0),
        2
    ) AS night_order_share_pct
FROM orders_clean
WHERE is_post_launch = TRUE;
