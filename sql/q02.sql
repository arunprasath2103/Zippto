-- Q2: What is the net GMV (GMV minus refunds) by city since launch? Rank the cities.
WITH order_refunds AS (
    SELECT
        o.order_id,
        o.city,
        o.gmv,
        COALESCE(r.refund_amount, 0.0) AS refund_amount
    FROM orders_clean o
    LEFT JOIN refunds r
        ON o.order_id = r.order_id
    WHERE o.is_post_launch = TRUE
)
SELECT
    RANK() OVER (ORDER BY SUM(gmv - refund_amount) DESC) AS city_rank,
    city,
    COUNT(*) AS delivered_orders,
    ROUND(SUM(gmv), 2) AS gross_gmv_inr,
    ROUND(SUM(refund_amount), 2) AS refunded_gmv_inr,
    ROUND(SUM(gmv - refund_amount), 2) AS net_gmv_inr
FROM order_refunds
GROUP BY city
ORDER BY city_rank;
