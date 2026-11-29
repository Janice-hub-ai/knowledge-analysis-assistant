USE rag_demo_shop;
SET @as_of = '2026-11-01 00:00:00';

-- Compare these counts with data/sql_demo/expected_results.json.
SELECT 'customers' AS table_name, COUNT(*) AS row_count FROM customers
UNION ALL SELECT 'products', COUNT(*) FROM products
UNION ALL SELECT 'orders', COUNT(*) FROM orders
UNION ALL SELECT 'order_items', COUNT(*) FROM order_items
UNION ALL SELECT 'refunds', COUNT(*) FROM refunds;

-- Every bad_rows value must be zero. These checks supplement foreign keys / CHECKs.
SELECT 'order_item_amount_mismatch' AS check_name, COUNT(*) AS bad_rows
FROM orders o
LEFT JOIN (SELECT order_id, SUM(paid_amount) AS total FROM order_items GROUP BY order_id) i
ON i.order_id = o.order_id
WHERE i.order_id IS NULL OR o.paid_amount <> i.total
UNION ALL
SELECT 'successful_refunds_exceed_item_payment', COUNT(*)
FROM order_items i
JOIN (SELECT order_item_id, SUM(refund_amount) AS total FROM refunds
      WHERE refund_status = 'succeeded' GROUP BY order_item_id) r
ON r.order_item_id = i.order_item_id WHERE r.total > i.paid_amount
UNION ALL
SELECT 'refund_before_payment_or_after_snapshot', COUNT(*)
FROM refunds r JOIN order_items i ON i.order_item_id = r.order_item_id
JOIN orders o ON o.order_id = i.order_id
WHERE o.paid_at IS NULL OR r.requested_at < o.paid_at OR r.requested_at >= @as_of
   OR (r.completed_at IS NOT NULL AND r.completed_at >= @as_of)
UNION ALL
SELECT 'order_before_registration', COUNT(*)
FROM orders o JOIN customers c ON c.customer_id = o.customer_id
WHERE o.created_at < c.registered_at
UNION ALL
SELECT 'paid_order_after_snapshot', COUNT(*) FROM orders WHERE paid_at >= @as_of;
