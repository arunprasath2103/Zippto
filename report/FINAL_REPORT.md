# Zippto Night Owl — Final Decision Report

**Prepared for:** Chief Financial Officer & Leadership Team  
**Analysis Window:** 16 weeks (`2026-08-03` to `2026-11-22` IST) · Post-Launch Night Owl: Weeks 9–16 (`2026-09-28` to `2026-11-22`, 56 exact nights)  
**Source of Truth:** `data/zippto_clean.duckdb` (`orders_clean`, `refunds`, `v_store_night_spine`, `v_unit_economics`, `sql/q01.sql`–`sql/q12.sql`)

---

## Page 1 — CFO Memo (M6)

**TO:** Chief Financial Officer, Zippto  
**FROM:** Data Analytics — Night Owl Launch Review  
**DATE:** November 23, 2026  
**SUBJECT:** Keep Night Owl in Bengaluru & Mumbai, Consolidate Hyderabad & Gurugram (4 → 2 Stores Each), and Do Not Roll Out Blanket Free Delivery

### Recommendation

**Do not shut down Night Owl, and do not roll out blanket free night delivery.** Night delivery shows strong customer demand (`85.72%` repeat rate; `80.31%` on-time %) and is **variable-margin positive (`+₹48.71`/order)**, but loses money because fixed dark-store cost (`₹2,300`/store/night) is spread too thinly in lower-density cities. Execute a **3-part restructuring** effective next cycle:

1. **Keep all 4 night-enabled stores** in **Bengaluru** (`45.0` orders/store-night, `−₹1.77` CM/order) and **Mumbai** (`40.1` orders/store-night, `−₹9.41` CM/order) — both sit within ~7 orders/store-night of breakeven (`47.2` orders/store-night).
2. **Consolidate night operations from 4 → 2 dark stores** in **Hyderabad** (`22.6` orders/store-night, `−₹52.14` CM/order) and **Gurugram** (`23.4` orders/store-night, `−₹50.65` CM/order), cutting **`₹515,200`** per 8 weeks in fixed store cost (~`₹3.35M` annualized) while serving demand from higher-utilization hubs. Pair with testing a `03:00` cutoff (sheds only `10.1%` of night orders — `2,963` of `29,343` — if store/shift costs scale with hours).
3. **Terminate blanket free night delivery (`₹0` fee).** Test targeted **MOV-gated waivers** (e.g., free delivery ≥ `₹650–₹700`) or first-order-only night acquisition vouchers to lift AOV (`₹475.08` night vs. `₹575.30` day) instead of subsidizing repeat orders.

### 3 Pieces of Hard Quantitative Evidence

1. **Fixed-cost dilution, not variable economics, drives the night loss:** Post-launch night orders earn **`−₹21.52` CM/order** (`−₹631,513.43` total; `−₹24.36`/order after lost margin on refunds) vs. **`+₹97.17` CM/order** daytime — yet night orders generate **`+₹48.71`/order** *before* the **`₹2,060,800.00`** fixed night-store pool (`896` store-nights × `₹2,300`). Hyderabad (`−₹52.14`/order) and Gurugram (`−₹50.65`/order) account for **`83.8%`** of total night losses (`−₹529,276.12` of `−₹631,513.43`).
2. **Blanket free delivery destroys margin and fades to zero lift:** Although the 8-week pooled A/B readout shows **`+14.85%`** night orders/assigned user (`0.7467` vs. `0.6501`, Welch `p = 1.66e-10`), weekly lift **collapses from `+36.57%` in Week 1 to `−0.03%` in Week 8** (`−4.26 pp/week`, `p = 0.0022`). Even including the Week 1–2 novelty spike, waiving the `₹25` delivery fee cost **`₹393,850.00`** in subsidies and reduced variable CM by **`−₹24.73`/order** (`−₹12.48`/assigned user, `p = 5.50e-48`).
3. **Organic demand will not grow into breakeven on its own:** Holt-Winters 4-week forecasting (`seasonal_periods=7`, 14-day holdout MAPE = **`3.12%`**) projects **`14,157` night orders** over `2026-11-23` to `2026-12-20` (**`505.6`/day**, or **`31.6` orders/store-night** across 16 stores) — still **`15.6` orders/store-night below the `47.2` breakeven threshold**.

### Top 3 Operational & Financial Risks and Mitigations

| Risk | Impact | Concrete Mitigation |
| --- | --- | --- |
| **1. SLA & demand loss from store consolidation** (Hyderabad/Gurugram 4 → 2) | Wider delivery radii could push night on-time % below current `80.31%`, eroding the `85.72%` repeat base. | Consolidate to the **2 highest-density stores** per city first; run a 4-week pilot monitoring on-time % (guardrail ≥ `75%`) and refund rate (guardrail ≤ `3.0%`). |
| **2. Higher night refund rate** (`2.72%` night vs. `1.81%` day GMV) | Costs `₹378,998.28` post-launch; shrinks effective night margin by `₹2.84`/order (at 22% goods margin). | Audit top refunded SKUs and pack-accuracy issues on `00:00–03:59` shifts; enforce pick-scan verification for night dark stores. |
| **3. Promo stacking & A/B novelty bias** (`NIGHT15` used on ~18% of orders + `free_delivery`) | Double-subsidizing repeat users masks true steady-state ROI and compresses margin below `₹40` variable CM. | Require **long-horizon holdouts** (≥ 8 weeks, read steady-state Weeks 7–8) and cap overlapping discounts + delivery waivers via minimum-basket rules. |

<div style="page-break-after: always;"></div>

---

## M1 — Data Quality Audit

All raw files live in `data/raw/` (`zippto_night_owl_v1.1.zip`). Deterministic cleaning pipeline: `src/clean.py` → `data/zippto_clean.duckdb` (validated by `pytest tests/test_clean.py`: **7/7 passed**).

| Issue | Rows Affected | Fix Applied | Row Count Before | Row Count After |
| --- | ---: | --- | ---: | ---: |
| Mixed UTC and IST timestamps (`legacy_pos` UTC vs `app` IST) | 102,224 | Converted UTC rows (`source_system='legacy_pos'`, trailing `Z`) to naive `Asia/Kolkata` (`created_at_ist`); derived `is_night` (00:00–04:00 IST) and `is_post_launch` (>= 2026-09-28 00:00 IST) | 340,249 | 340,249 |
| City spelling, casing & trailing-whitespace variants (13 → 4 cities) | 102,359 | Trimmed, lowercased, and mapped via explicit `CITY_MAP` to `Bengaluru`, `Mumbai`, `Gurugram`, `Hyderabad`; verified 100% match with `stores.city` | 340,249 | 340,249 |
| Duplicate `order_id` rows (1,133 exact raw + 2,569 cross-system/spelling) | 3,702 | Verified zero conflicting business values after normalization; deterministically kept `app` over `legacy_pos` and dropped duplicate `order_id` rows | 340,249 | 336,547 |
| Internal / QA test orders (`is_test=True`, `C_TEST_QA`; 917 in raw, 17 already dropped as duplicates) | 900 | Filtered out all rows flagged `is_test=True` / `C_TEST_QA` / `T*` prefix | 336,547 | 335,647 |
| Cancelled orders (`status='CANCELLED'`, null `delivered_minutes`) | 8,661 | Separated into `orders_cancelled` so `orders_clean` holds delivered orders only | 335,647 | 326,986 |
| Negative refund rows (`status='REFUNDED'`, `order_id` suffix `-R`, negative `gmv`) | 10,005 | Separated into `refunds` table linked by base `order_id` (100% matched to `orders_clean`); preserved signed `gmv` and `refund_amount` | 326,986 | 316,981 |

**Additional Audit Highlights:**
- **Zero conflicting duplicate values:** After normalizing city spellings and converting UTC → IST, **0** of the 3,702 duplicate `order_id` pairs differed on any business column (`3,477` `DELIVERED`, `123` `REFUNDED`, `102` `CANCELLED`; `3,685` non-test, `17` test).
- **100% refund linkage:** All `10,005 / 10,005` deduplicated refund rows matched a delivered order after stripping the `-R` suffix (total 16-week refunded GMV: **`₹-3,374,553.45`**; `66` full, `9,939` partial). Note that **`4,303`** refunds carried event timestamps in a different night/day window than their original delivered order; both timestamps are preserved in `refunds`.
- **Exact 16-week IST span:** Delivered orders span `2026-08-03 06:00` through `2026-11-22 23:59:33` IST with **0** orders in the closed `04:00–05:59` IST window (confirming accurate UTC → IST conversion for `legacy_pos`).

---

## M2 — Unit Economics Model

Database views: `v_store_night_spine` (`stores × post_launch_dates` `CROSS JOIN`: **896 store-nights**, **0** zero-order store-nights, **`₹2,060,800.00`** total fixed cost) and `v_unit_economics` (reconciled exactly: Δ = `₹0.00`).

**Verdict:** Night orders are **variable-margin positive (`+₹48.71`/order)** but **contribution-margin negative (`−₹21.52`/order)** post-launch. Breakeven volume at current economics is **`47.2` orders/store-night** vs. **`32.7`** actual across 16 night-enabled stores.

### Margin Build-Up by Period (Post-Launch, Weeks 9–16)

| Period | Orders | AOV (GMV) | Avg Discount | Avg Deliv Fee | Avg Refund | Avg Net Rev | Avg Rider Cost | Avg Pkg Cost | Avg Night Store Cost | CM / Order | CM (After Ref Margin) | Total CM (INR) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| Night (00:00–03:59) | 29,343 | ₹475.08 | ₹10.84 | ₹11.58 | ₹12.92 | ₹113.71 | ₹58.00 | ₹7.00 | ₹70.23 | **₹-21.52** | ₹-24.36 | ₹-631,513.43 |
| Day (06:00–23:59) | 144,383 | ₹575.30 | ₹11.73 | ₹15.00 | ₹10.42 | ₹138.99 | ₹34.81 | ₹7.00 | ₹0.00 | **₹97.17** | ₹94.88 | ₹14,030,313.76 |

### Margin Build-Up by Hour Band (Post-Launch)

| Hour Band | Orders | AOV (GMV) | Avg Net Rev | Avg Rider Cost | Avg Pkg Cost | Avg Night Store Cost | CM / Order | CM (After Ref Margin) | Total CM (INR) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 00:00–03:59 Night | 29,343 | ₹475.08 | ₹113.71 | ₹58.00 | ₹7.00 | ₹70.23 | **₹-21.52** | ₹-24.36 | ₹-631,513.43 |
| 06:00–21:59 Day | 129,727 | ₹575.28 | ₹138.98 | ₹34.00 | ₹7.00 | ₹0.00 | **₹97.98** | ₹95.70 | ₹12,710,941.25 |
| 22:00–23:59 Late Evening | 14,656 | ₹575.48 | ₹139.02 | ₹42.00 | ₹7.00 | ₹0.00 | **₹90.02** | ₹87.68 | ₹1,319,372.51 |

### Night Margin Build-Up by City (Post-Launch)

| City | Night Orders | Orders / Store-Night | AOV (GMV) | Avg Net Rev | Avg Rider Cost | Avg Pkg Cost | Total Night Store Cost | Avg Night Store Cost | CM / Order | CM (After Ref Margin) | Total Night CM (INR) |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Hyderabad** | 5,061 | 22.6 | ₹478.21 | ₹114.65 | ₹58.00 | ₹7.00 | ₹515,200.00 | ₹101.80 | **₹-52.14** | ₹-54.67 | ₹-263,896.17 |
| **Gurugram** | 5,239 | 23.4 | ₹471.39 | ₹112.68 | ₹58.00 | ₹7.00 | ₹515,200.00 | ₹98.34 | **₹-50.65** | ₹-53.49 | ₹-265,379.95 |
| **Mumbai** | 8,973 | 40.1 | ₹472.94 | ₹113.01 | ₹58.00 | ₹7.00 | ₹515,200.00 | ₹57.42 | **₹-9.41** | ₹-12.34 | ₹-84,421.58 |
| **Bengaluru** | 10,070 | 45.0 | ₹477.32 | ₹114.39 | ₹58.00 | ₹7.00 | ₹515,200.00 | ₹51.16 | **₹-1.77** | ₹-4.69 | ₹-17,815.72 |

---

## M3 — The 12 Business Questions

All answers generated by `python src/run_queries.py` from standalone SQL files (`sql/q01.sql`–`sql/q12.sql`) with zero NULLs and zero division-by-zero errors.

| # | Question | Verified Answer | SQL File |
| ---: | --- | --- | --- |
| Q1 | How many **delivered orders** are there after cleaning (all 16 weeks)? | **316,981** delivered orders | `sql/q01.sql` |
| Q2 | What is the **net GMV** (GMV minus refunds) by city since launch? Rank the cities. | 1. Bengaluru: **₹32,123,771.74**; 2. Mumbai: **₹29,164,027.49**; 3. Gurugram: **₹17,017,372.66**; 4. Hyderabad: **₹16,815,852.52** | `sql/q02.sql` |
| Q3 | What **share of orders** since launch are night orders (%)? | **16.89%** (29,343 / 173,726) | `sql/q03.sql` |
| Q4 | What is the **average order value** (GMV) of night orders and of day orders since launch? | Night: **₹475.08**; Day: **₹575.30** | `sql/q04.sql` |
| Q5 | What is the **on-time %** (delivered within the promised minutes) for night and for day orders since launch? | Night: **80.31%**; Day: **66.58%** | `sql/q05.sql` |
| Q6 | What is the **contribution margin per order** for night and for day orders since launch (including zero-order store-nights)? | Night: **₹-21.52** (after refund margin: ₹-24.36); Day: **₹97.17** (after refund margin: ₹94.88) | `sql/q06.sql` |
| Q7 | Which **city** has the most negative contribution margin per night order? | **Hyderabad** (**₹-52.14**/order; total ₹-263,896.17) | `sql/q07.sql` |
| Q8 | What is the **night repeat rate**: of customers with ≥ 1 night order since launch, what % placed 2 or more? | **85.72%** (7,687 / 8,968) | `sql/q08.sql` |
| Q9 | What is the **refund rate** (refunded GMV as % of GMV) for night and for day orders since launch? | Night: **2.72%** (₹378,998.28); Day: **1.81%** (₹1,503,782.75) | `sql/q09.sql` |
| Q10 | How many **duplicate order rows** did you remove? | **3,702** duplicate `order_id` rows (1,133 exact raw + 2,569 cross-format/spelling) | `sql/q10.sql` |
| Q11 | How many **raw rows** have timestamps stamped in UTC? | **102,224** raw rows (30.04% of raw) | `sql/q11.sql` |
| Q12 | Experiment: **night orders per assigned user** (`free_delivery` vs. `control`) since launch and % lift? | `free_delivery`: **0.7467**, `control`: **0.6501** (**+14.85%** lift) | `sql/q12.sql` |

<details>
<summary><strong>Click to expand exact SQL queries (sql/q01.sql–sql/q12.sql)</strong></summary>

```sql
-- Q1 (sql/q01.sql)
SELECT COUNT(*) AS delivered_orders_all_16_weeks FROM orders_clean;

-- Q2 (sql/q02.sql)
WITH order_refunds AS (
    SELECT o.order_id, o.city, o.gmv, COALESCE(r.refund_amount, 0.0) AS refund_amount
    FROM orders_clean o LEFT JOIN refunds r ON o.order_id = r.order_id
    WHERE o.is_post_launch = TRUE
)
SELECT RANK() OVER (ORDER BY SUM(gmv - refund_amount) DESC) AS city_rank, city,
       COUNT(*) AS delivered_orders, ROUND(SUM(gmv), 2) AS gross_gmv_inr,
       ROUND(SUM(refund_amount), 2) AS refunded_gmv_inr,
       ROUND(SUM(gmv - refund_amount), 2) AS net_gmv_inr
FROM order_refunds GROUP BY city ORDER BY city_rank;

-- Q3 (sql/q03.sql)
SELECT SUM(CASE WHEN is_night THEN 1 ELSE 0 END) AS night_orders,
       COUNT(*) AS total_post_launch_orders,
       ROUND(100.0 * SUM(CASE WHEN is_night THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0), 2) AS night_order_share_pct
FROM orders_clean WHERE is_post_launch = TRUE;

-- Q4 (sql/q04.sql)
SELECT CASE WHEN is_night THEN 'Night (00:00-04:00 IST)' ELSE 'Day (06:00-23:59 IST)' END AS period,
       COUNT(*) AS orders, ROUND(SUM(gmv), 2) AS total_gmv_inr, ROUND(AVG(gmv), 2) AS aov_gmv_inr
FROM orders_clean WHERE is_post_launch = TRUE GROUP BY is_night ORDER BY is_night DESC;

-- Q5 (sql/q05.sql)
SELECT CASE WHEN is_night THEN 'Night (00:00-04:00 IST)' ELSE 'Day (06:00-23:59 IST)' END AS period,
       COUNT(*) AS orders, SUM(CASE WHEN is_on_time THEN 1 ELSE 0 END) AS on_time_orders,
       ROUND(100.0 * SUM(CASE WHEN is_on_time THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0), 2) AS on_time_pct
FROM orders_clean WHERE is_post_launch = TRUE GROUP BY is_night ORDER BY is_night DESC;

-- Q6 (sql/q06.sql)
SELECT CASE WHEN is_night THEN 'Night (00:00-04:00 IST)' ELSE 'Day (06:00-23:59 IST)' END AS period,
       COUNT(*) AS orders, ROUND(AVG(net_revenue), 2) AS avg_net_revenue_inr,
       ROUND(AVG(rider_cost_per_order), 2) AS avg_rider_cost_inr,
       ROUND(AVG(packaging_cost_per_order), 2) AS avg_packaging_cost_inr,
       ROUND(AVG(allocated_night_store_cost), 2) AS avg_night_store_cost_inr,
       ROUND(AVG(contribution_margin), 2) AS contribution_margin_per_order_inr,
       ROUND(AVG(contribution_margin_after_refund_margin), 2) AS cm_per_order_after_refund_margin_inr,
       ROUND(SUM(contribution_margin), 2) AS total_contribution_margin_inr
FROM v_unit_economics WHERE is_post_launch = TRUE GROUP BY is_night ORDER BY is_night DESC;

-- Q7 (sql/q07.sql)
SELECT city, COUNT(*) AS night_orders,
       ROUND(SUM(allocated_night_store_cost), 2) AS total_night_store_cost_inr,
       ROUND(AVG(allocated_night_store_cost), 2) AS avg_night_store_cost_per_order_inr,
       ROUND(AVG(contribution_margin), 2) AS contribution_margin_per_night_order_inr,
       ROUND(SUM(contribution_margin), 2) AS total_night_contribution_margin_inr
FROM v_unit_economics WHERE is_post_launch = TRUE AND is_night = TRUE
GROUP BY city ORDER BY contribution_margin_per_night_order_inr ASC;

-- Q8 (sql/q08.sql)
WITH customer_night_orders AS (
    SELECT customer_id, COUNT(*) AS night_order_count
    FROM orders_clean WHERE is_post_launch = TRUE AND is_night = TRUE GROUP BY customer_id
)
SELECT COUNT(*) AS night_customers,
       SUM(CASE WHEN night_order_count >= 2 THEN 1 ELSE 0 END) AS repeat_night_customers,
       ROUND(100.0 * SUM(CASE WHEN night_order_count >= 2 THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0), 2) AS night_repeat_rate_pct
FROM customer_night_orders;

-- Q9 (sql/q09.sql)
SELECT CASE WHEN o.is_night THEN 'Night (00:00-04:00 IST)' ELSE 'Day (06:00-23:59 IST)' END AS period,
       COUNT(*) AS orders, ROUND(SUM(o.gmv), 2) AS gross_gmv_inr,
       ROUND(SUM(COALESCE(r.refund_amount, 0.0)), 2) AS refunded_gmv_inr,
       ROUND(100.0 * SUM(COALESCE(r.refund_amount, 0.0)) / NULLIF(SUM(o.gmv), 0), 2) AS refund_rate_pct
FROM orders_clean o LEFT JOIN refunds r ON o.order_id = r.order_id
WHERE o.is_post_launch = TRUE GROUP BY o.is_night ORDER BY o.is_night DESC;

-- Q10 (sql/q10.sql)
SELECT COUNT(*) AS raw_rows, COUNT(DISTINCT order_id) AS unique_order_ids,
       COUNT(*) - COUNT(DISTINCT order_id) AS duplicate_order_rows_removed,
       SUM(CASE WHEN is_test THEN 1 ELSE 0 END) AS raw_test_rows_note
FROM read_csv_auto('data/raw/orders.csv', types={'created_at': 'VARCHAR'});

-- Q11 (sql/q11.sql)
SELECT COUNT(*) AS raw_rows,
       SUM(CASE WHEN source_system = 'legacy_pos' THEN 1 ELSE 0 END) AS utc_rows_by_source,
       SUM(CASE WHEN created_at LIKE '%Z' THEN 1 ELSE 0 END) AS utc_rows_by_z_suffix,
       ROUND(100.0 * SUM(CASE WHEN created_at LIKE '%Z' THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0), 2) AS utc_share_pct
FROM read_csv_auto('data/raw/orders.csv', types={'created_at': 'VARCHAR'});

-- Q12 (sql/q12.sql)
WITH user_night_orders AS (
    SELECT ea.customer_id, ea.experiment_group, COALESCE(COUNT(o.order_id), 0) AS night_orders
    FROM experiment_assignment ea
    LEFT JOIN orders_clean o ON ea.customer_id = o.customer_id AND o.is_post_launch = TRUE AND o.is_night = TRUE
    GROUP BY ea.customer_id, ea.experiment_group
),
group_stats AS (
    SELECT experiment_group, COUNT(*) AS assigned_users, SUM(night_orders) AS total_night_orders,
           AVG(CAST(night_orders AS DOUBLE)) AS night_orders_per_user
    FROM user_night_orders GROUP BY experiment_group
)
SELECT experiment_group, assigned_users, total_night_orders,
       ROUND(night_orders_per_user, 4) AS night_orders_per_assigned_user,
       ROUND(100.0 * (night_orders_per_user - MAX(CASE WHEN experiment_group = 'control' THEN night_orders_per_user END) OVER ())
             / NULLIF(MAX(CASE WHEN experiment_group = 'control' THEN night_orders_per_user END) OVER (), 0), 2) AS pct_lift_vs_control
FROM group_stats ORDER BY experiment_group DESC;
```

</details>

---

## M4 — A/B Experiment Readout (`free_delivery` vs. `control`)

Generated by `src/experiment.py` (CSV exports in `data/processed/experiment_*.csv`).

### 1. Randomization, SRM & Treatment Compliance

| Check | Treatment (`free_delivery`) | Control (`control`) | Test | Statistic | p-value | Status |
| --- | --- | --- | --- | ---: | ---: | :---: |
| SRM (50/50 split) | 21,098 (50.23%) | 20,902 (49.77%) | Chi-Square GoF | 0.9147 | 0.3389 | **PASS** |
| City distribution | 4 cities balanced | 4 cities balanced | Chi-Square (df=3) | 2.4062 | 0.4925 | **PASS** |
| Pre-launch orders / user | 3.4076 | 3.4141 | Welch's t-test | -0.2202 | 0.8257 | **PASS** |
| Pre-launch orders / user (NP) | 3.4076 | 3.4141 | Mann-Whitney U | 221,237,737 | 0.5467 | **PASS** |
| Pre-launch GMV / user (INR) | ₹1,961.78 | ₹1,972.91 | Welch's t-test | -0.6223 | 0.5337 | **PASS** |
| Delivery-fee compliance | 100% paid `₹0` | 100% paid `₹25` | Exact audit | — | — | **PASS** |

### 2. Pooled Post-Launch Effects (8 Weeks)

| Metric | Treatment | Control | Abs Diff | 95% CI (Diff) | Lift | Test | p-value |
| --- | ---: | ---: | ---: | --- | ---: | --- | ---: |
| Night conversion rate | 21.53% | 21.18% | +0.35 pp | [-0.43 pp, +1.14 pp] | +1.67% | Two-prop Z-test | 0.3773 |
| Night orders / assigned user | 0.7467 | 0.6501 | +0.0966 | [+0.0670, +0.1262] | **+14.85%** | Welch's t-test | **1.66e-10** |
| Night orders / assigned user (NP) | 0.7467 | 0.6501 | +0.0966 | — | +14.85% | Mann-Whitney U | 0.0160 |
| Night AOV (GMV / order) | ₹475.54 | ₹474.54 | +₹0.99 | [-₹4.19, +₹6.18] | +0.21% | Welch's t-test | 0.7072 |
| CM / night order *(incl. fixed)* | ₹-32.91 | ₹-8.31 | **-₹24.60** | [-₹25.89, -₹23.31] | *worse*¹ | Welch's t-test | **9.31e-299** |
| Variable CM / night order | ₹37.26 | ₹61.99 | **-₹24.73** | [-₹25.86, -₹23.59] | -39.89% | Welch's t-test | < 1e-300 |
| CM / assigned user *(incl. fixed)* | ₹-24.58 | ₹-5.41 | **-₹19.17** | [-₹20.50, -₹17.84] | *worse*¹ | Welch's t-test | **4.88e-174** |
| Variable CM / assigned user | ₹27.82 | ₹40.30 | **-₹12.48** | [-₹14.16, -₹10.80] | **-30.96%** | Welch's t-test | **5.50e-48** |

*¹ Percentage lift omitted where the control denominator is negative so a larger loss cannot be misread as a positive gain.*

### 3. Novelty Effect Decay (Post-Launch Weeks 1–8)

| Post-Launch Week | Dataset Week | Treat Orders | Control Orders | Treat / User | Control / User | % Lift | p-value |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 9 | 2,287 | 1,659 | 0.1084 | 0.0794 | **+36.57%** | 5.61e-17 |
| 2 | 10 | 2,117 | 1,649 | 0.1003 | 0.0789 | +27.19% | 1.31e-10 |
| 3 | 11 | 2,012 | 1,779 | 0.0954 | 0.0851 | +12.05% | 0.0023 |
| 4 | 12 | 1,908 | 1,652 | 0.0904 | 0.0790 | +14.42% | 0.0004 |
| 5 | 13 | 1,863 | 1,675 | 0.0883 | 0.0801 | +10.19% | 0.0112 |
| 6 | 14 | 1,934 | 1,703 | 0.0917 | 0.0815 | +12.51% | 0.0017 |
| 7 | 15 | 1,856 | 1,711 | 0.0880 | 0.0819 | +7.47% | 0.0620 |
| 8 | 16 | 1,777 | 1,761 | 0.0842 | 0.0843 | **−0.03%** | 0.9940 |

- **Linear decay regression:** slope = **`−4.26 pp/week`**, `R² = 0.814`, `p = 0.0022`.
- **Threats to validity:** (1) **SUTVA / rider & store interference** — both arms share the same 16 dark stores and riders, so Week 1 demand spikes can slow control SLAs and bias lift; (2) **short horizon & novelty decay** — pooled 8-week lift massively overstates steady-state ROI; (3) **within-user correlation** — order-level AOV/CM t-tests assume independent orders despite an `85.72%` repeat rate; (4) **fixed-cost allocation coupling** — always read `variable_cm` alongside total CM; (5) **`NIGHT15` promo stacking** (~18% usage in both arms).

---

## M7 — AI Judgment & Verification

**Where AI accelerated the build:**
- Generating boilerplate DuckDB SQL schemas, `CROSS JOIN` store-night spines, standalone `sql/q01.sql`–`sql/q12.sql` files, and Markdown report renderers.
- Scaffolding statistical tests (`scipy.stats` Welch's t-test with Satterthwaite df, two-proportion Z-test, Chi-Square SRM, DiD) and `statsmodels` Holt-Winters backtesting.
- Building the 5-tab Streamlit + Plotly dashboard (`app.py`), including defensive CSS and read-only SQL validation guards in `src/chat_sql.py`.

**How every AI output was verified:**
- **Raw-to-clean reconciliation:** Independently cross-checked `orders_clean` row counts, UTC counts (`102,224`), duplicate counts (`3,702`), and city mappings against raw `data/raw/orders.csv` using both Pandas and DuckDB (`read_csv_auto`).
- **Automated assertions:** Built `pytest tests/test_clean.py` (**7/7 passing**) asserting zero duplicate IDs, zero test/orphan rows, valid canonical cities matching `stores.city`, zero delivered orders in the closed `04:00–05:59` IST window (including converted `legacy_pos` rows), and 100% refund linkage.
- **Accounting conservation:** Verified `SUM(allocated_night_store_cost)` in `v_unit_economics` equals `COUNT(*) × ₹2,300` from `v_store_night_spine` (`₹2,060,800.00` vs. `₹2,060,800.00`, **Δ = `₹0.00`**), plus automated consistency checks in `src/verify_consistency.py`.
- **Dashboard verification:** Ran Streamlit `AppTest` (default load, empty filter states, Tab 5 sample query clicks) and probed `streamlit run app.py --server.headless true` (`/_stcore/health = ok`, `HTTP 200`, zero tracebacks).

**Concrete bugs & traps caught (where initial assumptions/AI output were wrong):**
1. **Delivered timestamp boundary bug (caught by `pytest`):** Our initial `tests/test_clean.py` asserted `MAX(created_at_ist)` would fall on `2026-11-23 0*` based on the raw CSV max (`2026-11-23 04:33:26`). `pytest` **failed** (`'2026-11-22 23:59:33'` ≠ `'2026-11-23 0*'`), revealing that the `2026-11-23` early-morning rows were *refund* events processed after week 16 closed — while delivered orders span exactly 16 weeks (`2026-08-03` to `2026-11-22`).
2. **Naive deduplication & refund-join traps (caught by read-only profiling):** Standard `df.drop_duplicates()` only finds **`1,133`** exact duplicate rows and leaves **`2,569`** cross-system/spelling duplicates behind (`3,702` total). Similarly, raw `REFUNDED` rows append `-R` to `order_id` — a direct join matched `0 / 10,128` rows — and **`4,303`** refunds occur in a different day/night window than their original delivered order.
3. **Negative-denominator % lift & hourly allocation artifact (caught during report review):** Our M4 generator initially printed `**+-0.03%**` for Week 8 and `+295.84%` / `+354.64%` `% lift` on CM metrics because the control denominator was negative (making a *larger loss* read like a positive percentage lift). In M2, inspecting hourly CM also prevented a false claim that `03:00` had worse *per-order* fixed-cost economics (since fixed store cost is allocated at the store-night level, all 4 night hours show `~−₹21.50`/order).

---

## Bonus Analyses

### Bonus 1 — Day-Order Halo Effect (Difference-in-Differences, 56d Pre vs. 56d Post)
- **Observational DiD (Night vs. Non-Night users):** Day orders DiD = **`−0.0530`/user** (`−1.52%`, `p = 0.0889`); Day GMV DiD = **`₹−31.69`/user** (`−1.58%`, `p = 0.1102`). No significant observational halo (consistent with mild substitution or noise).
- **Randomized ITT DiD (`free_delivery` vs. `control`):** Day orders DiD = **`+0.0392`/user** (`+1.15%`, `p = 0.1252`); Day GMV DiD = **`₹+38.53`/user** (`+1.97%`, `p = 0.0184`). Even if real, ~`₹8.48` extra gross margin (22% of `₹38.53`) does **not** offset the **`−₹12.48`/user** night variable CM loss.

### Bonus 2 — 4-Week Night Demand Forecast (Holt-Winters, `seasonal_periods=7`)
- **Selected model:** `damped_trend_add_season` (lowest 14-day holdout RMSE = **`20.27`**, MAE = **`15.49`**, MAPE = **`3.12%`**, AICc = **`382.1`**).
- **Horizon:** `2026-11-23` → `2026-12-20` (28 days).
- **Forecast total:** **`14,157` night orders** (**`505.6`/day** vs. `14,280` actual in prior 28 days); sum of daily 95% PI bounds: `[12,758, 15,551]`.
- **Capacity implication:** Implied load across 16 night-enabled stores is **`31.6` orders/store-night** — well below the **`47.2`** breakeven threshold without store consolidation or basket-size/fee optimization.

### Bonus 3 — "Ask the Data" Text-to-SQL Chat (`src/chat_sql.py` & `app.py` Tab 5)
- Powered by Gemini API (`google-genai`, `gemini-2.5-flash`) with a strict read-only DuckDB safety guard (comment stripping, single-statement check, `SELECT`/`WITH` allowlist, DDL/DML blocklist, `read_only=True` connection).
- Includes **4 one-click sample questions** and graceful **Offline Fallback Mode** when `GEMINI_API_KEY` is absent, returning verified live DuckDB answers, expandable SQL, interactive tables, and CSV downloads.
