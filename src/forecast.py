"""Bonus 1 (Day-Order Halo Effect DiD) and Bonus 2 (4-Week Night Demand Forecast).

Exports:
- data/processed/halo_effect.csv
- data/processed/night_forecast.csv
- report/m5_halo_and_forecast.md
"""

from __future__ import annotations

import math
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.tsa.holtwinters import ExponentialSmoothing

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "data" / "zippto_clean.duckdb"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
REPORT_PATH = PROJECT_ROOT / "report" / "m5_halo_and_forecast.md"


def did_welch_summary(
    treat_pre: np.ndarray,
    treat_post: np.ndarray,
    ctrl_pre: np.ndarray,
    ctrl_post: np.ndarray,
    alpha: float = 0.05,
) -> dict[str, float]:
    """Difference-in-Differences on paired user deltas: (T_post - T_pre) - (C_post - C_pre)."""
    d_t = treat_post - treat_pre
    d_c = ctrl_post - ctrl_pre

    m_t_pre, m_t_post = float(np.mean(treat_pre)), float(np.mean(treat_post))
    m_c_pre, m_c_post = float(np.mean(ctrl_pre)), float(np.mean(ctrl_post))
    m_dt, m_dc = float(np.mean(d_t)), float(np.mean(d_c))
    did = m_dt - m_dc

    v_t, v_c = float(np.var(d_t, ddof=1)), float(np.var(d_c, ddof=1))
    n_t, n_c = len(d_t), len(d_c)
    se = math.sqrt(v_t / n_t + v_c / n_c)
    t_stat = did / se if se > 0 else 0.0
    num = (v_t / n_t + v_c / n_c) ** 2
    den = ((v_t / n_t) ** 2) / (n_t - 1) + ((v_c / n_c) ** 2) / (n_c - 1)
    df = num / den if den > 0 else float(n_t + n_c - 2)
    p_val = float(2 * stats.t.sf(abs(t_stat), df))
    t_crit = float(stats.t.ppf(1 - alpha / 2, df))

    counterfactual_post = m_t_pre + m_dc
    did_pct = (100.0 * did / counterfactual_post) if counterfactual_post > 0 else float("nan")

    return {
        "treat_pre": m_t_pre,
        "treat_post": m_t_post,
        "treat_delta": m_dt,
        "ctrl_pre": m_c_pre,
        "ctrl_post": m_c_post,
        "ctrl_delta": m_dc,
        "did_estimate": did,
        "did_pct_vs_counterfactual": did_pct,
        "ci_95_low": did - t_crit * se,
        "ci_95_high": did + t_crit * se,
        "t_stat": t_stat,
        "p_value": p_val,
        "n_treat": n_t,
        "n_control": n_c,
    }


def df_to_md(df: pd.DataFrame) -> str:
    headers = list(df.columns)
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for _, row in df.iterrows():
        cells = []
        for col in headers:
            v = row[col]
            if isinstance(v, (float, np.floating)):
                if pd.isna(v):
                    cells.append("—")
                elif "p_val" in col.lower() and 0 < v < 0.0001:
                    cells.append(f"{v:.2e}")
                else:
                    cells.append(f"{v:,.4f}" if abs(v) < 10 else f"{v:,.2f}")
            elif isinstance(v, (int, np.integer)):
                cells.append(f"{int(v):,}")
            else:
                cells.append(str(v))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def fmt_p(p: float) -> str:
    return f"{p:.2e}" if p < 1e-4 else f"{p:.4f}"


def run_halo_effect(con: duckdb.DuckDBPyConnection) -> pd.DataFrame:
    """Compute observational DiD (night vs non-night users) + randomized ITT check."""
    panel = con.execute(
        """
        WITH night_flag AS (
            SELECT
                customer_id,
                COUNT(*) AS night_orders_post
            FROM orders_clean
            WHERE is_post_launch = TRUE AND is_night = TRUE
            GROUP BY customer_id
        ),
        day_stats AS (
            SELECT
                customer_id,
                SUM(CASE WHEN NOT is_post_launch THEN 1 ELSE 0 END) AS day_orders_pre,
                SUM(CASE WHEN is_post_launch THEN 1 ELSE 0 END) AS day_orders_post,
                SUM(CASE WHEN NOT is_post_launch THEN gmv ELSE 0.0 END) AS day_gmv_pre,
                SUM(CASE WHEN is_post_launch THEN gmv ELSE 0.0 END) AS day_gmv_post
            FROM orders_clean
            WHERE is_night = FALSE
            GROUP BY customer_id
        )
        SELECT
            c.customer_id,
            c.city,
            ea.experiment_group,
            COALESCE(nf.night_orders_post, 0) > 0 AS is_night_user,
            COALESCE(ds.day_orders_pre, 0) AS day_orders_pre,
            COALESCE(ds.day_orders_post, 0) AS day_orders_post,
            COALESCE(ds.day_gmv_pre, 0.0) AS day_gmv_pre,
            COALESCE(ds.day_gmv_post, 0.0) AS day_gmv_post
        FROM customers c
        JOIN experiment_assignment ea USING (customer_id)
        LEFT JOIN night_flag nf USING (customer_id)
        LEFT JOIN day_stats ds USING (customer_id)
        """
    ).df()

    rows = []
    # 1. Observational DiD: Night-ordering users vs Non-night users
    n_u = panel[panel["is_night_user"]]
    nn_u = panel[~panel["is_night_user"]]
    for metric, pre_col, post_col in [
        ("Day orders / user (56d)", "day_orders_pre", "day_orders_post"),
        ("Day GMV / user (INR, 56d)", "day_gmv_pre", "day_gmv_post"),
    ]:
        res = did_welch_summary(
            n_u[pre_col].to_numpy(float),
            n_u[post_col].to_numpy(float),
            nn_u[pre_col].to_numpy(float),
            nn_u[post_col].to_numpy(float),
        )
        rows.append(
            {
                "comparison": "Night vs Non-Night Users (Observational DiD)",
                "metric": metric,
                **res,
            }
        )

    # 2. Causal ITT Halo Check: free_delivery vs control (randomized!)
    t_u = panel[panel["experiment_group"] == "free_delivery"]
    c_u = panel[panel["experiment_group"] == "control"]
    for metric, pre_col, post_col in [
        ("Day orders / user (56d)", "day_orders_pre", "day_orders_post"),
        ("Day GMV / user (INR, 56d)", "day_gmv_pre", "day_gmv_post"),
    ]:
        res = did_welch_summary(
            t_u[pre_col].to_numpy(float),
            t_u[post_col].to_numpy(float),
            c_u[pre_col].to_numpy(float),
            c_u[post_col].to_numpy(float),
        )
        rows.append(
            {
                "comparison": "Free Delivery vs Control (Randomized ITT DiD)",
                "metric": metric,
                **res,
            }
        )

    halo_df = pd.DataFrame(rows)
    halo_df.to_csv(PROCESSED_DIR / "halo_effect.csv", index=False)
    return halo_df


def run_night_forecast(
    con: duckdb.DuckDBPyConnection, horizon_days: int = 28
) -> tuple[pd.DataFrame, dict[str, float]]:
    """Fit Holt-Winters Exponential Smoothing (seasonal_periods=7) and forecast 28 days."""
    daily = con.execute(
        """
        SELECT
            CAST(order_date_ist AS DATE) AS date,
            COUNT(*) AS night_orders
        FROM orders_clean
        WHERE is_post_launch = TRUE
          AND is_night = TRUE
        GROUP BY 1
        ORDER BY 1
        """
    ).df()
    daily["date"] = pd.to_datetime(daily["date"])
    idx = pd.date_range(daily["date"].min(), daily["date"].max(), freq="D")
    series = (
        daily.set_index("date")["night_orders"]
        .reindex(idx, fill_value=0)
        .astype(float)
    )
    series.index.freq = "D"

    # Quick rolling backtest (last 14 days holdout) comparing trend=add/damped/None
    train = series.iloc[:-14]
    test = series.iloc[-14:]
    candidates = [
        ("add_trend_add_season", {"trend": "add", "damped_trend": False, "seasonal": "add"}),
        ("damped_trend_add_season", {"trend": "add", "damped_trend": True, "seasonal": "add"}),
        ("no_trend_add_season", {"trend": None, "damped_trend": False, "seasonal": "add"}),
    ]
    bt_scores = []
    for name, kwargs in candidates:
        m = ExponentialSmoothing(
            train,
            seasonal_periods=7,
            initialization_method="estimated",
            **kwargs,
        ).fit(optimized=True)
        pred = m.forecast(14)
        mae = float(np.mean(np.abs(test.to_numpy() - pred.to_numpy())))
        rmse = float(np.sqrt(np.mean((test.to_numpy() - pred.to_numpy()) ** 2)))
        mape = float(
            100.0 * np.mean(np.abs((test.to_numpy() - pred.to_numpy()) / test.to_numpy()))
        )
        bt_scores.append((name, kwargs, mae, rmse, mape))

    # Pick lowest holdout RMSE model
    best_name, best_kwargs, bt_mae, bt_rmse, bt_mape = min(
        bt_scores, key=lambda x: x[3]
    )

    # Fit selected Holt-Winters model on all 56 days
    model = ExponentialSmoothing(
        series,
        seasonal_periods=7,
        initialization_method="estimated",
        **best_kwargs,
    ).fit(optimized=True)

    fitted = model.fittedvalues
    fc_mean = model.forecast(horizon_days)

    # Simulation-based prediction intervals (80% and 95%)
    sims = model.simulate(
        nsimulations=horizon_days,
        repetitions=2000,
        error="add",
        random_state=42,
    )
    ci_80_low = np.clip(np.quantile(sims, 0.10, axis=1), 0, None)
    ci_80_high = np.quantile(sims, 0.90, axis=1)
    ci_95_low = np.clip(np.quantile(sims, 0.025, axis=1), 0, None)
    ci_95_high = np.quantile(sims, 0.975, axis=1)

    hist_df = pd.DataFrame(
        {
            "date": series.index.strftime("%Y-%m-%d"),
            "type": "actual",
            "dow": series.index.day_name(),
            "actual_night_orders": series.to_numpy(),
            "forecast_night_orders": fitted.to_numpy(),
            "ci_80_low": np.nan,
            "ci_80_high": np.nan,
            "ci_95_low": np.nan,
            "ci_95_high": np.nan,
        }
    )

    fc_df = pd.DataFrame(
        {
            "date": fc_mean.index.strftime("%Y-%m-%d"),
            "type": "forecast",
            "dow": fc_mean.index.day_name(),
            "actual_night_orders": np.nan,
            "forecast_night_orders": np.clip(fc_mean.to_numpy(), 0, None),
            "ci_80_low": ci_80_low,
            "ci_80_high": ci_80_high,
            "ci_95_low": ci_95_low,
            "ci_95_high": ci_95_high,
        }
    )

    out_df = pd.concat([hist_df, fc_df], ignore_index=True)
    out_df.to_csv(PROCESSED_DIR / "night_forecast.csv", index=False)

    # Rider / capacity implication (using 524/day baseline -> store-night avg)
    last_28_actual = float(series.iloc[-28:].sum())
    fc_total = float(fc_df["forecast_night_orders"].sum())
    fc_ci95_total_low = float(fc_df["ci_95_low"].sum())
    fc_ci95_total_high = float(fc_df["ci_95_high"].sum())

    metrics = {
        "best_model": best_name,
        "aicc": float(model.aicc),
        "bt_mae": bt_mae,
        "bt_rmse": bt_rmse,
        "bt_mape": bt_mape,
        "actual_56d_total": float(series.sum()),
        "last_28d_actual_total": last_28_actual,
        "forecast_28d_total": fc_total,
        "forecast_28d_daily_avg": fc_total / horizon_days,
        "forecast_28d_ci95_low_sum": fc_ci95_total_low,
        "forecast_28d_ci95_high_sum": fc_ci95_total_high,
        "avg_orders_per_store_night_fc": fc_total / (horizon_days * 16),
        "fc_start": fc_df["date"].iloc[0],
        "fc_end": fc_df["date"].iloc[-1],
        "bt_comparison": bt_scores,
    }
    return out_df, metrics


def write_report(halo_df: pd.DataFrame, fc_df: pd.DataFrame, fc_metrics: dict) -> None:
    obs_ord = halo_df.iloc[0]
    obs_gmv = halo_df.iloc[1]
    itt_ord = halo_df.iloc[2]
    itt_gmv = halo_df.iloc[3]

    bt_df = pd.DataFrame(
        [
            {"model": name, "holdout_mae": mae, "holdout_rmse": rmse, "holdout_mape_pct": mape}
            for name, _, mae, rmse, mape in fc_metrics["bt_comparison"]
        ]
    )

    lines = [
        "# Milestone 5 (Bonuses) — Day-Order Halo Effect & 4-Week Night Forecast",
        "",
        "Generated by `src/forecast.py`. CSV exports: `data/processed/halo_effect.csv` and `data/processed/night_forecast.csv`.",
        "",
        "## Bonus 1 — Day-Order Halo Effect (Difference-in-Differences)",
        "",
        "Compares **daytime (`06:00–23:59 IST`)** order frequency and GMV across Pre-Launch (Weeks 1–8, 56 days) vs. Post-Launch (Weeks 9–16, 56 days).",
        "",
        df_to_md(
            halo_df[
                [
                    "comparison",
                    "metric",
                    "treat_pre",
                    "treat_post",
                    "ctrl_pre",
                    "ctrl_post",
                    "did_estimate",
                    "did_pct_vs_counterfactual",
                    "ci_95_low",
                    "ci_95_high",
                    "p_value",
                ]
            ]
        ),
        "",
        "### Key Interpretation",
        f"- **Observational DiD (Night vs. Non-Night users):** Day orders DiD = **{obs_ord['did_estimate']:+.4f} orders/user** "
        f"({obs_ord['did_pct_vs_counterfactual']:+.2f}%, p = {fmt_p(obs_ord['p_value'])}); "
        f"Day GMV DiD = **₹{obs_gmv['did_estimate']:+,.2f}/user** "
        f"({obs_gmv['did_pct_vs_counterfactual']:+.2f}%, p = {fmt_p(obs_gmv['p_value'])}).",
        f"- **Randomized ITT DiD (`free_delivery` vs. `control`):** Day orders DiD = **{itt_ord['did_estimate']:+.4f} orders/user** "
        f"(p = {fmt_p(itt_ord['p_value'])}); Day GMV DiD = **₹{itt_gmv['did_estimate']:+,.2f}/user** "
        f"(p = {fmt_p(itt_gmv['p_value'])}).",
        "- **Caution on causality:** Night-user status is self-selected (more active customers are more likely to try night delivery). Checking both the observational DiD *and* the randomized ITT DiD guards against mistaking selection/regression-to-the-mean for a true causal halo effect.",
        "",
        "## Bonus 2 — 4-Week Night Demand Forecast (Holt-Winters, `seasonal_periods=7`)",
        "",
        f"- **Selected model:** `{fc_metrics['best_model']}` (lowest 14-day holdout RMSE = **{fc_metrics['bt_rmse']:.2f}**, MAE = **{fc_metrics['bt_mae']:.2f}**, MAPE = **{fc_metrics['bt_mape']:.2f}%**, AICc = **{fc_metrics['aicc']:.1f}**)",
        f"- **Forecast window:** `{fc_metrics['fc_start']}` to `{fc_metrics['fc_end']}` (28 days)",
        f"- **28-day forecast total:** **{fc_metrics['forecast_28d_total']:,.0f} night orders** (daily avg: **{fc_metrics['forecast_28d_daily_avg']:.1f}**/day; vs last 28d actual: **{fc_metrics['last_28d_actual_total']:,.0f}**)",
        f"- **Sum of daily 95% PI bounds:** [{fc_metrics['forecast_28d_ci95_low_sum']:,.0f}, {fc_metrics['forecast_28d_ci95_high_sum']:,.0f}]",
        f"- **Implied orders per store-night (16 night stores):** **{fc_metrics['avg_orders_per_store_night_fc']:.1f}** (vs **47.2** breakeven — still below breakeven without volume growth, store consolidation, or AOV/fee optimization).",
        "",
        "### Model Comparison (14-Day Holdout Backtest)",
        "",
        df_to_md(bt_df),
        "",
        "### First 7 Days of Forecast (Sample)",
        "",
        df_to_md(
            fc_df[fc_df["type"] == "forecast"].head(7)[
                [
                    "date",
                    "dow",
                    "forecast_night_orders",
                    "ci_80_low",
                    "ci_80_high",
                    "ci_95_low",
                    "ci_95_high",
                ]
            ]
        ),
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        halo_df = run_halo_effect(con)
        fc_df, fc_metrics = run_night_forecast(con, horizon_days=28)
    finally:
        con.close()

    write_report(halo_df, fc_df, fc_metrics)

    print("=" * 84)
    print("BONUS 1 — DAY-ORDER HALO EFFECT (DIFFERENCE-IN-DIFFERENCES)")
    print("=" * 84)
    for _, r in halo_df.iterrows():
        print(
            f"  [{r['comparison']}] {r['metric']}: "
            f"DiD={r['did_estimate']:+.4f} ({r['did_pct_vs_counterfactual']:+.2f}%), "
            f"95% CI [{r['ci_95_low']:+.4f}, {r['ci_95_high']:+.4f}], p={fmt_p(r['p_value'])}"
        )

    print("\n" + "=" * 84)
    print("BONUS 2 — 4-WEEK NIGHT DEMAND FORECAST (HOLT-WINTERS)")
    print("=" * 84)
    print(f"  Best model: {fc_metrics['best_model']} (holdout MAE={fc_metrics['bt_mae']:.2f}, RMSE={fc_metrics['bt_rmse']:.2f}, MAPE={fc_metrics['bt_mape']:.2f}%)")
    print(f"  Horizon: {fc_metrics['fc_start']} -> {fc_metrics['fc_end']} (28 days)")
    print(f"  Last 28d actual total:  {fc_metrics['last_28d_actual_total']:,.0f} orders")
    print(f"  Next 28d forecast:      {fc_metrics['forecast_28d_total']:,.0f} orders ({fc_metrics['forecast_28d_daily_avg']:.1f}/day)")
    print(f"  Implied orders/store-night: {fc_metrics['avg_orders_per_store_night_fc']:.1f} (vs 47.2 breakeven)")
    print(f"  Saved: {PROCESSED_DIR / 'halo_effect.csv'}, {PROCESSED_DIR / 'night_forecast.csv'}, {REPORT_PATH}")


if __name__ == "__main__":
    main()
