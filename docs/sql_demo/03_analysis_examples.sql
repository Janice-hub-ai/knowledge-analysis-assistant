USE rag_demo_shop;
SET @as_of = '2026-11-01 00:00:00';

-- 1. Monthly payment-cohort net sales. Exactly matches expected_results.json.
-- Aggregate item refunds to order first: never SUM(order.paid_amount) over raw item joins.
WITH item_refunds AS (
    SELECT order_item_id, SUM(refund_amount) AS refund_amount FROM refunds
    WHERE refund_status = 'succeeded' AND completed_at < @as_of GROUP BY order_item_id
), order_refunds AS (
    SELECT i.order_id, SUM(COALESCE(r.refund_amount, 0)) AS refund_amount
    FROM order_items i LEFT JOIN item_refunds r ON r.order_item_id = i.order_item_id
    GROUP BY i.order_id
)
SELECT DATE_FORMAT(o.paid_at, '%Y-%m') AS month,
       COUNT(*) AS paid_orders,
       SUM(o.paid_amount) AS paid_amount,
       SUM(COALESCE(r.refund_amount, 0)) AS successful_refund_amount,
       SUM(o.paid_amount - COALESCE(r.refund_amount, 0)) AS net_sales,
       ROUND(SUM(o.paid_amount) / NULLIF(COUNT(*), 0), 2) AS average_order_value
FROM orders o LEFT JOIN order_refunds r ON r.order_id = o.order_id
WHERE o.paid_at >= '2025-11-01' AND o.paid_at < @as_of
  AND o.order_status IN ('paid', 'fulfilled')
GROUP BY DATE_FORMAT(o.paid_at, '%Y-%m') ORDER BY month;

-- 2. September/October net-sales comparison. Negative contribution = drags on total change.
-- This is a numerical decomposition, not proof of business causality.
WITH item_refunds AS (
    SELECT order_item_id, SUM(refund_amount) AS amount FROM refunds
    WHERE refund_status = 'succeeded' AND completed_at < @as_of GROUP BY order_item_id
), category_sales AS (
    SELECT p.category,
      SUM(CASE WHEN o.paid_at >= '2026-09-01' AND o.paid_at < '2026-10-01'
          THEN i.paid_amount - COALESCE(r.amount, 0) ELSE 0 END) AS september_net_sales,
      SUM(CASE WHEN o.paid_at >= '2026-10-01' AND o.paid_at < '2026-11-01'
          THEN i.paid_amount - COALESCE(r.amount, 0) ELSE 0 END) AS october_net_sales
    FROM order_items i JOIN orders o ON o.order_id = i.order_id
    JOIN products p ON p.product_id = i.product_id
    LEFT JOIN item_refunds r ON r.order_item_id = i.order_item_id
    WHERE o.paid_at >= '2026-09-01' AND o.paid_at < @as_of
    GROUP BY p.category
)
SELECT category, september_net_sales, october_net_sales,
       october_net_sales - september_net_sales AS change_amount,
       ROUND((october_net_sales - september_net_sales) /
             NULLIF(september_net_sales, 0) * 100, 2) AS change_pct
FROM category_sales ORDER BY change_amount;

-- 3. Cash-period refunds: DIFFERENT from refunds attributed to payment cohorts above.
SELECT DATE_FORMAT(completed_at, '%Y-%m') AS refund_month,
       COUNT(*) AS successful_refund_requests,
       SUM(refund_amount) AS cash_period_refunds
FROM refunds WHERE refund_status = 'succeeded' AND completed_at < @as_of
GROUP BY DATE_FORMAT(completed_at, '%Y-%m') ORDER BY refund_month;
