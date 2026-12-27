-- Q8: What is the night repeat rate: of customers with at least one night order
-- since launch, what % placed 2 or more?
WITH customer_night_orders AS (
    SELECT
        customer_id,
        COUNT(*) AS night_order_count
    FROM orders_clean
    WHERE is_post_launch = TRUE
      AND is_night = TRUE
    GROUP BY customer_id
)
SELECT
    COUNT(*) AS night_customers,
    SUM(CASE WHEN night_order_count >= 2 THEN 1 ELSE 0 END) AS repeat_night_customers,
    ROUND(
        100.0 * SUM(CASE WHEN night_order_count >= 2 THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0),
        2
    ) AS night_repeat_rate_pct
FROM customer_night_orders;
