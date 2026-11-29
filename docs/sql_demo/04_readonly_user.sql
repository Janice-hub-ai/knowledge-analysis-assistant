-- Run ONCE as a MySQL administrator, AFTER import succeeds.
-- MySQL 8.0.18+: the first statement RETURNS a generated password.
-- Save it locally from Navicat's result tab; do not send it to chat or commit it.
-- Stop on error. If this account exists already, inspect it instead of ignoring the error.
CREATE USER 'rag_demo_reader'@'localhost' IDENTIFIED BY RANDOM PASSWORD;

-- Explicit table grants avoid wildcard interpretation of underscores in database grants.
GRANT SELECT ON rag_demo_shop.customers TO 'rag_demo_reader'@'localhost';
GRANT SELECT ON rag_demo_shop.products TO 'rag_demo_reader'@'localhost';
GRANT SELECT ON rag_demo_shop.orders TO 'rag_demo_reader'@'localhost';
GRANT SELECT ON rag_demo_shop.order_items TO 'rag_demo_reader'@'localhost';
GRANT SELECT ON rag_demo_shop.refunds TO 'rag_demo_reader'@'localhost';
SHOW GRANTS FOR 'rag_demo_reader'@'localhost';

-- No FLUSH PRIVILEGES is needed for CREATE USER / GRANT.
-- Future Agent connections must use this account, never the importing administrator.
