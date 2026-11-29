-- Synthetic interview demo only. MySQL 8.0.16+ / 8.4; UTF-8.
-- Use Navicat's stop-on-error option. Intentionally no DROP/TRUNCATE/IF NOT EXISTS.
CREATE DATABASE rag_demo_shop CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE rag_demo_shop;
SET NAMES utf8mb4;

CREATE TABLE customers (
    customer_id BIGINT PRIMARY KEY,
    customer_name VARCHAR(80) NOT NULL COMMENT '虚构用户，不含真实个人信息',
    registered_at DATETIME NOT NULL COMMENT '北京时间 UTC+8',
    region VARCHAR(20) NOT NULL,
    acquisition_channel VARCHAR(30) NOT NULL
) ENGINE=InnoDB;

CREATE TABLE products (
    product_id BIGINT PRIMARY KEY,
    product_name VARCHAR(120) NOT NULL,
    category VARCHAR(40) NOT NULL,
    list_price DECIMAL(12,2) NOT NULL,
    unit_cost DECIMAL(12,2) NOT NULL,
    CHECK (list_price > 0 AND unit_cost >= 0)
) ENGINE=InnoDB;

CREATE TABLE orders (
    order_id BIGINT PRIMARY KEY,
    customer_id BIGINT NOT NULL,
    created_at DATETIME NOT NULL,
    paid_at DATETIME NULL,
    order_status ENUM('unpaid','cancelled','paid','fulfilled') NOT NULL,
    paid_amount DECIMAL(12,2) NOT NULL COMMENT '实际支付额；成功退款另表记录，不修改本字段',
    FOREIGN KEY (customer_id) REFERENCES customers(customer_id),
    CHECK (paid_amount >= 0),
    CHECK ((order_status IN ('paid','fulfilled') AND paid_at IS NOT NULL AND paid_amount > 0)
        OR (order_status IN ('unpaid','cancelled') AND paid_at IS NULL AND paid_amount = 0)),
    CHECK (paid_at IS NULL OR paid_at >= created_at),
    INDEX idx_orders_paid (paid_at, customer_id),
    INDEX idx_orders_created (created_at)
) ENGINE=InnoDB;

CREATE TABLE order_items (
    order_item_id BIGINT PRIMARY KEY,
    order_id BIGINT NOT NULL,
    product_id BIGINT NOT NULL,
    quantity INT NOT NULL,
    unit_price DECIMAL(12,2) NOT NULL COMMENT '下单时标价快照',
    unit_cost DECIMAL(12,2) NOT NULL COMMENT '下单时成本快照',
    paid_amount DECIMAL(12,2) NOT NULL COMMENT '优惠后分摊到该行的实际支付额',
    FOREIGN KEY (order_id) REFERENCES orders(order_id),
    FOREIGN KEY (product_id) REFERENCES products(product_id),
    UNIQUE KEY uq_order_product (order_id, product_id),
    CHECK (quantity > 0 AND unit_price > 0 AND unit_cost >= 0 AND paid_amount >= 0),
    CHECK (paid_amount <= quantity * unit_price)
) ENGINE=InnoDB;

CREATE TABLE refunds (
    refund_id BIGINT PRIMARY KEY,
    order_item_id BIGINT NOT NULL,
    requested_at DATETIME NOT NULL,
    completed_at DATETIME NULL,
    refund_status ENUM('succeeded','processing','rejected') NOT NULL,
    refund_amount DECIMAL(12,2) NOT NULL COMMENT '该退款申请金额，只有 succeeded 计入已退款',
    reason VARCHAR(80) NOT NULL,
    FOREIGN KEY (order_item_id) REFERENCES order_items(order_item_id),
    CHECK (refund_amount > 0),
    CHECK ((refund_status = 'succeeded' AND completed_at IS NOT NULL)
        OR (refund_status <> 'succeeded' AND completed_at IS NULL)),
    CHECK (completed_at IS NULL OR completed_at >= requested_at),
    INDEX idx_refunds_item (order_item_id),
    INDEX idx_refunds_completed (completed_at, refund_status)
) ENGINE=InnoDB;
