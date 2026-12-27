-- Q5: What is the on-time % (delivered within the promised minutes) for night and for day orders since launch?
SELECT
    CASE WHEN is_night THEN 'Night (00:00-04:00 IST)' ELSE 'Day (06:00-23:59 IST)' END AS period,
    COUNT(*) AS orders,
    SUM(CASE WHEN is_on_time THEN 1 ELSE 0 END) AS on_time_orders,
    ROUND(
        100.0 * SUM(CASE WHEN is_on_time THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0),
        2
    ) AS on_time_pct
FROM orders_clean
WHERE is_post_launch = TRUE
GROUP BY is_night
ORDER BY is_night DESC;
