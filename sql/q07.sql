-- Q7: Which city has the most negative contribution margin per night order?
SELECT
    city,
    COUNT(*) AS night_orders,
    ROUND(SUM(allocated_night_store_cost), 2) AS total_night_store_cost_inr,
    ROUND(AVG(allocated_night_store_cost), 2) AS avg_night_store_cost_per_order_inr,
    ROUND(AVG(contribution_margin), 2) AS contribution_margin_per_night_order_inr,
    ROUND(SUM(contribution_margin), 2) AS total_night_contribution_margin_inr
FROM v_unit_economics
WHERE is_post_launch = TRUE
  AND is_night = TRUE
GROUP BY city
ORDER BY contribution_margin_per_night_order_inr ASC;
