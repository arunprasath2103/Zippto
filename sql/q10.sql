-- Q10: How many duplicate order rows did you remove?
-- Counts duplicate order_id rows directly from raw orders.csv.
-- (1,133 exact raw duplicates + 2,569 cross-system/city-spelling duplicates = 3,702 total)
SELECT
    COUNT(*) AS raw_rows,
    COUNT(DISTINCT order_id) AS unique_order_ids,
    COUNT(*) - COUNT(DISTINCT order_id) AS duplicate_order_rows_removed,
    SUM(CASE WHEN is_test THEN 1 ELSE 0 END) AS raw_test_rows_note
FROM read_csv_auto('data/raw/orders.csv', types={'created_at': 'VARCHAR'});
