-- Q9: What is the refund rate (refunded GMV as % of GMV) for night and for day orders since launch?
-- Refunds are linked to their original delivered order via order_id.
SELECT
    CASE WHEN o.is_night THEN 'Night (00:00-04:00 IST)' ELSE 'Day (06:00-23:59 IST)' END AS period,
    COUNT(*) AS orders,
    ROUND(SUM(o.gmv), 2) AS gross_gmv_inr,
    ROUND(SUM(COALESCE(r.refund_amount, 0.0)), 2) AS refunded_gmv_inr,
    ROUND(
        100.0 * SUM(COALESCE(r.refund_amount, 0.0)) / NULLIF(SUM(o.gmv), 0),
        2
    ) AS refund_rate_pct
FROM orders_clean o
LEFT JOIN refunds r
    ON o.order_id = r.order_id
WHERE o.is_post_launch = TRUE
GROUP BY o.is_night
ORDER BY o.is_night DESC;
