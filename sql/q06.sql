-- Q6: What is the contribution margin per order for night and for day orders since launch
-- (net revenue after discounts, minus rider cost, packaging and night store cost,
-- including store-nights with no orders)?
SELECT
    CASE WHEN is_night THEN 'Night (00:00-04:00 IST)' ELSE 'Day (06:00-23:59 IST)' END AS period,
    COUNT(*) AS orders,
    ROUND(AVG(net_revenue), 2) AS avg_net_revenue_inr,
    ROUND(AVG(rider_cost_per_order), 2) AS avg_rider_cost_inr,
    ROUND(AVG(packaging_cost_per_order), 2) AS avg_packaging_cost_inr,
    ROUND(AVG(allocated_night_store_cost), 2) AS avg_night_store_cost_inr,
    ROUND(AVG(contribution_margin), 2) AS contribution_margin_per_order_inr,
    ROUND(AVG(contribution_margin_after_refund_margin), 2) AS cm_per_order_after_refund_margin_inr,
    ROUND(SUM(contribution_margin), 2) AS total_contribution_margin_inr
FROM v_unit_economics
WHERE is_post_launch = TRUE
GROUP BY is_night
ORDER BY is_night DESC;
