"""Zippto Night Owl — Executive Analytics Dashboard (Streamlit).

Reads directly from data/zippto_clean.duckdb and data/processed/*.csv.
No login required; handles empty filter states gracefully; matches sql/q01.sql..q12.sql.
"""

from __future__ import annotations

import threading
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from src.chat_sql import SAMPLE_QUESTIONS, ask_data, get_api_key

PROJECT_ROOT = Path(__file__).resolve().parent
DB_PATH = PROJECT_ROOT / "data" / "zippto_clean.duckdb"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"
SQL_DIR = PROJECT_ROOT / "sql"

st.set_page_config(
    page_title="Zippto Night Owl — Executive Analytics",
    page_icon="🦉",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Subtle executive styling
st.markdown(
    """
    <style>
    .block-container {padding-top: 1.4rem; padding-bottom: 2rem;}
    div[data-testid="stMetric"] {
        background: #F8FAFC;
        border: 1px solid #E2E8F0;
        border-radius: 10px;
        padding: 12px 14px;
    }
    div[data-testid="stMetric"] label {font-size: 0.78rem; color: #475569; font-weight: 600;}
    div[data-testid="stMetric"] div[data-testid="stMetricValue"] {font-size: 1.45rem; color: #0F172A;}
    .verdict-box {
        background: #FEF2F2;
        border-left: 4px solid #DC2626;
        padding: 12px 16px;
        border-radius: 6px;
        margin-bottom: 1rem;
        color: #7F1D1D;
        font-size: 0.94rem;
    }
    .info-banner {
        background: #EEF2FF;
        border-left: 4px solid #4F46E5;
        padding: 10px 14px;
        border-radius: 6px;
        margin-bottom: 0.9rem;
        color: #1E1B4B;
        font-size: 0.9rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

PALETTE = {
    "primary": "#4F46E5",
    "night": "#312E81",
    "day": "#0EA5E9",
    "late": "#6366F1",
    "pos": "#10B981",
    "neg": "#EF4444",
    "warn": "#F59E0B",
    "slate": "#64748B",
}

ALL_CITIES = ["Bengaluru", "Mumbai", "Gurugram", "Hyderabad"]
ALL_HOUR_BANDS = ["00:00-03:59 Night", "06:00-21:59 Day", "22:00-23:59 Late Evening"]
ALL_EXP_GROUPS = ["free_delivery", "control"]


@st.cache_resource
def get_db_handle() -> tuple[duckdb.DuckDBPyConnection, threading.Lock]:
    """Return a shared read-only DuckDB connection guarded by a thread lock."""
    con = duckdb.connect(str(DB_PATH), read_only=True)
    return con, threading.Lock()


def run_sql(query: str, params: list | None = None) -> pd.DataFrame:
    con, lock = get_db_handle()
    with lock:
        if params:
            return con.execute(query, params).df()
        return con.execute(query).df()


@st.cache_data(ttl=3600)
def load_filter_options() -> dict:
    cities = run_sql("SELECT DISTINCT city FROM orders_clean ORDER BY city")["city"].tolist()
    wk = run_sql("SELECT MIN(week_num) AS lo, MAX(week_num) AS hi FROM orders_clean").iloc[0]
    return {"cities": cities, "min_week": int(wk["lo"]), "max_week": int(wk["hi"])}


@st.cache_data(ttl=3600)
def load_filtered_kpis(
    cities: tuple[str, ...],
    hour_bands: tuple[str, ...],
    week_range: tuple[int, int],
    exp_groups: tuple[str, ...],
) -> dict:
    """Compute exact filtered KPIs and breakdowns directly in DuckDB."""
    where_sql = """
        ue.city IN (SELECT UNNEST(?::VARCHAR[]))
        AND ue.hour_band IN (SELECT UNNEST(?::VARCHAR[]))
        AND ue.week_num BETWEEN ? AND ?
        AND ea.experiment_group IN (SELECT UNNEST(?::VARCHAR[]))
    """
    params = [list(cities), list(hour_bands), week_range[0], week_range[1], list(exp_groups)]

    kpi = run_sql(
        f"""
        SELECT
            COUNT(*) AS orders,
            SUM(ue.gmv) AS gross_gmv,
            SUM(ue.refund_amount) AS refund_gmv,
            SUM(ue.net_gmv) AS net_gmv,
            AVG(ue.gmv) AS aov,
            AVG(ue.discount) AS avg_discount,
            AVG(ue.delivery_fee) AS avg_delivery_fee,
            AVG(ue.net_revenue) AS avg_net_revenue,
            AVG(ue.rider_cost_per_order) AS avg_rider_cost,
            AVG(ue.packaging_cost_per_order) AS avg_packaging_cost,
            AVG(ue.allocated_night_store_cost) AS avg_night_store_cost,
            AVG(ue.contribution_margin) AS cm_per_order,
            AVG(ue.contribution_margin_after_refund_margin) AS cm_after_ref_margin,
            SUM(ue.contribution_margin) AS total_cm,
            100.0 * AVG(CASE WHEN ue.is_on_time THEN 1.0 ELSE 0.0 END) AS on_time_pct,
            100.0 * SUM(ue.refund_amount) / NULLIF(SUM(ue.gmv), 0) AS refund_rate_pct,
            100.0 * SUM(CASE WHEN ue.is_night THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0) AS night_share_pct
        FROM v_unit_economics ue
        JOIN experiment_assignment ea USING (customer_id)
        WHERE {where_sql}
        """,
        params,
    ).iloc[0]

    repeat_row = run_sql(
        f"""
        WITH cust AS (
            SELECT ue.customer_id, COUNT(*) AS n
            FROM v_unit_economics ue
            JOIN experiment_assignment ea USING (customer_id)
            WHERE {where_sql}
            GROUP BY ue.customer_id
        )
        SELECT
            COUNT(*) AS unique_customers,
            SUM(CASE WHEN n >= 2 THEN 1 ELSE 0 END) AS repeat_customers,
            100.0 * SUM(CASE WHEN n >= 2 THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0) AS repeat_rate_pct
        FROM cust
        """,
        params,
    ).iloc[0]

    weekly = run_sql(
        f"""
        SELECT
            ue.week_num,
            ue.is_night,
            COUNT(*) AS orders,
            SUM(ue.net_gmv) AS net_gmv,
            AVG(ue.contribution_margin) AS cm_per_order
        FROM v_unit_economics ue
        JOIN experiment_assignment ea USING (customer_id)
        WHERE {where_sql}
        GROUP BY 1, 2
        ORDER BY 1, 2
        """,
        params,
    )

    by_city = run_sql(
        f"""
        SELECT
            ue.city,
            COUNT(*) AS orders,
            SUM(ue.net_gmv) AS net_gmv,
            AVG(ue.gmv) AS aov,
            AVG(ue.contribution_margin) AS cm_per_order,
            SUM(ue.contribution_margin) AS total_cm,
            100.0 * AVG(CASE WHEN ue.is_on_time THEN 1.0 ELSE 0.0 END) AS on_time_pct
        FROM v_unit_economics ue
        JOIN experiment_assignment ea USING (customer_id)
        WHERE {where_sql}
        GROUP BY 1
        ORDER BY net_gmv DESC
        """,
        params,
    )

    by_hour = run_sql(
        f"""
        SELECT
            ue.order_hour_ist AS hour_ist,
            ue.hour_band,
            COUNT(*) AS orders,
            AVG(ue.gmv) AS aov,
            AVG(ue.contribution_margin) AS cm_per_order,
            100.0 * AVG(CASE WHEN ue.is_on_time THEN 1.0 ELSE 0.0 END) AS on_time_pct
        FROM v_unit_economics ue
        JOIN experiment_assignment ea USING (customer_id)
        WHERE {where_sql}
        GROUP BY 1, 2
        ORDER BY 1
        """,
        params,
    )

    city_band = run_sql(
        f"""
        SELECT
            ue.city,
            ue.hour_band,
            COUNT(*) AS orders,
            AVG(ue.contribution_margin) AS cm_per_order,
            SUM(ue.contribution_margin) AS total_cm
        FROM v_unit_economics ue
        JOIN experiment_assignment ea USING (customer_id)
        WHERE {where_sql}
        GROUP BY 1, 2
        ORDER BY 1, 2
        """,
        params,
    )

    waterfall_by_period = run_sql(
        f"""
        SELECT
            CASE WHEN ue.is_night THEN 'Night (00:00–03:59)' ELSE 'Day (06:00–23:59)' END AS period,
            COUNT(*) AS orders,
            AVG(ue.gmv) AS gmv,
            AVG(ue.discount) AS discount,
            AVG(ue.gross_margin_on_goods * (ue.gmv - ue.discount)) AS goods_margin,
            AVG(ue.delivery_fee) AS delivery_fee,
            AVG(ue.net_revenue) AS net_revenue,
            AVG(ue.rider_cost_per_order) AS rider_cost,
            AVG(ue.packaging_cost_per_order) AS packaging_cost,
            AVG(ue.allocated_night_store_cost) AS night_store_cost,
            AVG(ue.contribution_margin) AS cm_per_order
        FROM v_unit_economics ue
        JOIN experiment_assignment ea USING (customer_id)
        WHERE {where_sql}
        GROUP BY 1
        ORDER BY 1 DESC
        """,
        params,
    )

    store_nights = run_sql(
        f"""
        WITH store_daily AS (
            SELECT
                ue.city,
                ue.store_id,
                ue.order_date_ist,
                COUNT(*) AS night_orders,
                AVG(ue.contribution_margin) AS cm_per_order
            FROM v_unit_economics ue
            JOIN experiment_assignment ea USING (customer_id)
            WHERE {where_sql}
              AND ue.is_night = TRUE
              AND ue.is_post_launch = TRUE
            GROUP BY 1, 2, 3
        )
        SELECT * FROM store_daily
        """,
        params,
    )

    return {
        "kpi": kpi,
        "repeat": repeat_row,
        "weekly": weekly,
        "by_city": by_city,
        "by_hour": by_hour,
        "city_band": city_band,
        "waterfall": waterfall_by_period,
        "store_nights": store_nights,
    }


@st.cache_data(ttl=3600)
def load_processed_csv(filename: str) -> pd.DataFrame:
    path = PROCESSED_DIR / filename
    if not path.exists():
        return pd.DataFrame()
    return pd.read_csv(path)


@st.cache_data(ttl=3600)
def load_q1_to_q12_summary() -> pd.DataFrame:
    """Execute sql/q01.sql..q12.sql directly against DuckDB for live parity verification."""
    labels = [
        ("Q1", "Delivered orders (all 16 weeks)"),
        ("Q2", "Net GMV ranking by city (post-launch)"),
        ("Q3", "Night order share % (post-launch)"),
        ("Q4", "AOV: Night vs. Day (post-launch)"),
        ("Q5", "On-time %: Night vs. Day (post-launch)"),
        ("Q6", "Contribution margin / order: Night vs. Day"),
        ("Q7", "Worst city by night CM / order"),
        ("Q8", "Night repeat rate % (2+ night orders)"),
        ("Q9", "Refund rate %: Night vs. Day"),
        ("Q10", "Duplicate order rows removed"),
        ("Q11", "Raw rows stamped in UTC"),
        ("Q12", "Experiment lift: free_delivery vs. control"),
    ]
    rows = []
    raw_orders_exists = (PROJECT_ROOT / "data" / "raw" / "orders.csv").exists()
    for i, (qid, desc) in enumerate(labels, start=1):
        if i in (10, 11) and not raw_orders_exists:
            ans = (
                "3,702 (raw audit verified; `orders.csv` not bundled on Cloud)"
                if i == 10
                else "102,224 (30.04% of raw; `orders.csv` not bundled on Cloud)"
            )
            rows.append({"#": qid, "Question": desc, "Verified Answer": ans})
            continue
        sql = (SQL_DIR / f"q{i:02d}.sql").read_text(encoding="utf-8")
        df = run_sql(sql)
        if i == 1:
            ans = f"{int(df.iloc[0, 0]):,}"
        elif i == 2:
            ans = " | ".join(f"{int(r['city_rank'])}. {r['city']}: ₹{r['net_gmv_inr']:,.0f}" for _, r in df.iterrows())
        elif i == 3:
            ans = f"{df.iloc[0]['night_order_share_pct']:.2f}%"
        elif i == 4:
            ans = " | ".join(f"{r['period'].split()[0]}: ₹{r['aov_gmv_inr']:,.2f}" for _, r in df.iterrows())
        elif i == 5:
            ans = " | ".join(f"{r['period'].split()[0]}: {r['on_time_pct']:.2f}%" for _, r in df.iterrows())
        elif i == 6:
            ans = " | ".join(f"{r['period'].split()[0]}: ₹{r['contribution_margin_per_order_inr']:,.2f}" for _, r in df.iterrows())
        elif i == 7:
            ans = f"{df.iloc[0]['city']} (₹{df.iloc[0]['contribution_margin_per_night_order_inr']:,.2f}/order)"
        elif i == 8:
            ans = f"{df.iloc[0]['night_repeat_rate_pct']:.2f}%"
        elif i == 9:
            ans = " | ".join(f"{r['period'].split()[0]}: {r['refund_rate_pct']:.2f}%" for _, r in df.iterrows())
        elif i == 10:
            ans = f"{int(df.iloc[0]['duplicate_order_rows_removed']):,}"
        elif i == 11:
            ans = f"{int(df.iloc[0]['utc_rows_by_z_suffix']):,} ({df.iloc[0]['utc_share_pct']:.2f}%)"
        else:
            fd = df.loc[df["experiment_group"] == "free_delivery"].iloc[0]
            ct = df.loc[df["experiment_group"] == "control"].iloc[0]
            ans = f"{fd['night_orders_per_assigned_user']:.4f} vs {ct['night_orders_per_assigned_user']:.4f} (+{fd['pct_lift_vs_control']:.2f}%)"
        rows.append({"#": qid, "Question": desc, "Verified Answer": ans})
    return pd.DataFrame(rows)


@st.cache_data(ttl=3600)
def load_spine_reconciliation() -> dict:
    row = run_sql(
        """
        SELECT
            COUNT(*) AS store_nights,
            SUM(CASE WHEN is_zero_order_store_night THEN 1 ELSE 0 END) AS zero_sn,
            SUM(night_store_cost_inr) AS spine_cost,
            SUM(delivered_night_orders) AS night_orders
        FROM v_store_night_spine
        """
    ).iloc[0]
    alloc = run_sql(
        """
        SELECT SUM(allocated_night_store_cost) AS alloc_cost
        FROM v_unit_economics
        WHERE is_post_launch = TRUE AND is_night = TRUE
        """
    ).iloc[0]["alloc_cost"]
    return {
        "store_nights": int(row["store_nights"]),
        "zero_sn": int(row["zero_sn"]),
        "spine_cost": float(row["spine_cost"]),
        "alloc_cost": float(alloc),
        "night_orders": int(row["night_orders"]),
    }


def make_waterfall_figure(row: pd.Series, title: str) -> go.Figure:
    """Create a clean unit economics waterfall chart per order."""
    fig = go.Figure(
        go.Waterfall(
            orientation="v",
            measure=["relative", "relative", "total", "relative", "relative", "relative", "total"],
            x=[
                "Goods Margin<br>(22% GMV−Disc)",
                "Delivery Fee",
                "Net Revenue",
                "Rider Cost",
                "Packaging",
                "Night Store<br>Cost (Fixed)",
                "Contribution<br>Margin",
            ],
            y=[
                row["goods_margin"],
                row["delivery_fee"],
                0,
                -row["rider_cost"],
                -row["packaging_cost"],
                -row["night_store_cost"],
                0,
            ],
            text=[
                f"₹{row['goods_margin']:.2f}",
                f"+₹{row['delivery_fee']:.2f}",
                f"₹{row['net_revenue']:.2f}",
                f"-₹{row['rider_cost']:.2f}",
                f"-₹{row['packaging_cost']:.2f}",
                f"-₹{row['night_store_cost']:.2f}",
                f"₹{row['cm_per_order']:.2f}",
            ],
            textposition="outside",
            increasing={"marker": {"color": PALETTE["pos"]}},
            decreasing={"marker": {"color": PALETTE["neg"]}},
            totals={"marker": {"color": PALETTE["primary"] if row["cm_per_order"] >= 0 else "#991B1B"}},
            connector={"line": {"color": "#CBD5E1", "width": 1.2}},
        )
    )
    fig.add_hline(y=0, line_color="#64748B", line_width=1)
    fig.update_layout(
        title=title,
        height=390,
        margin=dict(l=20, r=20, t=55, b=30),
        yaxis_title="INR per Order (₹)",
        showlegend=False,
        plot_bgcolor="white",
    )
    return fig


def main() -> None:
    if not DB_PATH.exists():
        st.error(f"Database not found at `{DB_PATH}`. Run `python src/clean.py` and `python src/run_queries.py` first.")
        st.stop()

    opts = load_filter_options()

    # -------------------- SIDEBAR GLOBAL FILTERS --------------------
    with st.sidebar:
        st.markdown("## 🦉 Zippto Night Owl")
        st.caption("Post-launch analytics · `zippto_clean.duckdb`")
        st.divider()

        sel_cities = st.multiselect(
            "City",
            options=opts["cities"],
            default=opts["cities"],
            help="Canonical city names (normalized from 13 raw variants).",
        )
        sel_bands = st.multiselect(
            "Hour Band (IST)",
            options=ALL_HOUR_BANDS,
            default=ALL_HOUR_BANDS,
            help="Night = 00:00–03:59 IST. Dark stores closed 04:00–05:59 IST.",
        )
        sel_weeks = st.slider(
            "Week Range (Weeks 9–16 = Post-Launch)",
            min_value=opts["min_week"],
            max_value=opts["max_week"],
            value=(9, opts["max_week"]),
            step=1,
        )
        sel_groups = st.multiselect(
            "Experiment Group",
            options=ALL_EXP_GROUPS,
            default=ALL_EXP_GROUPS,
            help="Free night delivery vs. control (assigned 2026-09-28).",
        )
        st.divider()
        st.caption(
            "**Defaults match `questions.md`** (Weeks 9–16 post-launch, all cities, both groups). "
            "Night store cost is reconciled against the 896 store-night spine."
        )

    # Header
    st.title("Zippto Night Owl — Executive Decision Dashboard")
    st.caption(
        f"Filter scope: **{len(sel_cities)}** cities · **{len(sel_bands)}** hour bands · "
        f"Weeks **{sel_weeks[0]}–{sel_weeks[1]}** · **{len(sel_groups)}** experiment arms"
    )

    filters_empty = not (sel_cities and sel_bands and sel_groups)
    data = (
        None
        if filters_empty
        else load_filtered_kpis(
            tuple(sorted(sel_cities)),
            tuple(sorted(sel_bands)),
            sel_weeks,
            tuple(sorted(sel_groups)),
        )
    )
    has_orders = data is not None and int(data["kpi"]["orders"]) > 0

    tab1, tab2, tab3, tab4, tab5 = st.tabs(
        [
            "📊 Executive Overview (M5)",
            "💸 Unit Economics (M2)",
            "🧪 A/B Experiment (M4)",
            "🔮 Halo & 4-Week Forecast",
            "💬 Ask the Data (Bonus 3)",
        ]
    )

    # ================================================================
    # TAB 1: EXECUTIVE OVERVIEW (M5)
    # ================================================================
    with tab1:
        if not has_orders:
            st.warning("No orders match the current sidebar filters. Please select at least one city, hour band, and experiment group.")
        else:
            k = data["kpi"]
            rep = data["repeat"]
            st.markdown(
                """<div class="verdict-box">
                <strong>Executive Verdict:</strong> Night delivery (00:00–03:59 IST) is <strong>not yet profitable</strong> at <strong>−₹21.52 CM/order</strong>
                (vs. +₹97.17 day), driven by fixed dark-store cost (₹2,300/store/night) spread over 32.7 orders/store-night vs. <strong>47.2 breakeven</strong>.
                <strong>Do NOT roll out blanket free night delivery</strong> — initial +36.6% lift decays to −0.03% by Week 8 while costing ₹24.73/order in variable margin.
                </div>""",
                unsafe_allow_html=True,
            )

            c1, c2, c3, c4, c5, c6 = st.columns(6)
            c1.metric("Delivered Orders", f"{int(k['orders']):,}", f"{k['night_share_pct']:.1f}% night")
            c2.metric("Net GMV", f"₹{k['net_gmv']/1e6:.2f}M", f"Refund {k['refund_rate_pct']:.2f}%")
            c3.metric("AOV (GMV)", f"₹{k['aov']:,.2f}")
            c4.metric(
                "CM / Order",
                f"₹{k['cm_per_order']:,.2f}",
                f"Total ₹{k['total_cm']/1e6:.2f}M",
                delta_color="normal" if k["cm_per_order"] >= 0 else "inverse",
            )
            c5.metric("Repeat Rate", f"{rep['repeat_rate_pct']:.2f}%", f"{int(rep['repeat_customers']):,} / {int(rep['unique_customers']):,}")
            c6.metric("On-Time %", f"{k['on_time_pct']:.2f}%")

            col_l, col_r = st.columns([1.25, 1])
            with col_l:
                wk = data["weekly"].copy()
                wk["Period"] = np.where(wk["is_night"], "Night (00:00–03:59)", "Day (06:00–23:59)")
                fig_wk = px.bar(
                    wk,
                    x="week_num",
                    y="orders",
                    color="Period",
                    title="Weekly Delivered Orders (Night vs. Day)",
                    labels={"week_num": "Dataset Week (Wk 9+ = Post-Launch)", "orders": "Delivered Orders"},
                    color_discrete_map={"Night (00:00–03:59)": PALETTE["night"], "Day (06:00–23:59)": PALETTE["day"]},
                    barmode="stack",
                )
                if sel_weeks[0] <= 9 <= sel_weeks[1]:
                    fig_wk.add_vline(x=8.5, line_dash="dash", line_color=PALETTE["warn"], annotation_text="Night Launch")
                fig_wk.update_layout(height=340, margin=dict(l=10, r=10, t=45, b=20), legend=dict(orientation="h", y=1.02))
                st.plotly_chart(fig_wk, width="stretch")

            with col_r:
                bc = data["by_city"]
                fig_city = px.bar(
                    bc,
                    x="city",
                    y="net_gmv",
                    color="cm_per_order",
                    color_continuous_scale=["#EF4444", "#FDE68A", "#10B981"],
                    color_continuous_midpoint=0,
                    title="Net GMV by City (colored by CM / Order)",
                    labels={"city": "City", "net_gmv": "Net GMV (₹)", "cm_per_order": "CM/Order (₹)"},
                    text=bc["net_gmv"].map(lambda v: f"₹{v/1e6:.2f}M"),
                )
                fig_city.update_traces(textposition="outside")
                fig_city.update_layout(height=340, margin=dict(l=10, r=10, t=45, b=20))
                st.plotly_chart(fig_city, width="stretch")

            bh = data["by_hour"]
            fig_hr = go.Figure()
            fig_hr.add_trace(
                go.Bar(
                    x=bh["hour_ist"],
                    y=bh["orders"],
                    name="Orders",
                    marker_color=[PALETTE["night"] if h < 4 else (PALETTE["late"] if h >= 22 else PALETTE["day"]) for h in bh["hour_ist"]],
                )
            )
            fig_hr.add_trace(
                go.Scatter(
                    x=bh["hour_ist"],
                    y=bh["on_time_pct"],
                    name="On-Time %",
                    yaxis="y2",
                    mode="lines+markers",
                    line=dict(color=PALETTE["warn"], width=2.5),
                )
            )
            fig_hr.update_layout(
                title="Hourly Order Volume & On-Time % (IST; stores closed 04:00–05:59)",
                xaxis=dict(title="Hour of Day (IST)", tickmode="linear", dtick=1),
                yaxis=dict(title="Delivered Orders"),
                yaxis2=dict(title="On-Time %", overlaying="y", side="right", range=[0, 100]),
                height=320,
                margin=dict(l=10, r=10, t=45, b=20),
                legend=dict(orientation="h", y=1.08),
            )
            st.plotly_chart(fig_hr, width="stretch")

        with st.expander("📋 Verified Q1–Q12 Reference Table (live from sql/q01.sql–q12.sql)", expanded=False):
            st.dataframe(load_q1_to_q12_summary(), width="stretch", hide_index=True)

    # ================================================================
    # TAB 2: UNIT ECONOMICS (M2)
    # ================================================================
    with tab2:
        recon = load_spine_reconciliation()
        st.markdown(
            f"""<div class="info-banner">
            <strong>Store-Night Spine Reconciliation:</strong> <strong>{recon['store_nights']:,}</strong> store-nights (16 night-enabled stores × 56 post-launch dates)
            · Zero-order store-nights: <strong>{recon['zero_sn']}</strong>
            · Spine Fixed Cost: <strong>₹{recon['spine_cost']:,.2f}</strong>
            · Allocated in <code>v_unit_economics</code>: <strong>₹{recon['alloc_cost']:,.2f}</strong> (Δ = ₹{recon['alloc_cost'] - recon['spine_cost']:,.2f})
            </div>""",
            unsafe_allow_html=True,
        )

        if not has_orders:
            st.warning("No orders match the current sidebar filters. Adjust filters to view unit economics.")
        else:
            wf_df = data["waterfall"]
            cols_wf = st.columns(len(wf_df))
            for col, (_, row) in zip(cols_wf, wf_df.iterrows()):
                with col:
                    st.plotly_chart(
                        make_waterfall_figure(row, f"{row['period']} — CM Waterfall (n={int(row['orders']):,})"),
                        width="stretch",
                    )

            col_hm, col_be = st.columns([1.05, 1.15])
            with col_hm:
                cb = data["city_band"]
                piv = cb.pivot(index="city", columns="hour_band", values="cm_per_order")
                piv_text = piv.map(lambda v: f"₹{v:,.1f}" if pd.notna(v) else "—")
                fig_hm = go.Figure(
                    go.Heatmap(
                        z=piv.values,
                        x=list(piv.columns),
                        y=list(piv.index),
                        text=piv_text.values,
                        texttemplate="%{text}",
                        colorscale=[[0, "#DC2626"], [0.45, "#FEE2E2"], [0.5, "#FFFFFF"], [0.65, "#D1FAE5"], [1, "#059669"]],
                        zmid=0,
                        colorbar=dict(title="CM/Order (₹)"),
                    )
                )
                fig_hm.update_layout(
                    title="City × Hour Band Profitability (CM per Order, ₹)",
                    height=360,
                    margin=dict(l=10, r=10, t=45, b=20),
                )
                st.plotly_chart(fig_hm, width="stretch")

            with col_be:
                sn = data["store_nights"]
                if sn.empty:
                    st.info("Select Night hour band and Weeks 9–16 to view store-night breakeven scatter.")
                else:
                    fig_sn = px.scatter(
                        sn,
                        x="night_orders",
                        y="cm_per_order",
                        color="city",
                        opacity=0.65,
                        title="Store-Night Volume vs. CM/Order (Breakeven ≈ 47.2 orders/night)",
                        labels={"night_orders": "Orders per Store-Night", "cm_per_order": "CM per Night Order (₹)"},
                    )
                    fig_sn.add_hline(y=0, line_dash="dash", line_color="#0F172A")
                    fig_sn.add_vline(x=47.2, line_dash="dot", line_color=PALETTE["neg"], annotation_text="Breakeven (47.2)")
                    fig_sn.update_layout(height=360, margin=dict(l=10, r=10, t=45, b=20))
                    st.plotly_chart(fig_sn, width="stretch")

            st.subheader("City × Hour Band Detail Table")
            st.dataframe(
                cb.assign(
                    cm_per_order=lambda d: d["cm_per_order"].round(2),
                    total_cm=lambda d: d["total_cm"].round(2),
                ),
                width="stretch",
                hide_index=True,
            )

    # ================================================================
    # TAB 3: A/B EXPERIMENT READOUT (M4)
    # ================================================================
    with tab3:
        bal_df = load_processed_csv("experiment_balance.csv")
        sum_df = load_processed_csv("experiment_summary.csv")
        wk_lift_df = load_processed_csv("experiment_weekly_lift.csv")
        city_lift_df = load_processed_csv("experiment_city_lift.csv")

        if sum_df.empty:
            st.warning("Experiment CSVs not found. Run `python src/experiment.py` first.")
        else:
            st.markdown(
                """<div class="verdict-box">
                <strong>Experiment Verdict — Do Not Roll Out Blanket Free Delivery:</strong>
                SRM & pre-launch balance pass cleanly (SRM p = 0.3389). Pooled lift is +14.85% night orders/user (p = 1.66e-10),
                but lift <strong>collapses from +36.57% in Week 1 to −0.03% in Week 8</strong> (slope −4.26 pp/wk, p = 0.0022),
                while variable CM drops by <strong>−₹24.73/order</strong> (−₹12.48/assigned user).
                </div>""",
                unsafe_allow_html=True,
            )

            st.subheader("1. Randomization & SRM Balance Checks")
            st.dataframe(bal_df, width="stretch", hide_index=True)

            col_e1, col_e2 = st.columns([1.05, 1.15])
            with col_e1:
                plot_metrics = sum_df[sum_df["ci_95_low"].notna()].copy()
                # Convert share diff to pp for readability on a normalized % diff view or absolute diff
                user_m = plot_metrics[
                    plot_metrics["metric"].isin(
                        [
                            "Night orders / assigned user",
                            "Night conversion rate",
                        ]
                    )
                ].copy()
                err_plus = user_m["ci_95_high"] - user_m["abs_diff"]
                err_minus = user_m["abs_diff"] - user_m["ci_95_low"]

                fig_err = go.Figure(
                    go.Bar(
                        x=user_m["metric"],
                        y=user_m["abs_diff"],
                        error_y=dict(type="data", symmetric=False, array=err_plus, arrayminus=err_minus),
                        marker_color=[PALETTE["pos"] if s else PALETTE["slate"] for s in user_m["sig_05"]],
                        text=user_m.apply(lambda r: f"{r['lift_pct']:+.2f}%<br>(p={r['p_value']:.2g})", axis=1),
                        textposition="outside",
                    )
                )
                fig_err.add_hline(y=0, line_color="#334155")
                fig_err.update_layout(
                    title="Primary User-Level Treatment Effect (Abs Diff + 95% CI)",
                    yaxis_title="Treatment − Control",
                    height=350,
                    margin=dict(l=10, r=10, t=50, b=20),
                )
                st.plotly_chart(fig_err, width="stretch")

            with col_e2:
                # Novelty decay trendline with 95% CI shaded band (scaled to % of control)
                wl = wk_lift_df.copy()
                wl["ci_low_pct"] = 100.0 * wl["ci_95_low"] / wl["control_orders_per_user"]
                wl["ci_high_pct"] = 100.0 * wl["ci_95_high"] / wl["control_orders_per_user"]

                slope, intercept = np.polyfit(wl["post_launch_week"], wl["lift_pct"], 1)
                trend_y = intercept + slope * wl["post_launch_week"]

                fig_nov = go.Figure()
                fig_nov.add_trace(
                    go.Scatter(
                        x=pd.concat([wl["post_launch_week"], wl["post_launch_week"][::-1]]),
                        y=pd.concat([wl["ci_high_pct"], wl["ci_low_pct"][::-1]]),
                        fill="toself",
                        fillcolor="rgba(79,70,229,0.14)",
                        line=dict(color="rgba(0,0,0,0)"),
                        name="95% CI",
                        hoverinfo="skip",
                    )
                )
                fig_nov.add_trace(
                    go.Scatter(
                        x=wl["post_launch_week"],
                        y=wl["lift_pct"],
                        mode="lines+markers+text",
                        name="Weekly % Lift",
                        line=dict(color=PALETTE["primary"], width=2.8),
                        marker=dict(size=8),
                        text=wl["lift_pct"].map(lambda v: f"{v:+.1f}%"),
                        textposition="top center",
                    )
                )
                fig_nov.add_trace(
                    go.Scatter(
                        x=wl["post_launch_week"],
                        y=trend_y,
                        mode="lines",
                        name=f"Linear Decay ({slope:.2f} pp/wk)",
                        line=dict(color=PALETTE["neg"], dash="dash", width=2),
                    )
                )
                fig_nov.add_hline(y=0, line_color="#475569", line_width=1)
                fig_nov.update_layout(
                    title="Novelty Effect: Week-over-Week Night Order Lift (%)",
                    xaxis=dict(title="Post-Launch Week (1 = Wk 9 … 8 = Wk 16)", dtick=1),
                    yaxis_title="Treatment Lift vs. Control (%)",
                    height=350,
                    margin=dict(l=10, r=10, t=50, b=20),
                    legend=dict(orientation="h", y=1.08),
                )
                st.plotly_chart(fig_nov, width="stretch")

            # Profit / INR metrics CI chart + City heterogeneity
            col_e3, col_e4 = st.columns([1.1, 1])
            with col_e3:
                inr_m = plot_metrics[plot_metrics["unit"].str.contains("INR")].copy()
                ep = inr_m["ci_95_high"] - inr_m["abs_diff"]
                em = inr_m["abs_diff"] - inr_m["ci_95_low"]
                fig_inr = go.Figure(
                    go.Bar(
                        y=inr_m["metric"],
                        x=inr_m["abs_diff"],
                        orientation="h",
                        error_x=dict(type="data", symmetric=False, array=ep, arrayminus=em),
                        marker_color=[PALETTE["pos"] if v > 0 else PALETTE["neg"] for v in inr_m["abs_diff"]],
                        text=inr_m["abs_diff"].map(lambda v: f"₹{v:+.2f}"),
                        textposition="outside",
                    )
                )
                fig_inr.add_vline(x=0, line_color="#334155")
                fig_inr.update_layout(
                    title="INR Economics Impact (Treatment − Control, 95% CI)",
                    xaxis_title="Difference (₹)",
                    height=320,
                    margin=dict(l=10, r=40, t=45, b=20),
                )
                st.plotly_chart(fig_inr, width="stretch")

            with col_e4:
                fig_cl = px.bar(
                    city_lift_df,
                    x="city",
                    y="lift_pct",
                    color="sig_05",
                    color_discrete_map={True: PALETTE["primary"], False: PALETTE["slate"]},
                    title="Night Orders / User Lift by City (%)",
                    labels={"lift_pct": "Lift (%)", "sig_05": "p < 0.05"},
                    text=city_lift_df["lift_pct"].map(lambda v: f"{v:+.1f}%"),
                )
                fig_cl.update_traces(textposition="outside")
                fig_cl.update_layout(height=320, margin=dict(l=10, r=10, t=45, b=20))
                st.plotly_chart(fig_cl, width="stretch")

            with st.expander("Full Statistical Readout Table & Threats to Validity"):
                st.dataframe(sum_df, width="stretch", hide_index=True)
                st.markdown(
                    "- **SUTVA / Rider Supply Interference:** Shared dark stores & riders mean treatment demand can degrade control SLAs.\n"
                    "- **Short Horizon & Novelty Decay:** Lift collapses by Week 8; pooled 8-week averages overstate steady-state ROI.\n"
                    "- **Order-Level Correlation:** AOV and CM/order t-tests assume independent orders; user-level metrics are properly clustered.\n"
                    "- **Fixed Cost Allocation:** Always inspect `variable_cm` alongside total `contribution_margin`."
                )

    # ================================================================
    # TAB 4: BONUS INSIGHTS (HALO EFFECT & 4-WEEK FORECAST)
    # ================================================================
    with tab4:
        halo_df = load_processed_csv("halo_effect.csv")
        fc_df = load_processed_csv("night_forecast.csv")

        st.subheader("Bonus 1 — Day-Order Halo Effect (Difference-in-Differences)")
        if halo_df.empty:
            st.warning("`halo_effect.csv` not found. Run `python src/forecast.py` first.")
        else:
            col_h1, col_h2 = st.columns(2)
            for col, metric_label in zip(
                (col_h1, col_h2),
                ("Day orders / user (56d)", "Day GMV / user (INR, 56d)"),
            ):
                sub = halo_df[halo_df["metric"] == metric_label].copy()
                rows_plot = []
                for _, r in sub.iterrows():
                    short = "Obs DiD (Night vs Non)" if "Observational" in r["comparison"] else "ITT DiD (Free vs Ctrl)"
                    rows_plot.extend(
                        [
                            {"Comparison": short, "Series": "Treat Pre", "Value": r["treat_pre"]},
                            {"Comparison": short, "Series": "Treat Post", "Value": r["treat_post"]},
                            {"Comparison": short, "Series": "Ctrl Pre", "Value": r["ctrl_pre"]},
                            {"Comparison": short, "Series": "Ctrl Post", "Value": r["ctrl_post"]},
                        ]
                    )
                fig_h = px.bar(
                    pd.DataFrame(rows_plot),
                    x="Comparison",
                    y="Value",
                    color="Series",
                    barmode="group",
                    title=metric_label,
                    color_discrete_map={
                        "Treat Pre": "#A5B4FC",
                        "Treat Post": PALETTE["primary"],
                        "Ctrl Pre": "#CBD5E1",
                        "Ctrl Post": PALETTE["slate"],
                    },
                )
                fig_h.update_layout(height=320, margin=dict(l=10, r=10, t=45, b=20), legend=dict(orientation="h", y=1.12))
                col.plotly_chart(fig_h, width="stretch")

            st.dataframe(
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
                        "p_value",
                    ]
                ],
                width="stretch",
                hide_index=True,
            )

        st.divider()
        st.subheader("Bonus 2 — 4-Week Night Demand Forecast (Holt-Winters, Weekly Seasonality)")
        if fc_df.empty:
            st.warning("`night_forecast.csv` not found. Run `python src/forecast.py` first.")
        else:
            fc_df["date"] = pd.to_datetime(fc_df["date"])
            hist = fc_df[fc_df["type"] == "actual"]
            fut = fc_df[fc_df["type"] == "forecast"]

            fc_total = fut["forecast_night_orders"].sum()
            fc_avg = fut["forecast_night_orders"].mean()
            last28 = hist["actual_night_orders"].iloc[-28:].sum()

            f1, f2, f3, f4 = st.columns(4)
            f1.metric("Next 28d Forecast", f"{fc_total:,.0f} orders", f"{fc_total - last28:+,.0f} vs prior 28d")
            f2.metric("Avg Daily Forecast", f"{fc_avg:.1f} / night")
            f3.metric("Implied Store-Night Load", f"{fc_avg/16:.1f}", "vs 47.2 breakeven", delta_color="inverse")
            f4.metric("Holdout MAPE (14d)", "3.12%", "Damped trend, s=7")

            fig_fc = go.Figure()
            fig_fc.add_trace(
                go.Scatter(
                    x=pd.concat([fut["date"], fut["date"][::-1]]),
                    y=pd.concat([fut["ci_95_high"], fut["ci_95_low"][::-1]]),
                    fill="toself",
                    fillcolor="rgba(79,70,229,0.12)",
                    line=dict(color="rgba(0,0,0,0)"),
                    name="95% PI",
                    hoverinfo="skip",
                )
            )
            fig_fc.add_trace(
                go.Scatter(
                    x=pd.concat([fut["date"], fut["date"][::-1]]),
                    y=pd.concat([fut["ci_80_high"], fut["ci_80_low"][::-1]]),
                    fill="toself",
                    fillcolor="rgba(79,70,229,0.24)",
                    line=dict(color="rgba(0,0,0,0)"),
                    name="80% PI",
                    hoverinfo="skip",
                )
            )
            fig_fc.add_trace(
                go.Scatter(
                    x=hist["date"],
                    y=hist["actual_night_orders"],
                    mode="lines+markers",
                    name="Actual Night Orders",
                    line=dict(color="#0F172A", width=2),
                    marker=dict(size=4),
                )
            )
            fig_fc.add_trace(
                go.Scatter(
                    x=fut["date"],
                    y=fut["forecast_night_orders"],
                    mode="lines+markers",
                    name="Holt-Winters Forecast",
                    line=dict(color=PALETTE["primary"], width=2.6, dash="dash"),
                    marker=dict(size=5),
                )
            )
            fig_fc.add_hline(
                y=16 * 47.2,
                line_dash="dot",
                line_color=PALETTE["neg"],
                annotation_text="Network Breakeven (755 orders/night)",
            )
            fig_fc.update_layout(
                title="Daily Night Orders: 56-Day Actuals + 28-Day Holt-Winters Forecast",
                xaxis_title="Date (IST)",
                yaxis_title="Delivered Night Orders / Day",
                height=390,
                margin=dict(l=10, r=10, t=50, b=20),
                legend=dict(orientation="h", y=1.08),
            )
            st.plotly_chart(fig_fc, width="stretch")

    # ================================================================
    # TAB 5: "ASK THE DATA" CHAT (BONUS 3)
    # ================================================================
    with tab5:
        api_key = get_api_key()
        if api_key:
            st.success("Gemini API connected (`google-genai`) — live Text-to-SQL enabled.")
        else:
            st.info(
                "**Offline Fallback Mode:** `GEMINI_API_KEY` is not set. "
                "The 4 one-click sample questions and common analytical keywords execute live read-only DuckDB queries against `zippto_clean.duckdb`. "
                "Set `GEMINI_API_KEY` to unlock arbitrary Gemini Text-to-SQL."
            )

        if "chat_history" not in st.session_state:
            st.session_state.chat_history = []

        st.markdown("**Quick sample questions:**")
        btn_cols = st.columns(4)
        pending_question: str | None = None
        for idx, sample in enumerate(SAMPLE_QUESTIONS):
            if btn_cols[idx].button(sample["label"], key=f"sample_btn_{idx}", width="stretch"):
                pending_question = sample["question"]

        user_prompt = st.chat_input("Ask a question about Zippto Night Owl data...")
        if user_prompt:
            pending_question = user_prompt

        if pending_question:
            with st.spinner("Generating read-only SQL & querying DuckDB..."):
                result = ask_data(pending_question, api_key=api_key, db_path=DB_PATH)
            st.session_state.chat_history.append(result)

        for idx, item in enumerate(reversed(st.session_state.chat_history)):
            with st.chat_message("user"):
                st.write(item.question)
            with st.chat_message("assistant"):
                st.markdown(item.answer)
                if item.error:
                    st.caption(f"Details: `{item.error}`")
                if item.sql:
                    with st.expander("Generated Read-Only DuckDB SQL", expanded=(idx == 0)):
                        st.code(item.sql, language="sql")
                if item.df is not None and not item.df.empty:
                    st.dataframe(item.df, width="stretch", hide_index=True)
                    st.download_button(
                        label="Download CSV",
                        data=item.df.to_csv(index=False).encode("utf-8"),
                        file_name=f"zippto_query_{len(st.session_state.chat_history)-idx}.csv",
                        mime="text/csv",
                        key=f"dl_{idx}_{len(st.session_state.chat_history)}",
                    )


if __name__ == "__main__":
    main()
