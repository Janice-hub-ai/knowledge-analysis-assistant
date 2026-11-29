# 用 Navicat 准备知识库 Agent 的 SQL 演示数据

这是 SQL 分析的数据准备包。生成器不连接数据库、不读取连接密码，也不修改已有知识库、模型设置或网页服务。完成本说明后，在前台“数据源管理”配置只读连接并绑定知识库，才能启用 SQL 查询；详见 [SQL 分析使用说明](../../SQL_ANALYSIS_README.md)。

## 1. 先确认 MySQL 连接

打开 Navicat，双击你已有的 MySQL 连接。如果还没有连接，使用“连接 → MySQL”，名称自定，主机通常为 `127.0.0.1`、端口通常为 `3306`，填写你本机的用户名和密码，点击“测试连接”。如果原来使用其他端口，以实际配置为准。

连接后，新建查询并运行：

```sql
SELECT VERSION() AS server_version, CURRENT_USER() AS current_account;
```

服务端版本以这条查询返回的结果为准。建表要求 MySQL 8.0.16+，自动生成只读账号密码要求 8.0.18+。不要把连接密码发到聊天里。

## 2. 导入仓库附带的合成数据

在左侧对 **MySQL 连接名称**点右键，选择“运行 SQL 文件”（不同版本可能叫“运行 SQL 脚本”）：

```text
examples/sql_demo/IMPORT_DEMO.sql
```

选择 UTF-8，关闭“遇到错误继续运行”/启用遇错停止。脚本会自行建立并切换到独立数据库 `rag_demo_shop`。完成后刷新连接，展开这个库，应看到 customers、products、orders、order_items、refunds 五张表。

脚本没有 DROP、TRUNCATE 或覆盖逻辑；**不要重复导入**。若提示库或表已存在，停止并检查，不能勾选忽略错误继续导入。MySQL DDL 不与后续数据一起回滚；导入中断时先查看库内状态，不要直接重跑。若存在同名既有库，请先反馈，不要删除它。

默认固定种子生成结果：1500 个虚构用户、100 个商品、10000 个订单、25063 条订单明细、1309 条退款申请，含部分退款与跨月退款。数据时间固定为 2025 年 11 月至 2026 年 10 月，快照为 2026-11-01 00:00:00 北京时间。

## 3. 检查导入结果

在 Navicat 新建查询，打开并执行：

```text
docs/sql_demo/02_validate.sql
```

第一组结果是五张表行数，应与 `examples/sql_demo/expected_results.json` 的 counts 相同；第二组所有 bad_rows 都应为零。

然后执行 `docs/sql_demo/03_analysis_examples.sql`。第一组月度支付归属净销售额应与同一 JSON 中 payment_cohort_monthly 逐月一致。后两组展示品类变化分解和现金期退款，便于体会口径差异。

## 4. 创建后续 Agent 使用的只读账号

使用有建用户和授权权限的管理员连接，执行：

```text
docs/sql_demo/04_readonly_user.sql
```

第一条语句会生成 `rag_demo_reader` 的随机密码，在 Navicat 对应结果页中显示。先在本机妥善保存，再执行后续授权语句。最后的 SHOW GRANTS 应只包含 USAGE 和这五张表的 SELECT 权限。新用户不存在时 CREATE USER 才能成功；如已存在，停止检查，不要忽略该错误。

在 Navicat 再新建一个连接：

| 配置项 | 值 |
|---|---|
| 名称 | RAG 演示只读 |
| 主机 | 与现有连接一致，本机通常为 127.0.0.1 |
| 端口 | 与现有连接一致，通常为 3306 |
| 用户名 | rag_demo_reader |
| 密码 | 本机生成的密码 |
| 默认数据库 | rag_demo_shop |

账号只允许从 localhost 连接，供同机服务使用。如果你的数据库实际在虚拟机、Docker 或另一台电脑，先确认部署方式，不能直接放宽为任意来源 `%`。

用新连接运行：

```sql
SELECT CURRENT_USER();
SHOW GRANTS;
SELECT COUNT(*) AS order_count FROM rag_demo_shop.orders;
```

后续 Agent 只使用这个只读连接，不使用 root。SELECT 授权负责数据库写入隔离；后续还需由查询工具限制超时、结果大小与可用 SQL，不在本阶段开放任意执行。

## 5. 准备 RAG 中的业务说明

将 `docs/sql_demo/指标口径与字段说明.md` 导入一个单独的知识库，例如 `shop_analysis_demo`，便于后续 Agent 查询字段及业务定义。**不要把上万行 SQL 数据文件导入知识库**；数字留在 MySQL 中查询。

这一步会调用现有文档入库和 Embedding 服务，按你原来的模型配置运行。准备好后，到前台“数据源管理”配置 MySQL，绑定这个知识库并保存启用，即可使用 SQL 工具、结果表、图表和网页分析报告。

## 重新生成样例（可选）

项目根目录运行，无需新增 Python 依赖：

```powershell
.\.venv\Scripts\python.exe scripts/prepare_sql_demo.py --output data/sql_demo_new
```

生成器使用固定随机种子 20261129，生成前检查金额和关联关系。仓库附带的样例在 `examples/sql_demo/`；重新生成时使用新的输出目录，已有文件不会被覆盖。导入的数据库名仍为 rag_demo_shop，不能将多份样例叠加导入同一库。

## 本包验证范围

生成器检查了支付金额与明细合计、外键关系、注册/支付/退款时间、退款不超实付；自动测试还检查固定种子、月度汇总与 SQL 插入后的金额对账。真实 MySQL 导入、服务端约束和账号授权需在你的 Navicat 连接中完成验证，不能以生成成功代替。

MySQL 官方参考：[CREATE USER](https://dev.mysql.com/doc/refman/8.0/en/create-user.html)、[GRANT](https://dev.mysql.com/doc/refman/8.0/en/grant.html)。
