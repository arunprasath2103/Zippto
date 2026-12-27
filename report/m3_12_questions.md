# Milestone 3 — The 12 Business Questions

All queries executed against `data/zippto_clean.duckdb` (with `v_unit_economics` and `v_store_night_spine` views) and `data/raw/orders.csv` (for raw-audit questions Q10 and Q11).

- **Night** = `00:00–03:59 IST` (`is_night = TRUE`); dark stores are closed `04:00–05:59 IST`.
- **Since launch** = `>= 2026-09-28 00:00 IST` (weeks 9–16, 56 exact days).
- **Primary CM formula** follows `cost_sheet.json` verbatim: `0.22 * (GMV - discount) + delivery_fee - rider_cost - packaging - allocated_night_store_cost`. Refund-adjusted sensitivity is reported alongside.
- **Refunds** are joined by base `order_id` onto their original delivered order.

## Summary Answer Table

| # | Question | Answer | SQL File |
| ---: | --- | --- | --- |
| Q1 | How many **delivered orders** are there after cleaning (all 16 weeks)? | **316,981** delivered orders | `sql/q01.sql` |
| Q2 | What is the **net GMV** (GMV minus refunds) by city since launch? Rank the cities. | 1. Bengaluru: ₹32,123,771.74; 2. Mumbai: ₹29,164,027.49; 3. Gurugram: ₹17,017,372.66; 4. Hyderabad: ₹16,815,852.52 | `sql/q02.sql` |
| Q3 | What **share of orders** since launch are night orders (%)? | **16.89%** (29,343 / 173,726) | `sql/q03.sql` |
| Q4 | What is the **average order value** (GMV) of night orders and of day orders since launch? | Night: **₹475.08**; Day: **₹575.30** | `sql/q04.sql` |
| Q5 | What is the **on-time %** (delivered within the promised minutes) for night and for day orders since launch? | Night: **80.31%**; Day: **66.58%** | `sql/q05.sql` |
| Q6 | What is the **contribution margin per order** for night and for day orders since launch (net revenue after discounts, minus rider cost, packaging and night store cost, including store-nights with no orders)? | Night: **₹-21.52** (after refund margin: ₹-24.36); Day: **₹97.17** (after refund margin: ₹94.88) | `sql/q06.sql` |
| Q7 | Which **city** has the most negative contribution margin per night order? | **Hyderabad** (**₹-52.14**/order; total ₹-263,896.17) | `sql/q07.sql` |
| Q8 | What is the **night repeat rate**: of customers with at least one night order since launch, what % placed 2 or more? | **85.72%** (7,687 / 8,968) | `sql/q08.sql` |
| Q9 | What is the **refund rate** (refunded GMV as % of GMV) for night and for day orders since launch? | Night: **2.72%**; Day: **1.81%** | `sql/q09.sql` |
| Q10 | How many **duplicate order rows** did you remove? | **3,702** duplicate `order_id` rows (1,133 exact raw + 2,569 cross-format/spelling) | `sql/q10.sql` |
| Q11 | How many **raw rows** have timestamps stamped in UTC? | **102,224** raw rows (30.04% of raw) | `sql/q11.sql` |
| Q12 | Experiment: how many **night orders per assigned user** did the free-delivery group and the control group place since launch, and what is the % lift? | free_delivery: **0.7467**, control: **0.6501** (**+14.85%** lift) | `sql/q12.sql` |

## Detailed Results & Queries

### Q1. How many **delivered orders** are there after cleaning (all 16 weeks)?

| delivered_orders_all_16_weeks |
| --- |
| 316981 |

```sql
-- Q1: How many delivered orders are there after cleaning (all 16 weeks)?
SELECT
    COUNT(*) AS delivered_orders_all_16_weeks
FROM orders_clean;
```

### Q2. What is the **net GMV** (GMV minus refunds) by city since launch? Rank the cities.

| city_rank | city | delivered_orders | gross_gmv_inr | refunded_gmv_inr | net_gmv_inr |
| --- | --- | --- | --- | --- | --- |
| 1 | Bengaluru | 58,749 | 32,768,928.70 | 645,156.96 | 32,123,771.74 |
| 2 | Mumbai | 53,326 | 29,750,190.00 | 586,162.51 | 29,164,027.49 |
| 3 | Gurugram | 31,009 | 17,351,666.92 | 334,294.26 | 17,017,372.66 |
| 4 | Hyderabad | 30,642 | 17,133,019.82 | 317,167.30 | 16,815,852.52 |

```sql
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
```

### Q3. What **share of orders** since launch are night orders (%)?

| night_orders | total_post_launch_orders | night_order_share_pct |
| --- | --- | --- |
| 29,343.00 | 173,726.00 | 16.89 |

```sql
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
```

### Q4. What is the **average order value** (GMV) of night orders and of day orders since launch?

| period | orders | total_gmv_inr | aov_gmv_inr |
| --- | --- | --- | --- |
| Night (00:00-04:00 IST) | 29,343 | 13,940,154.26 | 475.08 |
| Day (06:00-23:59 IST) | 144,383 | 83,063,651.18 | 575.30 |

```sql
-- Q4: What is the average order value (GMV) of night orders and of day orders since launch?
SELECT
    CASE WHEN is_night THEN 'Night (00:00-04:00 IST)' ELSE 'Day (06:00-23:59 IST)' END AS period,
    COUNT(*) AS orders,
    ROUND(SUM(gmv), 2) AS total_gmv_inr,
    ROUND(AVG(gmv), 2) AS aov_gmv_inr
FROM orders_clean
WHERE is_post_launch = TRUE
GROUP BY is_night
ORDER BY is_night DESC;
```

### Q5. What is the **on-time %** (delivered within the promised minutes) for night and for day orders since launch?

| period | orders | on_time_orders | on_time_pct |
| --- | --- | --- | --- |
| Night (00:00-04:00 IST) | 29,343 | 23,566.00 | 80.31 |
| Day (06:00-23:59 IST) | 144,383 | 96,136.00 | 66.58 |

```sql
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
```

### Q6. What is the **contribution margin per order** for night and for day orders since launch (net revenue after discounts, minus rider cost, packaging and night store cost, including store-nights with no orders)?

| period | orders | avg_net_revenue_inr | avg_rider_cost_inr | avg_packaging_cost_inr | avg_night_store_cost_inr | contribution_margin_per_order_inr | cm_per_order_after_refund_margin_inr | total_contribution_margin_inr |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Night (00:00-04:00 IST) | 29,343 | 113.71 | 58.00 | 7 | 70.23 | -21.52 | -24.36 | -631,513.43 |
| Day (06:00-23:59 IST) | 144,383 | 138.99 | 34.81 | 7 | 0 | 97.17 | 94.88 | 14,030,313.76 |

```sql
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
```

### Q7. Which **city** has the most negative contribution margin per night order?

| city | night_orders | total_night_store_cost_inr | avg_night_store_cost_per_order_inr | contribution_margin_per_night_order_inr | total_night_contribution_margin_inr |
| --- | --- | --- | --- | --- | --- |
| Hyderabad | 5,061 | 515,200.00 | 101.80 | -52.14 | -263,896.17 |
| Gurugram | 5,239 | 515,200.00 | 98.34 | -50.65 | -265,379.95 |
| Mumbai | 8,973 | 515,200.00 | 57.42 | -9.41 | -84,421.58 |
| Bengaluru | 10,070 | 515,200.00 | 51.16 | -1.77 | -17,815.72 |

```sql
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
```

### Q8. What is the **night repeat rate**: of customers with at least one night order since launch, what % placed 2 or more?

| night_customers | repeat_night_customers | night_repeat_rate_pct |
| --- | --- | --- |
| 8,968.00 | 7,687.00 | 85.72 |

```sql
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
```

### Q9. What is the **refund rate** (refunded GMV as % of GMV) for night and for day orders since launch?

| period | orders | gross_gmv_inr | refunded_gmv_inr | refund_rate_pct |
| --- | --- | --- | --- | --- |
| Night (00:00-04:00 IST) | 29,343 | 13,940,154.26 | 378,998.28 | 2.72 |
| Day (06:00-23:59 IST) | 144,383 | 83,063,651.18 | 1,503,782.75 | 1.81 |

```sql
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
```

### Q10. How many **duplicate order rows** did you remove?

| raw_rows | unique_order_ids | duplicate_order_rows_removed | raw_test_rows_note |
| --- | --- | --- | --- |
| 340,249.00 | 336,547.00 | 3,702.00 | 917.00 |

```sql
-- Q10: How many duplicate order rows did you remove?
-- Counts duplicate order_id rows directly from raw orders.csv.
-- (1,133 exact raw duplicates + 2,569 cross-system/city-spelling duplicates = 3,702 total)
SELECT
    COUNT(*) AS raw_rows,
    COUNT(DISTINCT order_id) AS unique_order_ids,
    COUNT(*) - COUNT(DISTINCT order_id) AS duplicate_order_rows_removed,
    SUM(CASE WHEN is_test THEN 1 ELSE 0 END) AS raw_test_rows_note
FROM read_csv_auto('data/raw/orders.csv', types={'created_at': 'VARCHAR'});
```

### Q11. How many **raw rows** have timestamps stamped in UTC?

| raw_rows | utc_rows_by_source | utc_rows_by_z_suffix | utc_share_pct |
| --- | --- | --- | --- |
| 340,249.00 | 102,224.00 | 102,224.00 | 30.04 |

```sql
-- Q11: How many raw rows have timestamps stamped in UTC?
-- Verifies both source_system = 'legacy_pos' and trailing 'Z' directly on raw orders.csv.
SELECT
    COUNT(*) AS raw_rows,
    SUM(CASE WHEN source_system = 'legacy_pos' THEN 1 ELSE 0 END) AS utc_rows_by_source,
    SUM(CASE WHEN created_at LIKE '%Z' THEN 1 ELSE 0 END) AS utc_rows_by_z_suffix,
    ROUND(
        100.0 * SUM(CASE WHEN created_at LIKE '%Z' THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0),
        2
    ) AS utc_share_pct
FROM read_csv_auto('data/raw/orders.csv', types={'created_at': 'VARCHAR'});
```

### Q12. Experiment: how many **night orders per assigned user** did the free-delivery group and the control group place since launch, and what is the % lift?

| experiment_group | assigned_users | total_night_orders | night_orders_per_assigned_user | pct_lift_vs_control |
| --- | --- | --- | --- | --- |
| free_delivery | 21,098 | 15,754.00 | 0.7467 | 14.85 |
| control | 20,902 | 13,589.00 | 0.6501 | 0 |

```sql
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
```
