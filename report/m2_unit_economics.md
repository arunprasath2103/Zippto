# Milestone 2 — Unit Economics Model

Database views: `v_store_night_spine` and `v_unit_economics` in `data/zippto_clean.duckdb` (`src/economics.py`).  
Scope: Post-launch delivered orders (`2026-09-28` through `2026-11-22`, 56 exact nights / 8 weeks).

## Bottom Line: Are Night Orders Margin-Positive?

**No.** Under the exact `cost_sheet.json` formula, night orders earn **₹-21.52 per order** (total post-launch night contribution margin: **₹-631,513.43**), compared to **+₹97.17 per order** during the day.  
- **Variable CM before fixed night store cost** is **+₹48.71/order** — night orders *are* variable-margin positive!  
- **Breakeven volume** per store-night at current economics is **47.2 orders/store-night** (vs **32.7** actual across 16 night-enabled stores).
- All 4 cities are currently negative on night CM per order, driven by fixed store operating cost (`₹2,300/store/night`) spread over smaller order volumes in Hyderabad and Gurugram.

## 1. Store-Night Spine Reconciliation

- Night-enabled stores × post-launch dates: **896 store-nights** (16 stores × 56 nights)
- Zero-order store-nights: **0** (spine still handles reallocation dynamically if any occurred)
- Total night store cost (`spine`): **₹2,060,800.00**
- Total allocated in `v_unit_economics`: **₹2,060,800.00** (exact reconciliation: Δ = ₹0.00)

## 2. Contribution Margin by Period (Post-Launch)

| period | orders | aov_gmv | avg_discount | avg_deliv_fee | avg_refund | avg_net_rev | avg_rider_cost | avg_pkg_cost | avg_night_store_cost | cm_per_order | cm_after_ref_margin | cm_after_full_refund | total_cm_inr |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Night (00:00-03:59) | 29,343 | 475.08 | 10.84 | 11.58 | 12.92 | 113.71 | 58.00 | 7 | 70.23 | -21.52 | -24.36 | -34.44 | -631,513.43 |
| Day (06:00-23:59) | 144,383 | 575.30 | 11.73 | 15.00 | 10.42 | 138.99 | 34.81 | 7 | 0 | 97.17 | 94.88 | 86.76 | 14,030,313.76 |

> **Formula notes:**  
> - `cm_per_order` (primary, `cost_sheet.json`): `0.22 × (GMV - discount) + delivery_fee - rider_cost - packaging - allocated_night_store_cost`  
> - `cm_after_ref_margin`: deducts lost 22% gross margin on refunded GMV (`0.22 × (GMV - refund_amount - discount) + ...`)  
> - `cm_after_full_refund`: conservative stress case deducting 100% of `refund_amount`

## 3. Contribution Margin by Hour Band (Post-Launch)

| hour_band | orders | aov_gmv | avg_net_rev | avg_rider_cost | avg_pkg_cost | avg_night_store_cost | cm_per_order | cm_after_ref_margin | total_cm_inr |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| 00:00-03:59 Night | 29,343 | 475.08 | 113.71 | 58.00 | 7 | 70.23 | -21.52 | -24.36 | -631,513.43 |
| 06:00-21:59 Day | 129,727 | 575.28 | 138.98 | 34.00 | 7 | 0 | 97.98 | 95.70 | 12,710,941.25 |
| 22:00-23:59 Late Evening | 14,656 | 575.48 | 139.02 | 42.00 | 7 | 0 | 90.02 | 87.68 | 1,319,372.51 |

## 4. Night Contribution Margin by City (Post-Launch)

| city | night_orders | aov_gmv | avg_discount | avg_deliv_fee | avg_net_rev | avg_rider_cost | avg_pkg_cost | total_night_store_cost | avg_night_store_cost | cm_per_order | cm_after_ref_margin | total_cm_inr |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Hyderabad | 5,061 | 478.21 | 11.08 | 11.89 | 114.65 | 58.00 | 7 | 515,200.00 | 101.80 | -52.14 | -54.67 | -263,896.17 |
| Gurugram | 5,239 | 471.39 | 10.92 | 11.38 | 112.68 | 58.00 | 7 | 515,200.00 | 98.34 | -50.65 | -53.49 | -265,379.95 |
| Mumbai | 8,973 | 472.94 | 10.77 | 11.33 | 113.01 | 58.00 | 7 | 515,200.00 | 57.42 | -9.41 | -12.34 | -84,421.58 |
| Bengaluru | 10,070 | 477.32 | 10.74 | 11.75 | 114.39 | 58.00 | 7 | 515,200.00 | 51.16 | -1.77 | -4.69 | -17,815.72 |

## 5. Day Contribution Margin by City (Post-Launch, Reference)

| city | day_orders | aov_gmv | avg_net_rev | avg_rider_cost | cm_per_order | total_cm_inr |
| --- | --- | --- | --- | --- | --- | --- |
| Bengaluru | 48,679 | 574.42 | 138.80 | 34.81 | 96.98 | 4,721,095.36 |
| Hyderabad | 25,581 | 575.15 | 138.94 | 34.80 | 97.14 | 2,484,849.01 |
| Mumbai | 44,353 | 575.08 | 138.96 | 34.82 | 97.14 | 4,308,567.26 |
| Gurugram | 25,770 | 577.50 | 139.44 | 34.81 | 97.63 | 2,515,802.12 |
