# 知问 · 知识问答与智能分析平台

基于 RAG 的知识问答平台，提供 React 问答页面、FastAPI 服务和独立的 Streamlit 管理后台。支持文档入库、混合检索、来源引用、链路追踪与效果评测，并通过 Qwen-Agent 扩展多次检索、MySQL 只读分析和 Word 报告导出。

## 功能

| 模块 | 能力 |
| --- | --- |
| 文档处理 | PDF、TXT、Markdown、DOCX 导入，解析、切分、可选内容增强、向量化与索引管理 |
| 检索 | 向量检索、BM25、RRF 融合及可选重排 |
| 问答 | 多轮对话、来源引用、历史记录、收藏与反馈 |
| Agent | 按问题组织检索词、按需多次检索，后台可切换普通 RAG |
| 数据分析 | 绑定 MySQL 数据源，查看表结构、执行受限只读查询、展示查询依据 |
| 报告 | Markdown 正文、数据表格、引用说明及可编辑 Word 导出 |
| 管理后台 | 文档管理、模型配置、问答提示词、入库与查询追踪、评估面板 |
| 评测 | Custom 检索指标与可选 Ragas 评估，支持测试集与结果记录 |
| MCP | 保留原有 MCP 工具接口；网页和 Agent 问答无需启动 MCP 服务 |

## 架构

```text
React 网页 → FastAPI → 普通 RAG / Qwen-Agent
                        ├─ RetrievalService
                        │    └─ Dense + BM25 → RRF → 可选重排 → 引用
                        ├─ 模型服务
                        ├─ 可选 MySQL 只读工具
                        └─ SQLite 对话存储与 Word 导出

文档导入 → 解析 → 切分 → 可选增强 → Embedding → Chroma + BM25
                                  ↓
                         入库 / 查询追踪与评测
                                  ↓
                         Streamlit 独立管理后台
```

## 本机运行

首次使用见 [开始使用](开始使用.md)。仓库文件范围见 [提交清单](提交清单.md)。

需要 Python、Node.js 和可调用的模型服务。模型配置包含回答模型与向量模型；SQL 分析另需 MySQL 数据源。具体版本和配置要求见 [网页运行说明](WEB_README.md)。

在项目根目录首次安装：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
```

构建前端：

```powershell
Set-Location frontend
npm ci
npm run build
Set-Location ..
```

分别在两个终端启动：

```powershell
# 问答网页与 HTTP API
.\.venv\Scripts\python.exe scripts/start_web.py
```

```powershell
# 独立管理后台
.\.venv\Scripts\python.exe scripts/start_dashboard.py
```

| 入口 | 默认地址 |
| --- | --- |
| 问答网页 | http://localhost:8000/ |
| 管理后台 | http://localhost:8501/ |
| HTTP API 文档 | http://localhost:8000/docs |

首次使用时，在前台“模型与服务”配置回答模型和向量模型，测试连接并保存，再通过“知识库管理”导入资料。已有文档使用的向量模型不能直接更换；需要先处理既有索引。问答提示词、追踪和评测在独立后台操作。

本机默认入口用于单人使用，仅监听本机。运行时需要保持后端进程在线。Windows 常驻启动方式见 [网页运行说明](WEB_README.md)。

## 评测与验证

评测面板支持查看测试集、运行评估和比较记录。Custom 指标包含 Hit Rate 与 MRR；Ragas 指标需要对应依赖与模型服务。测试集的预期来源或文本块标注需要与实际知识库对应，示例文件不能直接视为项目效果结论。

```powershell
# 问答接口、检索与 Agent 的确定性回归测试
.\.venv\Scripts\python.exe -m pytest tests/unit/test_web_api.py tests/unit/test_chat_retrieval.py tests/unit/test_knowledge_agent.py
```

```powershell
# 前端测试
Set-Location frontend
npm test
```

真实模型验收会调用所配置的模型服务，并产生对应费用。执行方法与数据清理规则见各模块说明。

## 文档

- [系统架构](docs/ARCHITECTURE.md)
- [网页安装、启动与 HTTP API](WEB_README.md)
- [管理后台与评测入口](ADMIN_GUIDE.md)
- [知识库 Agent](AGENT_README.md)
- [MySQL 只读分析](SQL_ANALYSIS_README.md)
- [SQL 样例数据与指标说明](docs/sql_demo/README.md)
- [Word 报告导出](WORD_EXPORT_README.md)
- [提交文件清单](提交清单.md)

## 数据与配置

API Key、数据库密码与真实业务资料应保存在本机。网页配置的模型密钥写入本机 `.env.local`，不会通过配置接口返回。不要把凭据放入 `VITE_*` 变量或前端代码。

`data/` 和 `logs/` 保存运行数据，不作为源码发布。演示使用的 SQL 数据为模拟数据，字段和指标以配套说明为准。

## 来源

本项目基于 [Modular RAG MCP Server](https://github.com/jerry-ai-dev/MODULAR-RAG-MCP-SERVER) 扩展，保留原有模块化 RAG、MCP、管理与评测实现，并增加网页问答、Agent、SQL 分析与报告导出能力。代码许可信息以原项目及各依赖的许可为准。
