"""Safe read-only Text-to-SQL engine for Zippto Night Owl ('Ask the Data').

Uses Gemini API (`google-genai`) when GEMINI_API_KEY is available, and falls back
gracefully to verified SQL templates when no API key is configured.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DB_PATH = PROJECT_ROOT / "data" / "zippto_clean.duckdb"

SCHEMA_CONTEXT = """
Database: DuckDB (`zippto_clean.duckdb`), read-only analytics database for Zippto Night Owl quick-commerce.
All timestamps are naive Wall-Clock IST (`Asia/Kolkata`).
- Night = `00:00` to `03:59` IST (`is_night = TRUE`). Dark stores are closed `04:00-05:59` IST.
- Post-launch = on or after `2026-09-28 00:00:00` IST (`is_post_launch = TRUE`, `week_num` 9..16, 56 days).
- Pre-launch = `2026-08-03` to `2026-09-27` IST (`is_post_launch = FALSE`, `week_num` 1..8, 56 days).
- Canonical cities: 'Bengaluru', 'Mumbai', 'Gurugram', 'Hyderabad'.
- Experiment groups: 'free_delivery', 'control' (assigned 2026-09-28, 42,000 customers total).

Primary analytical view (USE THIS for most questions):
1. `v_unit_economics` (316,981 delivered, deduped, non-test orders):
   - order_id (VARCHAR), customer_id (VARCHAR), store_id (VARCHAR), rider_id (VARCHAR)
   - city (VARCHAR), created_at_ist (TIMESTAMP), order_date_ist (DATE), order_hour_ist (INT 0-23)
   - week_num (INT 1-16), is_night (BOOLEAN), is_post_launch (BOOLEAN)
   - hour_band (VARCHAR: '00:00-03:59 Night', '06:00-21:59 Day', '22:00-23:59 Late Evening')
   - promo_code (VARCHAR nullable: 'SAVE15', 'NIGHT15'), is_on_time (BOOLEAN)
   - gmv (DOUBLE), discount (DOUBLE), delivery_fee (DOUBLE), refund_amount (DOUBLE >= 0)
   - net_gmv (DOUBLE = gmv - refund_amount)
   - gross_margin_on_goods (DOUBLE = 0.22), rider_cost_per_order (DOUBLE), packaging_cost_per_order (DOUBLE = 7.0)
   - net_revenue (DOUBLE = 0.22*(gmv - discount) + delivery_fee)
   - allocated_night_store_cost (DOUBLE; exact spine allocation summing to 2,060,800 INR across 896 store-nights)
   - contribution_margin (DOUBLE = net_revenue - rider_cost - packaging - allocated_night_store_cost)
   - contribution_margin_after_refund_margin (DOUBLE)

Other tables & views:
2. `v_store_night_spine` (896 rows: 16 night_enabled stores x 56 post-launch dates):
   - store_id, city, night_date, night_store_cost_inr (2300.0), delivered_night_orders, is_zero_order_store_night
3. `orders_clean` (316,981 rows): base delivered orders table.
4. `refunds` (10,005 rows): refund_id, order_id (links to orders_clean), city, created_at_ist, is_night, is_post_launch, order_is_night, order_is_post_launch, gmv (negative), refund_amount (positive), order_gmv.
5. `orders_cancelled` (8,661 rows): non-test cancelled orders.
6. `customers` (42,000 rows): customer_id, city, signup_date.
7. `stores` (28 rows): store_id, city, night_enabled (BOOLEAN: 16 TRUE, 12 FALSE).
8. `riders` (240 rows): rider_id, city.
9. `experiment_assignment` (42,000 rows): customer_id, experiment_group ('free_delivery'|'control'), assigned_at.
10. `cost_sheet` (24 rows): hour (0-23), rider_cost_per_order, gross_margin_on_goods, packaging_cost_per_order, night_store_cost_per_store_per_night_inr, is_night_hour.

Rules:
- Return ONLY a single valid DuckDB read-only SELECT or WITH query.
- No markdown explanation outside a ```sql ... ``` block.
- Never use INSERT, UPDATE, DELETE, DROP, ALTER, CREATE, COPY, ATTACH, or PRAGMA.
- Use NULLIF(denom, 0) to avoid division by zero, and ROUND(..., 2) for INR/percentages.
- Add LIMIT 100 when returning row-level outputs.
""".strip()

BLOCKED_KEYWORDS_RE = re.compile(
    r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|CREATE|TRUNCATE|REPLACE|MERGE|"
    r"ATTACH|DETACH|COPY|EXPORT|IMPORT|PRAGMA|CALL|GRANT|REVOKE|SET|LOAD|INSTALL)\b",
    re.IGNORECASE,
)

SAMPLE_QUESTIONS: list[dict[str, str]] = [
    {
        "label": "Worst city for night margin",
        "question": "Which city has the most negative contribution margin per night order?",
        "sql": """SELECT
    city,
    COUNT(*) AS night_orders,
    ROUND(AVG(gmv), 2) AS aov_inr,
    ROUND(AVG(allocated_night_store_cost), 2) AS night_store_cost_per_order_inr,
    ROUND(AVG(contribution_margin), 2) AS cm_per_night_order_inr,
    ROUND(SUM(contribution_margin), 2) AS total_night_cm_inr
FROM v_unit_economics
WHERE is_post_launch = TRUE AND is_night = TRUE
GROUP BY city
ORDER BY cm_per_night_order_inr ASC;""",
        "summary": "Hyderabad has the most negative contribution margin per night order (-₹52.14/order), followed closely by Gurugram (-₹50.65/order). Both cities have half the night volume of Bengaluru/Mumbai, doubling fixed store cost per order.",
    },
    {
        "label": "Night vs. Day KPIs",
        "question": "Compare night vs. day AOV, on-time %, refund rate, and contribution margin since launch.",
        "sql": """SELECT
    CASE WHEN is_night THEN 'Night (00:00-03:59 IST)' ELSE 'Day (06:00-23:59 IST)' END AS period,
    COUNT(*) AS orders,
    ROUND(AVG(gmv), 2) AS aov_inr,
    ROUND(100.0 * AVG(CASE WHEN is_on_time THEN 1.0 ELSE 0.0 END), 2) AS on_time_pct,
    ROUND(100.0 * SUM(refund_amount) / NULLIF(SUM(gmv), 0), 2) AS refund_rate_pct,
    ROUND(AVG(contribution_margin), 2) AS cm_per_order_inr
FROM v_unit_economics
WHERE is_post_launch = TRUE
GROUP BY is_night
ORDER BY is_night DESC;""",
        "summary": "Since launch, Night orders deliver faster (80.31% vs 66.58% on-time) but carry lower AOV (₹475.08 vs ₹575.30), higher refund rate (2.72% vs 1.81%), and negative unit economics (-₹21.52 vs +₹97.17 CM/order).",
    },
    {
        "label": "Weekly A/B lift (novelty)",
        "question": "Show week-over-week free delivery vs. control night orders per assigned user.",
        "sql": """WITH user_wk AS (
    SELECT
        ea.experiment_group,
        w.week_num,
        COUNT(o.order_id) AS night_orders
    FROM experiment_assignment ea
    CROSS JOIN (SELECT DISTINCT week_num FROM orders_clean WHERE is_post_launch = TRUE) w
    LEFT JOIN orders_clean o
        ON ea.customer_id = o.customer_id
       AND o.week_num = w.week_num
       AND o.is_night = TRUE
    GROUP BY 1, 2, ea.customer_id
),
agg AS (
    SELECT
        week_num - 8 AS post_launch_week,
        experiment_group,
        COUNT(*) AS assigned_users,
        SUM(night_orders) AS total_night_orders,
        AVG(CAST(night_orders AS DOUBLE)) AS orders_per_user
    FROM user_wk
    GROUP BY 1, 2
)
SELECT
    post_launch_week,
    ROUND(MAX(CASE WHEN experiment_group = 'free_delivery' THEN orders_per_user END), 4) AS free_delivery_per_user,
    ROUND(MAX(CASE WHEN experiment_group = 'control' THEN orders_per_user END), 4) AS control_per_user,
    ROUND(
        100.0 * (
            MAX(CASE WHEN experiment_group = 'free_delivery' THEN orders_per_user END)
            - MAX(CASE WHEN experiment_group = 'control' THEN orders_per_user END)
        ) / NULLIF(MAX(CASE WHEN experiment_group = 'control' THEN orders_per_user END), 0),
        2
    ) AS lift_pct
FROM agg
GROUP BY post_launch_week
ORDER BY post_launch_week;""",
        "summary": "A classic novelty effect: free delivery lift starts at +36.57% in Week 1, steadily decays week over week, and vanishes to -0.03% by Week 8.",
    },
    {
        "label": "Most / least profitable hours",
        "question": "Which hour of day is the most profitable and which loses the most per order?",
        "sql": """SELECT
    order_hour_ist AS hour_ist,
    COUNT(*) AS orders,
    ROUND(AVG(gmv), 2) AS aov_inr,
    ROUND(AVG(rider_cost_per_order), 2) AS rider_cost_inr,
    ROUND(AVG(allocated_night_store_cost), 2) AS night_store_cost_inr,
    ROUND(AVG(contribution_margin), 2) AS cm_per_order_inr
FROM v_unit_economics
WHERE is_post_launch = TRUE
GROUP BY order_hour_ist
ORDER BY cm_per_order_inr ASC;""",
        "summary": "Late-night hours (00:00–03:59 IST) are the least profitable—especially 03:00 IST, where low order volume drives fixed night store cost sharply higher. Daytime hours (06:00–21:59 IST) consistently earn ~₹96–₹100 CM/order.",
    },
]

# Extra keyword fallbacks for common ad-hoc questions when no API key is set
EXTRA_FALLBACKS: list[tuple[tuple[str, ...], str, str]] = [
    (
        ("repeat", "retention", "loyalty"),
        """WITH cno AS (
    SELECT customer_id, COUNT(*) AS n_night
    FROM orders_clean
    WHERE is_post_launch = TRUE AND is_night = TRUE
    GROUP BY customer_id
)
SELECT
    COUNT(*) AS night_customers,
    SUM(CASE WHEN n_night >= 2 THEN 1 ELSE 0 END) AS repeat_customers,
    ROUND(100.0 * SUM(CASE WHEN n_night >= 2 THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0), 2) AS repeat_rate_pct
FROM cno;""",
        "85.72% of customers who placed at least one night order since launch placed 2 or more (7,687 of 8,968).",
    ),
    (
        ("net gmv", "rank", "revenue by city", "city gmv"),
        """SELECT
    RANK() OVER (ORDER BY SUM(net_gmv) DESC) AS city_rank,
    city,
    COUNT(*) AS orders,
    ROUND(SUM(gmv), 2) AS gross_gmv_inr,
    ROUND(SUM(refund_amount), 2) AS refund_inr,
    ROUND(SUM(net_gmv), 2) AS net_gmv_inr
FROM v_unit_economics
WHERE is_post_launch = TRUE
GROUP BY city
ORDER BY city_rank;""",
        "Bengaluru leads net GMV since launch (₹32.12M), followed by Mumbai (₹29.16M), Gurugram (₹17.02M), and Hyderabad (₹16.82M).",
    ),
    (
        ("promo", "save15", "night15", "discount"),
        """SELECT
    COALESCE(promo_code, 'NO_PROMO') AS promo_code,
    CASE WHEN is_night THEN 'Night' ELSE 'Day' END AS period,
    COUNT(*) AS orders,
    ROUND(AVG(gmv), 2) AS aov_inr,
    ROUND(AVG(discount), 2) AS avg_discount_inr,
    ROUND(AVG(contribution_margin), 2) AS cm_per_order_inr
FROM v_unit_economics
WHERE is_post_launch = TRUE
GROUP BY 1, 2
ORDER BY 2 DESC, 3 DESC;""",
        "Promo usage splits cleanly into SAVE15 (day) and NIGHT15 (night), showing the exact discount and margin impact per order.",
    ),
    (
        ("store", "dark store", "zero order", "spine"),
        """SELECT
    city,
    store_id,
    COUNT(*) AS store_nights,
    SUM(delivered_night_orders) AS total_night_orders,
    ROUND(AVG(delivered_night_orders), 1) AS avg_orders_per_night,
    ROUND(SUM(night_store_cost_inr), 2) AS total_store_cost_inr
FROM v_store_night_spine
GROUP BY city, store_id
ORDER BY avg_orders_per_night ASC;""",
        "All 16 night-enabled stores operated 56 nights post-launch (896 store-nights, ₹2.06M total cost). Breakeven is ~47.2 orders/store-night.",
    ),
    (
        ("share", "what %", "percentage", "delivered orders", "total orders"),
        """SELECT
    COUNT(*) AS total_post_launch_orders,
    SUM(CASE WHEN is_night THEN 1 ELSE 0 END) AS night_orders,
    ROUND(100.0 * SUM(CASE WHEN is_night THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0), 2) AS night_share_pct,
    ROUND(SUM(gmv), 2) AS gross_gmv_inr
FROM orders_clean
WHERE is_post_launch = TRUE;""",
        "Post-launch delivered orders total 173,726 (out of 316,981 across all 16 weeks), with 16.89% placed during night hours (00:00–03:59 IST).",
    ),
]


@dataclass
class ChatSQLResult:
    question: str
    sql: str
    answer: str
    df: pd.DataFrame | None
    mode: str  # "gemini" | "fallback" | "error"
    error: str | None = None


def get_api_key() -> str | None:
    """Resolve GEMINI_API_KEY from environment (or Streamlit secrets if present)."""
    key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
    if key:
        return key.strip()
    try:
        import streamlit as st

        if "GEMINI_API_KEY" in st.secrets:
            return str(st.secrets["GEMINI_API_KEY"]).strip()
    except Exception:
        pass
    return None


def validate_readonly_sql(sql: str) -> str:
    """Validate that SQL is a single read-only SELECT/WITH statement."""
    cleaned = sql.strip()
    # Strip markdown code fences if present
    fence = re.search(r"```(?:sql)?\s*(.*?)```", cleaned, re.IGNORECASE | re.DOTALL)
    if fence:
        cleaned = fence.group(1).strip()

    # Strip trailing semicolon(s)
    cleaned = cleaned.rstrip(";").strip()
    if not cleaned:
        raise ValueError("Empty SQL query.")

    # Reject SQL comments to simplify multi-statement / keyword checks
    no_comments = re.sub(r"--[^\n]*", " ", cleaned)
    no_comments = re.sub(r"/\*.*?\*/", " ", no_comments, flags=re.DOTALL).strip()

    if ";" in no_comments:
        raise ValueError("Only a single SQL statement is allowed.")

    if not re.match(r"^(SELECT|WITH)\b", no_comments, re.IGNORECASE):
        raise ValueError("Only read-only SELECT or WITH queries are permitted.")

    match = BLOCKED_KEYWORDS_RE.search(no_comments)
    if match:
        raise ValueError(f"Blocked SQL keyword detected: {match.group(1).upper()}")

    return cleaned


def _execute_readonly(sql: str, db_path: Path = DB_PATH) -> pd.DataFrame:
    safe_sql = validate_readonly_sql(sql)
    con = duckdb.connect(str(db_path), read_only=True)
    try:
        return con.execute(safe_sql).df()
    finally:
        con.close()


def _match_fallback(question: str) -> dict[str, str] | None:
    q_norm = question.strip().lower()
    # Exact match on sample questions
    for s in SAMPLE_QUESTIONS:
        if q_norm == s["question"].lower() or q_norm == s["label"].lower():
            return s
    # Keyword match on sample questions
    if ("worst" in q_norm or "most negative" in q_norm) and "city" in q_norm:
        return SAMPLE_QUESTIONS[0]
    if "night" in q_norm and "day" in q_norm and ("compare" in q_norm or "aov" in q_norm or "refund" in q_norm or "on-time" in q_norm):
        return SAMPLE_QUESTIONS[1]
    if ("week" in q_norm or "novelty" in q_norm or "lift" in q_norm or "experiment" in q_norm or "free delivery" in q_norm):
        return SAMPLE_QUESTIONS[2]
    if "hour" in q_norm and ("profit" in q_norm or "lose" in q_norm or "margin" in q_norm):
        return SAMPLE_QUESTIONS[3]
    for keywords, sql, summary in EXTRA_FALLBACKS:
        if any(kw in q_norm for kw in keywords):
            return {"question": question, "sql": sql, "summary": summary}
    return None


def _ask_gemini(question: str, api_key: str) -> tuple[str, str]:
    """Generate read-only DuckDB SQL with Gemini, then summarize results after execution."""
    from google import genai

    client = genai.Client(api_key=api_key)
    model_name = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")

    sql_prompt = (
        f"{SCHEMA_CONTEXT}\n\n"
        f"User question: {question}\n\n"
        "Respond with ONLY the DuckDB SQL query inside a ```sql ... ``` block."
    )
    resp = client.models.generate_content(model=model_name, contents=sql_prompt)
    raw_sql = (resp.text or "").strip()
    safe_sql = validate_readonly_sql(raw_sql)
    return safe_sql, model_name


def _summarize_with_gemini(
    question: str, sql: str, df: pd.DataFrame, api_key: str, model_name: str
) -> str:
    from google import genai

    client = genai.Client(api_key=api_key)
    preview = df.head(15).to_csv(index=False)
    prompt = (
        "You are a concise executive data analyst for Zippto (quick commerce in India, currency INR ₹). "
        "Write a crisp 2-sentence business answer directly supported by the query result. "
        "Do not invent numbers.\n\n"
        f"Question: {question}\n"
        f"SQL:\n{sql}\n\n"
        f"Result ({len(df)} rows, showing top {min(len(df), 15)}):\n{preview}"
    )
    resp = client.models.generate_content(model=model_name, contents=prompt)
    return (resp.text or "").strip() or f"Returned {len(df):,} rows from `zippto_clean.duckdb`."


def _redact_secrets(msg: str, secret: str | None = None) -> str:
    """Ensure API key values never leak into UI error captions."""
    out = msg
    if secret:
        out = out.replace(secret, "[REDACTED]")
    out = re.sub(r"AIza[0-9A-Za-z_\-]{20,}", "[REDACTED]", out)
    out = re.sub(r"(key=)[^&\s'\"]+", r"\1[REDACTED]", out, flags=re.IGNORECASE)
    return out


def ask_data(
    question: str,
    api_key: str | None = None,
    db_path: Path = DB_PATH,
) -> ChatSQLResult:
    """Answer a natural-language question using Gemini Text-to-SQL or verified fallback."""
    q = (question or "").strip()
    if not q:
        return ChatSQLResult(
            question=q,
            sql="",
            answer="Please enter a question or click one of the sample prompts above.",
            df=None,
            mode="error",
            error="Empty question",
        )

    # Try exact sample / live Gemini
    resolved_key = api_key if api_key is not None else get_api_key()
    fallback = _match_fallback(q)

    if resolved_key:
        try:
            sql, model_name = _ask_gemini(q, resolved_key)
            df = _execute_readonly(sql, db_path)
            try:
                answer = _summarize_with_gemini(q, sql, df, resolved_key, model_name)
            except Exception:
                answer = f"Executed read-only query successfully ({len(df):,} rows returned)."
            return ChatSQLResult(
                question=q, sql=sql, answer=answer, df=df, mode="gemini"
            )
        except Exception as exc:
            # If Gemini call fails (quota/network/invalid key), fall back cleanly if matched
            if fallback is not None:
                df = _execute_readonly(fallback["sql"], db_path)
                return ChatSQLResult(
                    question=q,
                    sql=validate_readonly_sql(fallback["sql"]),
                    answer=f"{fallback['summary']}\n\n*(Note: live Gemini call failed — `{type(exc).__name__}`; ran verified fallback query.)*",
                    df=df,
                    mode="fallback",
                )
            return ChatSQLResult(
                question=q,
                sql="",
                answer="Unable to generate SQL via Gemini API right now.",
                df=None,
                mode="error",
                error=_redact_secrets(str(exc), resolved_key),
            )

    # No API key: graceful fallback
    if fallback is not None:
        df = _execute_readonly(fallback["sql"], db_path)
        return ChatSQLResult(
            question=q,
            sql=validate_readonly_sql(fallback["sql"]),
            answer=fallback["summary"],
            df=df,
            mode="fallback",
        )

    return ChatSQLResult(
        question=q,
        sql="",
        answer=(
            "No `GEMINI_API_KEY` is configured, so free-form Text-to-SQL is running in "
            "**Offline Fallback Mode**. Click any of the 4 sample questions above (or ask about "
            "repeat rate, net GMV ranking, promos, store-nights, or night order share). "
            "To enable arbitrary questions, set `GEMINI_API_KEY` in your environment."
        ),
        df=None,
        mode="fallback",
    )


def run_sample_question(index: int, db_path: Path = DB_PATH) -> ChatSQLResult:
    """Execute one of the 4 curated sample questions directly against DuckDB."""
    s = SAMPLE_QUESTIONS[index]
    df = _execute_readonly(s["sql"], db_path)
    return ChatSQLResult(
        question=s["question"],
        sql=validate_readonly_sql(s["sql"]),
        answer=s["summary"],
        df=df,
        mode="fallback",
    )


if __name__ == "__main__":
    print(f"GEMINI_API_KEY configured: {bool(get_api_key())}")
    for i in range(len(SAMPLE_QUESTIONS)):
        res = run_sample_question(i)
        print(f"\n[Sample {i+1}] {res.question}")
        print(f"Rows: {len(res.df)} | Answer: {res.answer}")
