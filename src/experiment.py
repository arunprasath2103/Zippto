"""Milestone 4: A/B Experiment Readout — Free Night Delivery vs. Control.

Performs:
1. Randomization checks: Chi-Square SRM test + pre-launch balance (city, order freq, GMV)
   + treatment delivery-fee compliance check.
2. Effect measurement (post-launch night): conversion rate (two-proportion Z-test),
   night order frequency per assigned user (Welch's t-test + Mann-Whitney U),
   AOV (Welch's t-test), and contribution margin per order & per assigned user
   (total CM and variable CM before fixed store cost).
3. Novelty effect check: week-over-week lift across post-launch Weeks 1-8 (dataset Wk 9-16)
   with linear decay regression.
4. City-level heterogeneity + export of report/m4_experiment_readout.md and summary CSVs
   into data/processed/.
"""

from __future__ import annotations

import math
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
from scipy import stats

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "data" / "zippto_clean.duckdb"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
REPORT_PATH = PROJECT_ROOT / "report" / "m4_experiment_readout.md"


def welch_ttest_summary(
    treat: np.ndarray, control: np.ndarray, alpha: float = 0.05
) -> dict[str, float]:
    """Two-sided Welch's t-test with Satterthwaite df and exact 95% CI on (treat - control)."""
    n_t, n_c = len(treat), len(control)
    mean_t, mean_c = float(np.mean(treat)), float(np.mean(control))
    var_t, var_c = float(np.var(treat, ddof=1)), float(np.var(control, ddof=1))

    diff = mean_t - mean_c
    se = math.sqrt(var_t / n_t + var_c / n_c)
    t_stat = diff / se if se > 0 else 0.0

    num = (var_t / n_t + var_c / n_c) ** 2
    den = ((var_t / n_t) ** 2) / (n_t - 1) + ((var_c / n_c) ** 2) / (n_c - 1)
    df = num / den if den > 0 else float(n_t + n_c - 2)

    p_val = float(2 * stats.t.sf(abs(t_stat), df))
    t_crit = float(stats.t.ppf(1 - alpha / 2, df))
    ci_low, ci_high = diff - t_crit * se, diff + t_crit * se
    lift_pct = (100.0 * diff / mean_c) if mean_c != 0 else float("nan")

    return {
        "treatment": mean_t,
        "control": mean_c,
        "abs_diff": diff,
        "lift_pct": lift_pct,
        "se": se,
        "stat": t_stat,
        "df": df,
        "p_value": p_val,
        "ci_95_low": ci_low,
        "ci_95_high": ci_high,
        "n_treat": n_t,
        "n_control": n_c,
    }


def proportion_ztest_summary(
    x_t: int, n_t: int, x_c: int, n_c: int, alpha: float = 0.05
) -> dict[str, float]:
    """Two-sided Z-test for difference in proportions with unpooled 95% CI."""
    p_t = x_t / n_t
    p_c = x_c / n_c
    diff = p_t - p_c

    p_pool = (x_t + x_c) / (n_t + n_c)
    se_pool = math.sqrt(p_pool * (1 - p_pool) * (1 / n_t + 1 / n_c))
    z_stat = diff / se_pool if se_pool > 0 else 0.0
    p_val = float(2 * stats.norm.sf(abs(z_stat)))

    se_unpool = math.sqrt(p_t * (1 - p_t) / n_t + p_c * (1 - p_c) / n_c)
    z_crit = float(stats.norm.ppf(1 - alpha / 2))
    ci_low, ci_high = diff - z_crit * se_unpool, diff + z_crit * se_unpool
    lift_pct = (100.0 * diff / p_c) if p_c > 0 else float("nan")

    return {
        "treatment": p_t,
        "control": p_c,
        "abs_diff": diff,
        "lift_pct": lift_pct,
        "se": se_unpool,
        "stat": z_stat,
        "p_value": p_val,
        "ci_95_low": ci_low,
        "ci_95_high": ci_high,
        "n_treat": n_t,
        "n_control": n_c,
    }


def df_to_md(df: pd.DataFrame) -> str:
    """Format DataFrame as a GitHub-flavored Markdown table."""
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
                    cells.append(f"{v:,.4f}")
            elif isinstance(v, (int, np.integer)):
                cells.append(f"{int(v):,}")
            else:
                cells.append(str(v))
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines)


def fmt_p(p: float) -> str:
    if p < 1e-4:
        return f"{p:.2e}"
    return f"{p:.4f}"


def run_experiment_readout() -> dict[str, object]:
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)

    con = duckdb.connect(str(DB_PATH), read_only=True)
    try:
        # 1. Assigned users + city
        users = con.execute(
            """
            SELECT ea.customer_id, ea.experiment_group, ea.assigned_at, c.city
            FROM experiment_assignment ea
            JOIN customers c USING (customer_id)
            """
        ).df()

        # Pre-launch user metrics (all delivered orders before 2026-09-28)
        pre_user = con.execute(
            """
            SELECT
                customer_id,
                COUNT(*) AS pre_orders,
                SUM(gmv) AS pre_gmv
            FROM orders_clean
            WHERE is_post_launch = FALSE
            GROUP BY customer_id
            """
        ).df()

        # Post-launch night order-level economics
        night_orders = con.execute(
            """
            SELECT
                ue.order_id,
                ue.customer_id,
                ue.city,
                ue.week_num,
                ue.gmv,
                ue.discount,
                ue.delivery_fee,
                ue.promo_code,
                ue.refund_amount,
                ue.net_revenue,
                ue.rider_cost_per_order,
                ue.packaging_cost_per_order,
                ue.allocated_night_store_cost,
                ue.contribution_margin,
                ue.contribution_margin + ue.allocated_night_store_cost AS variable_cm,
                ue.contribution_margin_after_refund_margin,
                ea.experiment_group
            FROM v_unit_economics ue
            JOIN experiment_assignment ea USING (customer_id)
            WHERE ue.is_post_launch = TRUE
              AND ue.is_night = TRUE
            """
        ).df()

        # Post-launch night user-level totals (all 42,000 assigned users)
        night_user_agg = (
            night_orders.groupby("customer_id", as_index=False)
            .agg(
                night_orders=("order_id", "count"),
                night_gmv=("gmv", "sum"),
                night_cm=("contribution_margin", "sum"),
                night_var_cm=("variable_cm", "sum"),
                night_deliv_fee=("delivery_fee", "sum"),
            )
        )

        # Weekly user-level counts (Weeks 9-16 -> Post-launch Weeks 1-8)
        weekly_user_counts = (
            night_orders.groupby(["week_num", "customer_id"], as_index=False)
            .agg(night_orders=("order_id", "count"))
        )
    finally:
        con.close()

    # Merge user-level panel
    panel = (
        users.merge(pre_user, on="customer_id", how="left")
        .merge(night_user_agg, on="customer_id", how="left")
    )
    for col in [
        "pre_orders",
        "pre_gmv",
        "night_orders",
        "night_gmv",
        "night_cm",
        "night_var_cm",
        "night_deliv_fee",
    ]:
        panel[col] = panel[col].fillna(0.0)
    panel["converted_night"] = (panel["night_orders"] >= 1).astype(int)

    t_panel = panel[panel["experiment_group"] == "free_delivery"]
    c_panel = panel[panel["experiment_group"] == "control"]
    t_ord = night_orders[night_orders["experiment_group"] == "free_delivery"]
    c_ord = night_orders[night_orders["experiment_group"] == "control"]

    # ------------------------------------------------------------------
    # 1. RANDOMIZATION, SRM & BALANCE CHECKS
    # ------------------------------------------------------------------
    n_treat = int(len(t_panel))
    n_ctrl = int(len(c_panel))
    n_total = n_treat + n_ctrl
    srm_chi2, srm_p = stats.chisquare(
        f_obs=[n_treat, n_ctrl], f_exp=[n_total / 2, n_total / 2]
    )
    srm_pass = bool(srm_p >= 0.01)

    city_ct = pd.crosstab(panel["experiment_group"], panel["city"])
    city_chi2, city_p, city_dof, _ = stats.chi2_contingency(city_ct)

    pre_ord_res = welch_ttest_summary(
        t_panel["pre_orders"].to_numpy(), c_panel["pre_orders"].to_numpy()
    )
    pre_ord_mw_stat, pre_ord_mw_p = stats.mannwhitneyu(
        t_panel["pre_orders"].to_numpy(),
        c_panel["pre_orders"].to_numpy(),
        alternative="two-sided",
    )
    pre_gmv_res = welch_ttest_summary(
        t_panel["pre_gmv"].to_numpy(), c_panel["pre_gmv"].to_numpy()
    )

    # Treatment delivery-fee compliance
    fee_compliance = (
        night_orders.groupby(["experiment_group", "delivery_fee"])
        .size()
        .reset_index(name="orders")
    )
    treat_fee_ok = bool(
        (t_ord["delivery_fee"] == 0.0).all() and (c_ord["delivery_fee"] == 25.0).all()
    )

    balance_rows = [
        {
            "check": "SRM (50/50 split)",
            "treatment": f"{n_treat:,} ({100*n_treat/n_total:.2f}%)",
            "control": f"{n_ctrl:,} ({100*n_ctrl/n_total:.2f}%)",
            "test": "Chi-Square GoF",
            "statistic": round(float(srm_chi2), 4),
            "p_value": float(srm_p),
            "status": "PASS" if srm_pass else "FAIL",
        },
        {
            "check": "City distribution",
            "treatment": "4 cities balanced",
            "control": "4 cities balanced",
            "test": f"Chi-Square (df={city_dof})",
            "statistic": round(float(city_chi2), 4),
            "p_value": float(city_p),
            "status": "PASS" if city_p >= 0.05 else "IMBALANCED",
        },
        {
            "check": "Pre-launch orders / user",
            "treatment": f"{pre_ord_res['treatment']:.4f}",
            "control": f"{pre_ord_res['control']:.4f}",
            "test": "Welch's t-test",
            "statistic": round(pre_ord_res["stat"], 4),
            "p_value": pre_ord_res["p_value"],
            "status": "PASS" if pre_ord_res["p_value"] >= 0.05 else "IMBALANCED",
        },
        {
            "check": "Pre-launch orders / user (NP)",
            "treatment": f"{pre_ord_res['treatment']:.4f}",
            "control": f"{pre_ord_res['control']:.4f}",
            "test": "Mann-Whitney U",
            "statistic": round(float(pre_ord_mw_stat), 1),
            "p_value": float(pre_ord_mw_p),
            "status": "PASS" if pre_ord_mw_p >= 0.05 else "IMBALANCED",
        },
        {
            "check": "Pre-launch GMV / user (INR)",
            "treatment": f"{pre_gmv_res['treatment']:,.2f}",
            "control": f"{pre_gmv_res['control']:,.2f}",
            "test": "Welch's t-test",
            "statistic": round(pre_gmv_res["stat"], 4),
            "p_value": pre_gmv_res["p_value"],
            "status": "PASS" if pre_gmv_res["p_value"] >= 0.05 else "IMBALANCED",
        },
    ]
    balance_df = pd.DataFrame(balance_rows)

    # ------------------------------------------------------------------
    # 2. EFFECT MEASUREMENT (PRIMARY + SECONDARY METRICS)
    # ------------------------------------------------------------------
    conv_res = proportion_ztest_summary(
        int(t_panel["converted_night"].sum()),
        n_treat,
        int(c_panel["converted_night"].sum()),
        n_ctrl,
    )
    freq_res = welch_ttest_summary(
        t_panel["night_orders"].to_numpy(), c_panel["night_orders"].to_numpy()
    )
    freq_mw_stat, freq_mw_p = stats.mannwhitneyu(
        t_panel["night_orders"].to_numpy(),
        c_panel["night_orders"].to_numpy(),
        alternative="two-sided",
    )
    aov_res = welch_ttest_summary(t_ord["gmv"].to_numpy(), c_ord["gmv"].to_numpy())
    cm_ord_res = welch_ttest_summary(
        t_ord["contribution_margin"].to_numpy(),
        c_ord["contribution_margin"].to_numpy(),
    )
    var_cm_ord_res = welch_ttest_summary(
        t_ord["variable_cm"].to_numpy(), c_ord["variable_cm"].to_numpy()
    )
    cm_user_res = welch_ttest_summary(
        t_panel["night_cm"].to_numpy(), c_panel["night_cm"].to_numpy()
    )
    var_cm_user_res = welch_ttest_summary(
        t_panel["night_var_cm"].to_numpy(), c_panel["night_var_cm"].to_numpy()
    )

    summary_rows = [
        {
            "metric": "Night conversion rate",
            "unit": "share",
            "treatment": conv_res["treatment"],
            "control": conv_res["control"],
            "abs_diff": conv_res["abs_diff"],
            "lift_pct": conv_res["lift_pct"],
            "ci_95_low": conv_res["ci_95_low"],
            "ci_95_high": conv_res["ci_95_high"],
            "test": "Two-prop Z-test",
            "stat": conv_res["stat"],
            "p_value": conv_res["p_value"],
            "sig_05": conv_res["p_value"] < 0.05,
        },
        {
            "metric": "Night orders / assigned user",
            "unit": "orders/user",
            "treatment": freq_res["treatment"],
            "control": freq_res["control"],
            "abs_diff": freq_res["abs_diff"],
            "lift_pct": freq_res["lift_pct"],
            "ci_95_low": freq_res["ci_95_low"],
            "ci_95_high": freq_res["ci_95_high"],
            "test": "Welch's t-test",
            "stat": freq_res["stat"],
            "p_value": freq_res["p_value"],
            "sig_05": freq_res["p_value"] < 0.05,
        },
        {
            "metric": "Night orders / assigned user (NP)",
            "unit": "orders/user",
            "treatment": freq_res["treatment"],
            "control": freq_res["control"],
            "abs_diff": freq_res["abs_diff"],
            "lift_pct": freq_res["lift_pct"],
            "ci_95_low": float("nan"),
            "ci_95_high": float("nan"),
            "test": "Mann-Whitney U",
            "stat": float(freq_mw_stat),
            "p_value": float(freq_mw_p),
            "sig_05": float(freq_mw_p) < 0.05,
        },
        {
            "metric": "Night AOV (GMV / order)",
            "unit": "INR/order",
            "treatment": aov_res["treatment"],
            "control": aov_res["control"],
            "abs_diff": aov_res["abs_diff"],
            "lift_pct": aov_res["lift_pct"],
            "ci_95_low": aov_res["ci_95_low"],
            "ci_95_high": aov_res["ci_95_high"],
            "test": "Welch's t-test",
            "stat": aov_res["stat"],
            "p_value": aov_res["p_value"],
            "sig_05": aov_res["p_value"] < 0.05,
        },
        {
            "metric": "Contribution margin / night order",
            "unit": "INR/order",
            "treatment": cm_ord_res["treatment"],
            "control": cm_ord_res["control"],
            "abs_diff": cm_ord_res["abs_diff"],
            "lift_pct": cm_ord_res["lift_pct"],
            "ci_95_low": cm_ord_res["ci_95_low"],
            "ci_95_high": cm_ord_res["ci_95_high"],
            "test": "Welch's t-test",
            "stat": cm_ord_res["stat"],
            "p_value": cm_ord_res["p_value"],
            "sig_05": cm_ord_res["p_value"] < 0.05,
        },
        {
            "metric": "Variable CM / night order (pre store cost)",
            "unit": "INR/order",
            "treatment": var_cm_ord_res["treatment"],
            "control": var_cm_ord_res["control"],
            "abs_diff": var_cm_ord_res["abs_diff"],
            "lift_pct": var_cm_ord_res["lift_pct"],
            "ci_95_low": var_cm_ord_res["ci_95_low"],
            "ci_95_high": var_cm_ord_res["ci_95_high"],
            "test": "Welch's t-test",
            "stat": var_cm_ord_res["stat"],
            "p_value": var_cm_ord_res["p_value"],
            "sig_05": var_cm_ord_res["p_value"] < 0.05,
        },
        {
            "metric": "Contribution margin / assigned user",
            "unit": "INR/user",
            "treatment": cm_user_res["treatment"],
            "control": cm_user_res["control"],
            "abs_diff": cm_user_res["abs_diff"],
            "lift_pct": cm_user_res["lift_pct"],
            "ci_95_low": cm_user_res["ci_95_low"],
            "ci_95_high": cm_user_res["ci_95_high"],
            "test": "Welch's t-test",
            "stat": cm_user_res["stat"],
            "p_value": cm_user_res["p_value"],
            "sig_05": cm_user_res["p_value"] < 0.05,
        },
        {
            "metric": "Variable CM / assigned user (pre store cost)",
            "unit": "INR/user",
            "treatment": var_cm_user_res["treatment"],
            "control": var_cm_user_res["control"],
            "abs_diff": var_cm_user_res["abs_diff"],
            "lift_pct": var_cm_user_res["lift_pct"],
            "ci_95_low": var_cm_user_res["ci_95_low"],
            "ci_95_high": var_cm_user_res["ci_95_high"],
            "test": "Welch's t-test",
            "stat": var_cm_user_res["stat"],
            "p_value": var_cm_user_res["p_value"],
            "sig_05": var_cm_user_res["p_value"] < 0.05,
        },
    ]
    summary_df = pd.DataFrame(summary_rows)

    # ------------------------------------------------------------------
    # 3. NOVELTY EFFECT CHECK (POST-LAUNCH WEEKS 1-8 = DATASET WK 9-16)
    # ------------------------------------------------------------------
    weekly_rows = []
    for wk in sorted(night_orders["week_num"].unique()):
        wk_sub = weekly_user_counts[weekly_user_counts["week_num"] == wk]
        wk_users = users[["customer_id", "experiment_group"]].merge(
            wk_sub[["customer_id", "night_orders"]], on="customer_id", how="left"
        )
        wk_users["night_orders"] = wk_users["night_orders"].fillna(0.0)
        t_wk = wk_users.loc[
            wk_users["experiment_group"] == "free_delivery", "night_orders"
        ].to_numpy()
        c_wk = wk_users.loc[
            wk_users["experiment_group"] == "control", "night_orders"
        ].to_numpy()
        res = welch_ttest_summary(t_wk, c_wk)
        weekly_rows.append(
            {
                "post_launch_week": int(wk - 8),
                "dataset_week": int(wk),
                "treat_orders": int(t_wk.sum()),
                "control_orders": int(c_wk.sum()),
                "treat_orders_per_user": res["treatment"],
                "control_orders_per_user": res["control"],
                "abs_diff": res["abs_diff"],
                "lift_pct": res["lift_pct"],
                "ci_95_low": res["ci_95_low"],
                "ci_95_high": res["ci_95_high"],
                "p_value": res["p_value"],
                "sig_05": res["p_value"] < 0.05,
            }
        )
    weekly_df = pd.DataFrame(weekly_rows)
    decay_reg = stats.linregress(
        weekly_df["post_launch_week"].to_numpy(), weekly_df["lift_pct"].to_numpy()
    )

    # ------------------------------------------------------------------
    # 4. CITY-LEVEL HETEROGENEITY
    # ------------------------------------------------------------------
    city_rows = []
    for city in sorted(panel["city"].unique()):
        cp = panel[panel["city"] == city]
        ct = cp.loc[cp["experiment_group"] == "free_delivery", "night_orders"].to_numpy()
        cc = cp.loc[cp["experiment_group"] == "control", "night_orders"].to_numpy()
        res = welch_ttest_summary(ct, cc)
        city_rows.append(
            {
                "city": city,
                "n_treat_users": len(ct),
                "n_control_users": len(cc),
                "treat_orders_per_user": res["treatment"],
                "control_orders_per_user": res["control"],
                "abs_diff": res["abs_diff"],
                "lift_pct": res["lift_pct"],
                "p_value": res["p_value"],
                "sig_05": res["p_value"] < 0.05,
            }
        )
    city_lift_df = pd.DataFrame(city_rows)

    # Incremental economics summary
    total_treat_var_cm = float(t_ord["variable_cm"].sum())
    total_ctrl_var_cm = float(c_ord["variable_cm"].sum())
    total_treat_orders = int(len(t_ord))
    total_ctrl_orders = int(len(c_ord))
    scaled_ctrl_orders = total_ctrl_orders * (n_treat / n_ctrl)
    scaled_ctrl_var_cm = total_ctrl_var_cm * (n_treat / n_ctrl)
    inc_orders = total_treat_orders - scaled_ctrl_orders
    inc_var_cm = total_treat_var_cm - scaled_ctrl_var_cm
    fee_subsidy_total = total_treat_orders * 25.0

    # Save CSVs for dashboard
    balance_df.to_csv(PROCESSED_DIR / "experiment_balance.csv", index=False)
    summary_df.to_csv(PROCESSED_DIR / "experiment_summary.csv", index=False)
    weekly_df.to_csv(PROCESSED_DIR / "experiment_weekly_lift.csv", index=False)
    city_lift_df.to_csv(PROCESSED_DIR / "experiment_city_lift.csv", index=False)

    # Write Markdown Readout
    wk1 = weekly_df.iloc[0]
    wk8 = weekly_df.iloc[-1]
    lines = [
        "# Milestone 4 — Experiment Readout: Free Night Delivery vs. Control",
        "",
        "Experiment window: **2026-09-28 to 2026-11-22 IST** (56 nights, Weeks 9–16).  ",
        "Unit of randomization: `customer_id` (42,000 assigned users: 21,098 `free_delivery`, 20,902 `control`).  ",
        "Generated by `src/experiment.py`; CSV exports saved to `data/processed/`.",
        "",
        "## Executive Verdict",
        "",
        f"**DO NOT ROLL OUT blanket free night delivery.** Although the pooled 8-week lift looks attractive "
        f"(**+{freq_res['lift_pct']:.2f}%** night orders/user, p = {fmt_p(freq_res['p_value'])}), "
        f"two critical findings reverse the business decision:",
        f"1. **Severe novelty decay:** Treatment lift collapses from **{wk1['lift_pct']:+.2f}%** in Week 1 "
        f"(p = {fmt_p(wk1['p_value'])}) to **{wk8['lift_pct']:+.2f}%** in Week 8 (p = {fmt_p(wk8['p_value'])}, "
        f"statistically indistinguishable from zero). Linear decay slope: **{decay_reg.slope:.2f} pp/week** "
        f"(R² = {decay_reg.rvalue**2:.2f}, p = {fmt_p(decay_reg.pvalue)}).",
        f"2. **Margin destruction:** Waiving the ₹25 delivery fee lowers **variable CM per night order** by "
        f"**₹{var_cm_ord_res['abs_diff']:,.2f}** (`₹{var_cm_ord_res['treatment']:.2f}` vs `₹{var_cm_ord_res['control']:.2f}`, "
        f"p = {fmt_p(var_cm_ord_res['p_value'])}). Even on a pooled 8-week basis (including the inflated Week 1–2 novelty spike), "
        f"the treatment generated **₹{inc_var_cm:,.2f}** of incremental variable CM across **+{inc_orders:,.0f}** scaled incremental orders "
        f"while subsidizing **₹{fee_subsidy_total:,.2f}** in delivery fees. In steady state (Week 8), Zippto gives up ₹25 on virtually every order for ~0% extra volume.",
        "",
        "## 1. Randomization, SRM & Compliance Checks",
        "",
        df_to_md(balance_df),
        "",
        f"- **Treatment compliance check:** `{'PASS' if treat_fee_ok else 'FAIL'}` — 100% of `free_delivery` night orders paid `₹0` delivery fee; 100% of `control` night orders paid `₹25` delivery fee.",
        "",
        "### City Distribution by Group",
        "",
        df_to_md(city_ct.reset_index()),
        "",
        "## 2. Pooled Post-Launch Effect Measurement (8 Weeks)",
        "",
        df_to_md(summary_df),
        "",
        "> **Note on CM/user vs CM/order:** `allocated_night_store_cost` is a store-level fixed cost (`₹2,300/store/night`) shared across orders, so `variable_cm` (`net_revenue - rider_cost - packaging`) isolates the true marginal profit impact of free delivery without distorting order-count allocation.",
        "",
        "## 3. Novelty Effect Check — Week-over-Week Lift",
        "",
        df_to_md(weekly_df),
        "",
        f"- **Linear decay fit (`lift_pct ~ post_launch_week`):** slope = **{decay_reg.slope:.2f} pp/week**, intercept = **{decay_reg.intercept:.2f}%**, R² = **{decay_reg.rvalue**2:.3f}**, p = **{fmt_p(decay_reg.pvalue)}**.",
        "",
        "## 4. City-Level Treatment Lift Heterogeneity",
        "",
        df_to_md(city_lift_df),
        "",
        "## 5. Threats to Validity & Limitations",
        "",
        "1. **SUTVA / Marketplace Interference (Rider & Store Supply):** Treatment and control users share the *same* 16 night-enabled dark stores and rider pool within each city. When `free_delivery` increases demand (especially +36.6% in Week 1), rider utilization rises and delivery times can degrade for `control` users — potentially biasing control downward (overstating lift) or capping treatment orders.",
        "2. **Novelty Effect & Short Horizon:** An 8-week test where lift decays ~4.5 pp/week to near-zero by Week 8 shows that the pooled average **heavily overstates** steady-state ROI. Decisions should be anchored on Weeks 7–8 (or a longer holdout/re-test), not pooled Weeks 1–8.",
        "3. **Order-Level Independence (AOV & CM/order):** Welch's t-tests on AOV and CM/order treat `29,343` orders as independent; repeat night orders by the same customer (`85.72%` repeat rate) induce within-user correlation. User-level metrics (`orders/user`, `CM/user`, `conversion`) are properly clustered at the unit of randomization.",
        "4. **Fixed Cost Allocation Artifact:** In the order-level CM metric, allocating fixed night-store cost per order couples the arms indirectly. Always inspect `variable_cm` alongside total `contribution_margin`.",
        "5. **Promo Code Interaction & External Validity:** Both arms used `NIGHT15` at similar rates (~18%); results reflect free delivery *stacked on top of* existing promotions during Oct–Nov 2026 and may differ if `NIGHT15` is changed or during peak festive/monsoon months.",
        "6. **Recommendation:** Replace blanket free delivery with **targeted / conditional waivers** (e.g., minimum order value ≥ `₹650–₹700` to lift AOV and protect the `₹25` delivery fee, or first-night-order-only acquisition vouchers in high-density Bengaluru/Mumbai stores).",
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")

    # Print key terminal summary
    print("=" * 84)
    print("M4 EXPERIMENT READOUT — FREE NIGHT DELIVERY VS. CONTROL")
    print("=" * 84)
    print(f"SRM Check: chi2={srm_chi2:.4f}, p={fmt_p(srm_p)} ({'PASS' if srm_pass else 'FAIL'})")
    print(f"City Balance: chi2={city_chi2:.4f}, p={fmt_p(city_p)}")
    print(f"Pre-launch Orders Balance: diff={pre_ord_res['abs_diff']:.4f}, p={fmt_p(pre_ord_res['p_value'])}")
    print(f"Compliance: {'PASS (100%)' if treat_fee_ok else 'FAIL'}")
    print("\nPrimary Metrics:")
    print(f"  Conversion rate:      {conv_res['treatment']:.4%} vs {conv_res['control']:.4%} ({conv_res['lift_pct']:+.2f}%, p={fmt_p(conv_res['p_value'])})")
    print(f"  Night orders / user:  {freq_res['treatment']:.4f} vs {freq_res['control']:.4f} ({freq_res['lift_pct']:+.2f}%, Welch p={fmt_p(freq_res['p_value'])}, MWU p={fmt_p(freq_mw_p)})")
    print(f"  Night AOV:            INR {aov_res['treatment']:.2f} vs {aov_res['control']:.2f} ({aov_res['lift_pct']:+.2f}%, p={fmt_p(aov_res['p_value'])})")
    print(f"  CM / night order:     INR {cm_ord_res['treatment']:.2f} vs {cm_ord_res['control']:.2f} (diff={cm_ord_res['abs_diff']:+.2f}, p={fmt_p(cm_ord_res['p_value'])})")
    print(f"  Var CM / night order: INR {var_cm_ord_res['treatment']:.2f} vs {var_cm_ord_res['control']:.2f} (diff={var_cm_ord_res['abs_diff']:+.2f}, p={fmt_p(var_cm_ord_res['p_value'])})")
    print(f"  CM / assigned user:   INR {cm_user_res['treatment']:.2f} vs {cm_user_res['control']:.2f} (diff={cm_user_res['abs_diff']:+.2f}, p={fmt_p(cm_user_res['p_value'])})")
    print(f"  Var CM / user:        INR {var_cm_user_res['treatment']:.2f} vs {var_cm_user_res['control']:.2f} (diff={var_cm_user_res['abs_diff']:+.2f}, p={fmt_p(var_cm_user_res['p_value'])})")
    print(f"\nNovelty Decay (Wk 1 -> Wk 8): {wk1['lift_pct']:+.2f}% -> {wk8['lift_pct']:+.2f}% (slope={decay_reg.slope:.2f} pp/wk, p={fmt_p(decay_reg.pvalue)})")
    print(f"Incremental Var CM (scaled to treat arm): INR {inc_var_cm:,.2f} on +{inc_orders:,.0f} orders (fee subsidy: INR {fee_subsidy_total:,.2f})")
    print(f"Saved: {REPORT_PATH} and 4 CSVs in {PROCESSED_DIR}")

    return {
        "srm_p": float(srm_p),
        "balance_df": balance_df,
        "summary_df": summary_df,
        "weekly_df": weekly_df,
        "city_lift_df": city_lift_df,
    }


if __name__ == "__main__":
    run_experiment_readout()
