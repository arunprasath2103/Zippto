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
