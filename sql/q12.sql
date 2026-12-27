-- Q12: Experiment: how many night orders per assigned user did the free-delivery group
-- and the control group place since launch, and what is the % lift?
WITH user_night_orders AS (
    SELECT
        ea.customer_id,
        ea.experiment_group,
        COALESCE(COUNT(o.order_id), 0) AS night_orders
    FROM experiment_assignment ea
    LEFT JOIN orders_clean o
        ON ea.customer_id = o.customer_id
       AND o.is_post_launch = TRUE
       AND o.is_night = TRUE
    GROUP BY ea.customer_id, ea.experiment_group
),
group_stats AS (
    SELECT
        experiment_group,
        COUNT(*) AS assigned_users,
        SUM(night_orders) AS total_night_orders,
        AVG(CAST(night_orders AS DOUBLE)) AS night_orders_per_user
    FROM user_night_orders
    GROUP BY experiment_group
)
SELECT
    experiment_group,
    assigned_users,
    total_night_orders,
    ROUND(night_orders_per_user, 4) AS night_orders_per_assigned_user,
    ROUND(
        100.0 * (
            night_orders_per_user
            - MAX(CASE WHEN experiment_group = 'control' THEN night_orders_per_user END) OVER ()
        ) / NULLIF(
            MAX(CASE WHEN experiment_group = 'control' THEN night_orders_per_user END) OVER (),
            0
        ),
        2
    ) AS pct_lift_vs_control
FROM group_stats
ORDER BY experiment_group DESC;
