# 🦉 Zippto Night Owl — Analytics, Unit Economics & A/B Readout

End-to-end decision-support analytics for **Zippto's Night Owl** (`00:00–03:59 IST`) quick-commerce launch across 16 weeks (340,249 raw order rows → 316,981 cleaned delivered orders, 4 cities, 28 dark stores, 42,000 experiment users).

- **Live Dashboard (Streamlit Community Cloud):** `[LIVE_DASHBOARD_URL_PLACEHOLDER]`
- **Final Report & CFO Memo:** [report/FINAL_REPORT.md](report/FINAL_REPORT.md) *(PDF/Google Doc export: `[REPORT_LINK_PLACEHOLDER]`)*

---

## Executive Summary

| Decision Area | Recommendation | Headline Evidence |
| --- | --- | --- |
| **Network Strategy** | Keep 4 night stores each in **Bengaluru & Mumbai**; consolidate **Hyderabad & Gurugram** `4 → 2` stores | Night CM/order is **−₹21.52** (vs. **+₹97.17** day), but **+₹48.71** variable CM *before* `₹2,060,800` fixed night-store cost. Consolidating saves **`₹515,200` / 8 weeks** (~`₹3.35M`/yr). |
| **Free Night Delivery A/B** | **Do NOT roll out** blanket free delivery | Pooled lift (`+14.85%`, `p = 1.66e-10`) collapses from **`+36.57%` (Wk 1) to `−0.03%` (Wk 8)** (`−4.26 pp/wk`). Variable CM drops **−₹24.73/order** (`−₹12.48/user`). |
| **4-Week Outlook** | Manage capacity to **~506 night orders/day** | Holt-Winters (`MAPE = 3.12%`) forecasts **`14,157`** orders over the next 28 days (`31.6` orders/store-night vs. **`47.2` breakeven**). |

---

## Architecture

```mermaid
flowchart LR
    A["data/raw/<br/>zippto_night_owl_v1.1.zip"] --> B["src/clean.py<br/>UTC→IST, City Map,<br/>Dedup, Refunds, Tests"]
    B --> C[("data/zippto_clean.duckdb<br/>(12.8 MB, tracked)")]
    B --> P["tests/test_clean.py<br/>7/7 pytest checks"]
    C --> D["src/economics.py<br/>v_store_night_spine &<br/>v_unit_economics"]
    D --> E["sql/q01.sql .. q12.sql<br/>src/run_queries.py"]
    D --> F["src/experiment.py<br/>SRM, Welch/Z/MWU,<br/>Novelty Decay"]
    D --> G["src/forecast.py<br/>Halo DiD &<br/>Holt-Winters 28d"]
    F --> H["data/processed/*.csv"]
    G --> H
    C --> I["app.py<br/>5-Tab Streamlit Dashboard"]
    H --> I
    C --> J["src/chat_sql.py<br/>Read-Only Gemini Text-to-SQL"]
    J --> I
    E --> K["report/FINAL_REPORT.md<br/>src/verify_consistency.py"]
```

---

## Repository Structure

| Path | Purpose |
| --- | --- |
| **`src/clean.py`** | Deterministic cleaning pipeline: converts `102,224` UTC rows to IST, maps 13 city variants → 4 canonical cities, deduplicates `3,702` `order_id`s, removes test orders, separates `orders_cancelled` and `-R` `refunds`, builds `data/zippto_clean.duckdb`. |
| **`sql/q01.sql` – `sql/q12.sql`** | Standalone SQL queries answering all 12 business questions in `questions.md`. |
| `src/economics.py` | Creates `v_store_night_spine` (`CROSS JOIN`, 896 store-nights) and `v_unit_economics` (Δ = `₹0.00` reconciliation). |
| `src/run_queries.py` | Executes `q01.sql`–`q12.sql` and exports `report/m2_unit_economics.md` & `report/m3_12_questions.md`. |
| `src/experiment.py` | M4 A/B readout (SRM, balance, Z/Welch/MWU tests, Week 1–8 novelty decay, threats to validity) + CSV exports. |
| `src/forecast.py` | Bonus 1 (Day-order Halo Effect DiD) & Bonus 2 (28-day Holt-Winters night demand forecast with PIs). |
| `src/chat_sql.py` | Bonus 3 read-only Text-to-SQL engine using `google-genai` (with offline fallback when no `GEMINI_API_KEY` is set). |
| `src/verify_consistency.py` | Automated verifier checking all `48 / 48` headline metrics in `report/FINAL_REPORT.md` against DuckDB & CSVs. |
| `app.py` | Public-ready 5-tab Streamlit dashboard (Executive Overview, Unit Economics, A/B Readout, Halo & Forecast, Ask the Data). |
| `data/zippto_clean.duckdb` | Cleaned, self-contained DuckDB database (**12.8 MB**, committed directly so Streamlit Cloud boots with zero Git LFS setup). |
| `data/processed/*.csv` | Precomputed experiment, halo, and forecast summary tables for instant dashboard loading. |
| `report/` | `FINAL_REPORT.md` (with 1-page CFO Memo) plus milestone reports `m1`–`m5`. |
| `tests/test_clean.py` | Pytest validation suite for data quality invariants. |

---

## Run Locally

```bash
# 1. Clone and install dependencies
git clone <YOUR_GITHUB_REPO_URL>
cd Zippto
pip install -r requirements.txt

# 2. Launch the dashboard immediately (uses tracked data/zippto_clean.duckdb)
streamlit run app.py
```

### Optional: Rebuild Pipeline from Raw Data
If you place the extracted `zippto_night_owl_v1.1.zip` files inside `data/raw/`:

```bash
python src/clean.py              # Rebuild data/zippto_clean.duckdb & M1 audit
pytest tests/test_clean.py -v    # Verify 7/7 data quality assertions
python src/run_queries.py        # Build views, run sql/q01..q12.sql, export M2/M3
python src/experiment.py         # Run M4 A/B readout & CSV exports
python src/forecast.py           # Run Halo DiD & 28-day Holt-Winters forecast
python src/verify_consistency.py # Confirm 48/48 report parity checks
```

### Optional: Enable Live Gemini Text-to-SQL in Tab 5
Set `GEMINI_API_KEY` as an environment variable (or in Streamlit Community Cloud **Secrets**). Without it, Tab 5 runs cleanly in **Offline Fallback Mode** with 4 one-click live DuckDB sample queries.
```bash
# Linux/macOS
export GEMINI_API_KEY="your-key"
# Windows PowerShell
$env:GEMINI_API_KEY="your-key"
```

---

## What You Built, in 3 Lines

> Built an end-to-end analytics pipeline, A/B readout, 4-week forecast, and public Streamlit dashboard for Zippto's Night Owl launch—turning 340K messy rows into a clear CFO plan: keep Bengaluru/Mumbai, consolidate Hyderabad/Gurugram (4→2 stores), and reject blanket free delivery. Built with deterministic Python/DuckDB SQL (store-night spine, zero-NULL Q1–Q12), pytest + 48/48 consistency checks, SciPy/Holt-Winters, Plotly, and guarded Gemini Text-to-SQL chat. Next, I'd test MOV-gated free delivery (≥₹650) with a city-clustered holdout to reduce SUTVA interference and novelty bias.

---

## Deployment Notes (Streamlit Community Cloud)
- **Main file path:** `app.py`
- **Python dependencies:** `requirements.txt` (pinned, cross-platform, no local-only packages)
- **Data bundling:** `data/zippto_clean.duckdb` (`12.8 MB`) and `data/processed/*.csv` are tracked directly in Git (well under GitHub's 100 MB limit; raw `data/raw/orders.csv` is gitignored). `app.py` handles the absent raw CSV gracefully in Tab 1's Q1–Q12 reference expander.
- **Optional secret:** Add `GEMINI_API_KEY = "..."` in App Settings → Secrets to enable free-form natural-language SQL.
