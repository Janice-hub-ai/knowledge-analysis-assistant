# 基础知识库 Agent

可选 MySQL 工具已接入：在前台“数据源管理”绑定知识库并启用后，该知识库 Agent 增加表结构搜索与只读 SQL；未启用时仍为以下知识库模式。SQL 模式的工具、次数限制与验收见 [SQL 分析说明](SQL_ANALYSIS_README.md)。

网页问答默认使用 Qwen-Agent 0.0.34，由模型根据问题自主组织检索词、调用当前知识库、按需换词继续查找，并输出带来源引用的回答。仍复用原向量库、BM25、重排、历史库和模型配置，不重新导入资料或启动 MCP。

## 使用与模式切换

- 打开 [问答助手](http://localhost:8000/)，选择知识库后照常提问。
- 问题不明确时，先结合当前对话与资料理解，仍缺少关键条件则询问用户。允许跨文档比较和连续追问。
- 在 [后台问答提示词](http://localhost:8501/prompt) 的“问答模式”选择 Agent 或普通 RAG，然后点击“保存问答模式”。下一轮生效，不影响正在执行的请求。
- 已有系统提示词继续使用。模式设置保存在原 SQLite `app_settings.chat_mode`；缺省为 `agent`，不会覆盖旧提示词或消息。
- 前台“模型与服务”继续控制模型、API 地址、密钥和默认知识库。当前 DeepSeek Flash 配置保持原样；新增通义千问回答模型选项，默认兼容接口为 `https://dashscope.aliyuncs.com/compatible-mode/v1`，密钥使用 `DASHSCOPE_API_KEY`。

Qwen-Agent 是执行框架，回答模型可以使用当前 DeepSeek，或切换到百炼 Qwen、OpenAI/兼容服务、Azure、Ollama。需要模型及服务支持原生工具调用；不兼容时明确返回错误，不静默换模型或切回普通 RAG。实际模型验收覆盖 DeepSeek Flash 与百炼 `qwen-plus`；其他服务商连接参数通过适配层支持，未逐一做真实模型验收。

## 上下文、工具与上限

- Agent 每轮使用最近 **5 条有效历史消息**；普通 RAG 保留最近 8 条历史消息和最近 2 个用户问题的检索上下文策略。
- 首版只开放 `search_knowledge(query)`。知识库从对话读取，模型不能指定其他集合或服务器路径。
- 每轮最多 **3 次实际检索、5 次 Agent 决策/生成模型调用**。检索内部的 Embedding 与可选重排调用沿用原配置，单独计入其服务用量。重复检索词复用本轮缓存；检索达到上限或进入第 5 次模型调用时，关闭继续调用工具，要求模型收尾。
- 单次模型 HTTP 请求超时为 60 秒，模型客户端与 SDK 适配层均不自动重试。整轮耗时可能包含多次模型及检索调用；前台持续显示真实等待时间。
- 每次检索最多返回当前配置允许的前 5 个结果，每个片段正文最多 2000 字符。按 chunk ID 去重后统一编号，保留文件名、可用页码和摘要。
- 事实性回答必须有本轮真实检索证据及有效引用。澄清和依据不足可以没有来源。失败请求不写入正常问答历史，可沿用同一请求 ID 重试。

SQL、表格分析、联网、代码执行、报告导出、跨对话长期记忆均未启用。无需安装 Docker、SDK GUI 或 SDK 自带 RAG。Qwen-Agent 核心导入实际依赖 NumPy、SoundFile，因此将它们作为显式运行依赖补齐；并未开放音频工具。

## 接口与追踪

原消息请求、回答响应和来源字段保持兼容。SDK 的工具消息和最终 JSON 协议仅在后端使用，前台与历史只保存用户问题和可阅读的最终回答。

新增接口：

| 方法 | 路径 | 内容 |
|---|---|---|
| GET | `/api/v1/admin/chat-mode` | `{"mode":"agent"}` 或 `{"mode":"rag"}` |
| PUT | `/api/v1/admin/chat-mode` | 使用同样 JSON 保存模式；其他值返回 422 |

请求 ID 的成功重放仍返回已保存结果，即使模式已经切换，也不会再次调用模型。

`logs/traces.jsonl` 中整轮追踪标记 `operation=agent_run`，记录模式、请求 ID、对话 ID、模型调用次数及检索次数；阶段为 `agent_model`、`agent_search`、`agent_search_cache`。每个实际检索仍写入原有混合检索追踪，附加 `agent_run_id` 和 `agent_step` 便于关联。后台检索记录可以查看这些追踪。

常见错误：`RETRIEVAL_FAILED`（检索故障）、`AGENT_MODEL_FAILED`（模型调用或工具协议不兼容）、`TOOL_CALL_INVALID`（工具或参数无效）、`EMPTY_ANSWER`、`AGENT_PROTOCOL_ERROR`、`INVALID_CITATIONS`、`UNGROUNDED_ANSWER`、`AGENT_LIMIT_REACHED`。浏览器只收到可理解的提示及请求 ID，不输出内部推理、异常栈、密钥或服务器路径。

## 安装、验证与运行

已验证 Python 3.14.8 下的安装、导入和工具执行。手动补齐依赖可使用：

```powershell
.\.venv\Scripts\python.exe -m pip install "qwen-agent==0.0.34" "soundfile>=0.13,<0.14" "numpy>=2.0"
.\.venv\Scripts\python.exe -m pytest tests/unit/test_knowledge_agent.py tests/unit/test_agent_mode.py tests/unit/test_chat_retrieval.py tests/unit/test_web_api.py tests/unit/test_web_management.py tests/unit/test_dashboard_prompt.py tests/e2e/test_dashboard_smoke.py -q
```

可选真实模型验收，需运行网页服务并配置模型密钥：

```powershell
# 当前模型和百炼 Qwen，实际调用模型；不改写当前模型设置
.\.venv\Scripts\python.exe scripts/smoke_agent.py --provider both
# 同时验证已部署 HTTP Agent 和请求重放
.\.venv\Scripts\python.exe scripts/smoke_agent.py --provider current --http
```

脚本创建唯一临时知识库，验证单次检索、两次检索、跨文档引用，并清理自身文档、任务、集合和索引。会产生对应模型调用费用，执行追踪保留，不修改既有资料、提示词或模型配置。

修改代码后重新构建前端并更新常驻服务：

```powershell
Set-Location frontend
npm test
npm run build
Set-Location ..
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/manage_web.ps1 -Action Stop
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/manage_web.ps1 -Action Start
```

Agent 异常时，可从后台切回普通 RAG。也可直接调用：

```powershell
Invoke-RestMethod -Method Put -Uri http://localhost:8000/api/v1/admin/chat-mode -ContentType application/json -Body '{"mode":"rag"}'
```
