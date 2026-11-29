# MySQL 取数与知识库分析报告

现有 React + FastAPI + Qwen-Agent 直接连接 MySQL，不引入 DBHub、MCP 服务、独立分析模型或代码执行器。SQL 负责计算，知识库解释业务口径，模型组织回答和报告。

## 开始使用

1. 保留 MySQL 服务运行；在 Navicat 完成 `docs/sql_demo/README.md` 的模拟数据及只读账号准备。
2. 在“知识库管理”导入 `docs/sql_demo/指标口径与字段说明.md`，例如放入 `shop_analysis_demo`。
3. 打开前台 **数据源管理**：<http://localhost:8000/datasource>。
4. 填写主机、实际端口、数据库 `rag_demo_shop`、只读用户名 `rag_demo_reader` 及本机密码。
5. 绑定指标文档所在知识库，保留五张开放表，点击“测试连接”，再“保存并启用”。密码不会返回浏览器；保存后输入框清空，留空保留同一主机/端口/账号的密码。
6. 后台“问答提示词”页面的问答模式需为 **Agent**。在新对话选择绑定的知识库后提问。

数据源只对绑定的知识库生效。其他知识库仍使用原有知识问答工具；普通 RAG 模式不使用 SQL。已有对话、收藏、反馈和请求去重逻辑保持，SQL 查询证据一起存入消息来源 JSON，因此刷新、历史和收藏仍能查看原查询依据。

样例时间固定为 2025-11 至 2026-10；不要用“上个月”期待自动查询 2026 年 10 月。Agent 会收到当前北京时间并据此处理相对日期。

## 可直接尝试

- “2026 年 10 月各品类净销售额是多少？采用支付归属口径。”
- “对比 2026 年 9 月和 10 月的净销售额，按品类分解变化，生成一份分析报告。”
- “2026 年 10 月实际完成的退款，与归属于该月支付订单的退款有何不同？”
- “最近经营怎么样？”——缺少时间范围和指标时应先澄清，不自动套用演示月份。

回答中的 `[编号]` 可以定位到参考资料或 SQL 查询。SQL 证据包含执行时间、结果表、实际执行 SQL；适合展示的非负数值结果可选择指标查看本地柱状图。图表不上传第三方渲染服务。报告支持复制、收藏及 Word 下载；Word 首版包含正文、可编辑表格和引用说明，详见 [Word 导出说明](WORD_EXPORT_README.md)。

## 工具和执行边界

| 项目 | 实现 |
|---|---|
| describe_database | 搜索开放表名和注释；每次至多读取 5 张表的字段和外键，每轮至多 4 次；搜索最多返回 20 项 |
| query_database | 单条 SELECT / 非递归 WITH SELECT；必须先查看所引用表结构，每轮至多 4 次 SQL 尝试；相同成功查询复用结果 |
| 开放范围 | 单个 MySQL 数据源绑定一个知识库，最多配置 100 张开放表；默认五张演示表 |
| SQL 校验 | sqlglot 解析与作用域解析；拒绝多语句、系统/跨库引用、写入、锁、变量、递归 CTE、注释/提示及非白名单函数 |
| 账号 | 保存、测试及执行查询时检查 SHOW GRANTS，只接受直接 USAGE/SELECT 授权，不接受角色、写权限或授权转授 |
| 数据库会话 | 只读事务，服务端 SELECT 执行超时 10 秒，连接超时 5 秒，读超时 15 秒，元数据锁等待 5 秒；最多 2 个同时使用的连接 |
| 结果限制 | 最多 200 行、30 列、约 48KB 数据；查询自动加上最多 201 行的探测上限；超出时明确标记不完整 |
| 精度 | 数据库 DECIMAL 以字符串传递并保存，避免金额经浮点转换丢失精度；图表缩放使用浏览器数值，原表保留精确文本 |
| Agent 上限 | SQL 开启时每轮最多 10 次模型调用；知识库检索仍最多 3 次；未开启 SQL 时仍为原 5 次模型调用 |

截断结果不得作为完整报告依据，应改为 SQL 汇总或缩小范围。空结果、无资料、SQL 校验失败、字段/语法错误、超时和连接故障分开处理。可修正的查询错误只以安全提示返回 Agent，在限额内重试；连接故障立即终止，失败不保存为正常问答。

行数限制不能降低所有查询的扫描成本，执行超时也不是严格资源隔离。首版面向个人本机演示；连接真实业务系统前应使用只读副本/分析库、合适索引与权限，并按业务补充表粒度、时间及指标说明。没有通用机制能证明任意模型报告的数字和因果结论全部正确，应核对 SQL 与业务口径。

SQL 函数白名单是有意收窄的；不支持的函数会收到 SQL_NOT_ALLOWED，不会退回不受限执行。增加数据库或更多表时可扩充元数据搜索与指标目录，不能一次把整个企业数据库结构塞入提示词。

## 本机凭据

非敏感配置与加密密码存入现有 SQLite 的 `app_settings.mysql_source`。加密密钥文件为 `data/secrets/mysql.key`；Windows 使用当前用户 DPAPI 保护密钥，其他系统按 0600 创建密钥文件。该文件与 SQLite 都属于本机运行数据，不提交 Git。

密钥和历史库需要配套保存；Windows 保护的密钥还依赖当前操作系统用户。对外分发时提供源码、模拟数据生成脚本和说明，由使用者在自己的环境中配置连接。

## HTTP API

| 方法 | 路径 | 行为 |
|---|---|---|
| GET | /api/v1/datasource | 返回配置及 password_configured，不返回密码或密文 |
| POST | /api/v1/datasource/test | 验证连接、直接只读授权与开放表，不保存 |
| PUT | /api/v1/datasource | 验证后加密保存；enabled=true 时必须绑定已存在知识库 |
| POST | /api/v1/datasource/disable | 停用并保留本机配置，下一轮问答生效 |

配置请求含 `enabled`、`host`、`port`、`database`、`username`、`password`、`collection`、`allowed_tables`。网页不向外暴露任意 SQL 执行接口，工具仅由服务端 Agent 使用。

来源对象沿用 index/chunk_id/file_name/page/text_snippet；SQL 来源额外携带 kind=sql、sql、columns、rows、row_count、truncated、queried_at、elapsed_ms、status、tables。普通知识库来源格式不变。

## 安装、测试与运行

新增依赖：`pymysql[rsa]>=1.2.4,<2`、`sqlglot==30.35.0`；RSA 依赖同时提供凭据加密使用的 cryptography。

```powershell
.\.venv\Scripts\python.exe -m pip install -e .
.\.venv\Scripts\python.exe -m pytest tests/unit/test_sql_service.py tests/unit/test_sql_agent.py tests/unit/test_datasource_api.py tests/unit/test_knowledge_agent.py tests/unit/test_web_api.py tests/unit/test_agent_mode.py -q
```

前端在 frontend 目录运行 `npm test` 与 `npm run build`。沿用 `scripts/manage_web.ps1 -Action Stop` / `Start` 更新常驻后端；默认仅监听本机 8000，不需要 MCP 服务进程。

自动测试覆盖 SQL 边界、精确金额、截断、权限、密码保存、Agent 工具链、预算、来源编号、知识库隔离、HTTP 去重/失败历史及前端表单与结果展示。真实 MySQL 和真实模型的端到端验证必须在本机连接配置完成后运行；模型替身通过不等于真实数据库已联通。

配置完成后的真实验收命令：`.\.venv\Scripts\python.exe scripts/smoke_sql_agent.py`。只读对账 12 个月的演示数据，并调用当前模型完成取数、报告和请求重放验证；保留一条命名为“SQL 功能验收（模拟数据）”的对话供检查。只有使用默认演示数据时才适用其中的固定金额基准。

参考：[PyMySQL 连接参数](https://pymysql.readthedocs.io/en/latest/modules/connections.html)、[MySQL SELECT 超时](https://dev.mysql.com/doc/refman/8.0/en/optimizer-hints.html)、[MySQL 只读事务](https://dev.mysql.com/doc/refman/8.0/en/set-transaction.html)。
