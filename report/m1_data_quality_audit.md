# Milestone 1 — Data Quality Audit

Source: `data/raw/orders.csv` and dimension files (`zippto_night_owl_v1.1.zip`).  
Pipeline: `src/clean.py` (deterministic, reproducible).  
Output database: `data/zippto_clean.duckdb`.

## 1. Summary Audit Table

| Issue | Rows Affected | Fix Applied | Row Count Before | Row Count After |
| --- | ---: | --- | ---: | ---: |
| Mixed UTC and IST timestamps (`legacy_pos` UTC vs `app` IST) | 102,224 | Converted UTC rows (`source_system='legacy_pos'`, trailing `Z`) to naive `Asia/Kolkata` (`created_at_ist`); derived `is_night` (00:00–04:00 IST) and `is_post_launch` (>= 2026-09-28 00:00 IST) | 340,249 | 340,249 |
| City spelling, casing & trailing-whitespace variants (13 → 4 cities) | 102,359 | Trimmed, lowercased, and mapped via explicit `CITY_MAP` to `Bengaluru`, `Mumbai`, `Gurugram`, `Hyderabad`; verified 100% match with `stores.city` | 340,249 | 340,249 |
| Duplicate `order_id` rows (1,133 exact raw + 2,569 cross-system/spelling) | 3,702 | Verified zero conflicting business values after normalization; deterministically kept `app` over `legacy_pos` and dropped duplicate `order_id` rows | 340,249 | 336,547 |
| Internal / QA test orders (`is_test=True`, `C_TEST_QA`; 917 in raw, 17 already dropped as duplicates) | 900 | Filtered out all rows flagged `is_test=True` / `C_TEST_QA` / `T*` prefix | 336,547 | 335,647 |
| Cancelled orders (`status='CANCELLED'`, null `delivered_minutes`) | 8,661 | Separated into `orders_cancelled` so `orders_clean` holds delivered orders only | 335,647 | 326,986 |
| Negative refund rows (`status='REFUNDED'`, `order_id` suffix `-R`, negative `gmv`) | 10,005 | Separated into `refunds` table linked by base `order_id` (100% matched to `orders_clean`); preserved signed `gmv` and `refund_amount` | 326,986 | 316,981 |

## 2. Duplicate Order Breakdown (Question 10)

- **Total duplicate `order_id` rows removed:** **3,702**
  - Exact raw duplicate rows (identical across all raw columns): **1,133**
  - Cross-system / city-spelling duplicate rows (identical after normalization): **2,569**
- Removed by status: `CANCELLED` = 102, `DELIVERED` = 3,477, `REFUNDED` = 123
- Of the 3,702 removed duplicates: **3,685** non-test and **17** test (`is_test = True`).
- Verification: **0** duplicate `order_id` pairs had conflicting business values after city and IST normalization. Deterministic tie-breaker keeps `app` (native IST) over `legacy_pos` (UTC).

## 3. City Spelling Normalization

| Raw City Value | Canonical City | Raw Rows | Normalized? |
| --- | --- | ---: | :---: |
| `Bengaluru` | Bengaluru | 80,300 | No |
| `bengaluru ` | Bengaluru | 11,624 | Yes |
| `Bangalore` | Bengaluru | 11,578 | Yes |
| `BLR` | Bengaluru | 11,501 | Yes |
| `Gurugram` | Gurugram | 42,640 | No |
| `Gurgaon` | Gurugram | 9,228 | Yes |
| `gurugram` | Gurugram | 9,088 | Yes |
| `Hyderabad` | Hyderabad | 42,111 | No |
| `hyderabad ` | Hyderabad | 9,041 | Yes |
| `Hyd` | Hyderabad | 9,035 | Yes |
| `Mumbai` | Mumbai | 72,839 | No |
| `Bombay` | Mumbai | 15,687 | Yes |
| `mumbai` | Mumbai | 15,577 | Yes |

## 4. Refund Linkage Verification

- Deduplicated non-test refund rows: **10,005**
- Matched to `orders_clean.order_id` after stripping `-R` suffix: **10,005 / 10,005** (100%)
- Total refunded GMV (all 16 weeks, signed negative): **₹-3,374,553.45**
- Full refunds (`abs(refund) == order gmv`): **66**; Partial refunds: **9,939**
- Cross-window note: **4,303** refund rows have a refund timestamp in a different night/day window than their original delivered order. Both `created_at_ist` (refund event time) and `order_id` (linking to original order attributes) are preserved in `refunds`.

## 5. Cleaned DuckDB Tables (`data/zippto_clean.duckdb`)

| Table | Row Count | Notes |
| --- | ---: | --- |
| `orders_clean` | 316,981 | Delivered, deduped, non-test orders (IST) |
| `refunds` | 10,005 | Refund rows linked by base `order_id` |
| `orders_cancelled` | 8,661 | Non-test cancelled orders (funnel reference) |
| `customers` | 42,000 | Customer dimension |
| `stores` | 28 | Store dimension (16 night-enabled, 12 day-only) |
| `riders` | 240 | Rider dimension |
| `experiment_assignment` | 42,000 | Free-delivery vs control assignment |
| `cost_sheet` | 24 | Hourly rider costs + margin/packaging/night-store parameters |
| `cost_sheet_params` | 1 | 1-row JSON cost parameters |
| `cost_rider_by_hour` | 24 | 24-hour rider cost lookup |
