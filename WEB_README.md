# 知识问答助手网页

回答及收藏支持“下载 Word”，导出原报告正文、可编辑表格和引用说明，详见 [Word 导出说明](WORD_EXPORT_README.md)。

已增加“数据源管理”，支持 Qwen-Agent 直接连接 MySQL 只读取数、展示查询表格与图表、生成网页分析报告；配置及边界见 [SQL 分析说明](SQL_ANALYSIS_README.md)。无需 DBHub 或 MCP。

React + TypeScript 页面通过 FastAPI 调用现有混合检索、重排和 LLM，展示问答、文档导入、模型与 API 配置、历史与收藏。侧栏“管理工作台”在新标签页打开 [独立后台](http://localhost:8501/)，前台可直接导入文档和配置模型 API；问答提示词及追踪评估在后台完成。详见 [管理说明](ADMIN_GUIDE.md)。网页问答不需要 MCP 服务。

网页默认已接入 Qwen-Agent，可自主换词、多次检索知识库；Agent 使用最近 5 条历史消息。后台“问答提示词”页面可以保存问答模式并切回普通 RAG，详见 [Agent 使用说明](AGENT_README.md)。

## 本机启动

日常使用推荐启用后台常驻。配置一次后，登录 Windows 时自动启动，关闭终端或 Codex 不会停止网页后端；HTTP 工作进程异常退出会自动重新启动：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/manage_web.ps1 -Action Install
```

此命令只在当前用户的 Windows 启动文件夹创建一个 `Knowledge Assistant.lnk` 快捷方式，不修改系统服务或全局执行策略。之后直接打开 [知识问答助手](http://localhost:8000/)，无需每次手动连接后端。

后台管理命令（项目根目录运行）：

```powershell
# 查看后台状态
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/manage_web.ps1 -Action Status
# 手动启动或停止；重复启动不会创建多个守护进程
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/manage_web.ps1 -Action Start
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/manage_web.ps1 -Action Stop
# 取消登录自启动，不影响当前已运行进程
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/manage_web.ps1 -Action Uninstall
```

日志位于 `logs/web-supervisor.log` 和 `logs/web-worker.log`。网页遇到网络断连时会自动检测恢复并重新读取数据，保留草稿；不会自动重复提交模型问题。该方式适用于电脑处于开机、已登录且未休眠的本机使用。

### 首次安装与命令行开发启动

要求：Python 3.10+、Node.js 20.19+ 或 22.12+，已完成项目模型配置。

在项目根目录运行：

```powershell
# 安装到项目现有虚拟环境
.\.venv\Scripts\python.exe -m pip install "fastapi>=0.115,<1" "uvicorn>=0.30,<1" "mcp>=1,<2"

# 安装并构建前端
Set-Location frontend
npm ci
npm run build
Set-Location ..

# 同时提供网页和 API
.\.venv\Scripts\python.exe scripts/start_web.py
```

打开 [知识问答助手](http://localhost:8000/)。保持启动命令所在终端运行，按 Ctrl+C 停止。可通过 `--port 8001` 更换端口。

已有知识库会自动显示在下拉框中。没有资料时，点击前台“资源管理 → 知识库管理”，选择现有知识库，或通过“新建知识库”使用新标识；在“文档导入”页签上传 PDF/TXT/MD/DOCX，入库后在“文档列表”核对。导入成功后知识库自动更新，点击“返回问答”即可提问；后台也保留导入入口。模型和向量服务可在前台“模型与服务”设置，支持选择服务商、填写模型、API 地址与密钥、测试连接和保存；后台也保留此设置。问答规则在后台“问答提示词”设置。提示词继续使用原历史库中的记录，保存后下一轮问答生效。

启动独立后台：

```powershell
.\.venv\Scripts\python.exe scripts/start_dashboard.py
```

独立后台地址为 [localhost:8501](http://localhost:8501/)。前台的旧管理页面地址会跳转到后台对应页面；`/documents` 和 `/settings` 分别为前台文档导入与模型设置页。

若后台使用其他地址，在启动网页服务前设置：

```powershell
$env:CHAT_ADMIN_URL = "http://localhost:8502/"
```

模型、密钥和检索参数沿用现有服务端配置。通过网页更新的密钥只写入本机 `.env.local`，接口不会返回密钥，保存后密码输入框清空。不要把模型密钥放入 `VITE_*` 环境变量。

侧栏依次为工作区、资源管理、系统管理和底部最近对话。最近对话默认加载 20 条，可在列表内继续加载更早记录；全部记录仍在“历史记录”中持久保存。

## 开发

分别在两个终端运行：

```powershell
# 项目根目录：API
.\.venv\Scripts\python.exe scripts/start_web.py --reload
```

```powershell
# frontend 目录：页面热更新，代理 /api 到本机 8000 端口
npm run dev
```

访问 [localhost:5173](http://localhost:5173/)。前端正式构建产物位于 `frontend/dist`，由 FastAPI 托管；开发源文件和构建结果之间的切换不需要修改 API 地址。

## 数据与限制

- 历史库继续使用 `data/db/chat_history.sqlite3`，首次启动时自动执行增量迁移，保留原消息 ID、引用、收藏和反馈。
- 旧对话尚未绑定知识库，继续提问前需要选择并确认一次；绑定后固定使用该知识库。
- 同一对话同时只允许一个生成请求。成功请求按 `request_id` 去重；失败请求不写入问答历史，可使用同一请求 ID 重试。
- 正常关停后历史和收藏仍然保留。服务异常重启时，会把尚未完成的请求标记为失败，允许重试。进程崩溃时无法保证外部模型提供商尚未处理请求，重试可能重新计费。
- 每份历史数据库只运行一个网页服务实例，启动脚本使用单 worker。不要让多个独立网页进程共用该数据库。
- 默认仅监听 `127.0.0.1`，无账号与用户隔离，用于个人本机使用。浏览器草稿保存在当前标签页的 sessionStorage，历史记录保存在服务端。
- 回答一次性完整返回；不提供流式生成、深度思考开关、全库跨集合检索或原文预览。
- 引用展示文件名、可用页码与片段，不向网页返回服务器来源路径、检索分数或内部 metadata。
- MCP SDK 约束为 `>=1,<2`，与项目原有 MCP 服务接口保持兼容；HTTP 问答入口不导入 MCP 模块。

## API

服务启动后可查看 [交互接口文档](http://localhost:8000/docs) 和 [OpenAPI JSON](http://localhost:8000/openapi.json)。统一前缀 `/api/v1`，使用 JSON。

| 方法 | 路径 | 请求或用途 |
|---|---|---|
| GET | `/health` | 服务状态、后台地址 |
| GET | `/collections` | 非空集合列表、默认集合 |
| POST | `/conversations` | `{"collection":"集合名称"}` |
| GET | `/conversations` | `q` 标题搜索；`page` 默认 1；`limit` 默认 20，最大 100 |
| GET | `/conversations/{id}` | 对话信息及带稳定 ID 的完整消息 |
| PATCH | `/conversations/{id}` | `title` 修改标题；`collection` 仅用于绑定旧对话 |
| DELETE | `/conversations/{id}` | 同时删除关联消息、反馈、收藏和请求记录 |
| POST | `/conversations/{id}/messages` | `{"question":"问题","request_id":"唯一请求标识"}` |
| PUT | `/messages/{id}/feedback` | `{"value":"like"}`、`"dislike"` 或 `null` |
| PUT | `/messages/{id}/favorite` | `{"is_favorite":true}` 或 `false` |
| GET | `/favorites` | `page`、`limit` 分页 |
| GET | `/settings` | 当前模型配置、服务商选项、密钥配置状态、默认知识库 |
| PUT | `/settings/llm` | 保存回答模型；支持 `provider`、`model`、`base_url`、`api_key`、Azure 字段、`temperature`、`max_tokens` |
| PUT | `/settings/embedding` | 保存向量模型；支持服务商、模型、地址、`dimensions`、密钥与 Azure 字段 |
| POST | `/settings/{component}/test` | 使用未保存的输入测试 LLM 或 Embedding；不持久化输入 |
| PUT | `/settings/knowledge` | `{"collection_name":"知识库标识"}`，保存默认知识库 |
| POST | `/ingestions` | multipart 文件字段 `file`、集合字段 `collection`，返回 202 和任务 |
| GET | `/ingestions` | 最近 30 个导入任务及进度 |
| GET | `/ingestions/{id}` | 单个任务状态；重启中断的任务标记为失败，可重新上传 |
| GET | `/documents` | 按 `collection` 查看已导入文档及文本块数量 |
| DELETE | `/documents/{id}` | 按 `collection` 和文档哈希移除资料及索引 |

提问响应含 `conversation_id`、`request_id`、`elapsed_ms`、`user_message`、`assistant_message`。消息包含 `id`、`role`、`content`、`sources`、`created_at`、`feedback`、`is_favorite`。

每个来源包含 `index`、`chunk_id`、`file_name`、`page`、`text_snippet`，缺失页码为 `null`。

错误统一为 `{"code":"错误类型","message":"可读提示","request_id":"请求标识"}`。常见状态：422 输入或集合无效，404 对话或消息不存在，409 对话忙或请求 ID 冲突，503 模型或知识库暂时不可用。

## 验证

```powershell
.\.venv\Scripts\python.exe -m pip install pytest pytest-asyncio pytest-mock httpx
New-Item -ItemType Directory -Path data\test-temp -Force | Out-Null
.\.venv\Scripts\python.exe -m pytest tests/unit/test_web_api.py tests/unit/test_chat_retrieval.py tests/unit/test_response_builder.py tests/integration/test_query_trace.py tests/integration/test_mcp_server.py --basetemp=data/test-temp/web

Set-Location frontend
npm test
npm run build
```

后端自动化测试使用临时 SQLite 数据库和确定性的模型替身，覆盖迁移、持久化、上下文隔离、并发、去重、失败回滚、反馈收藏、SPA 回退及 MCP 兼容性。前端测试覆盖真实请求等待、输入法、草稿重试、来源定位和 Markdown 安全渲染。

另提供调用真实模型的可选验收脚本，需先启动网页后端：

```powershell
# 使用现有资料
.\.venv\Scripts\python.exe scripts/smoke_web.py --question "你要核验的问题"

# 无资料时，创建独立的临时样例集合，完成后自动清理
.\.venv\Scripts\python.exe scripts/smoke_web.py --seed-sample
```

样例验收会实际调用当前配置的 Embedding、可选重排及 LLM，产生相应服务调用费用；不会改写现有集合或模型配置。脚本创建的对话、收藏和样例集合会在结束时清理，追踪日志保留。

网页上传和模型设置的回归测试：

```powershell
.\.venv\Scripts\python.exe -m pytest tests/unit/test_web_management.py tests/unit/test_document_manager.py tests/unit/test_pipeline_progress.py tests/unit/test_web_api.py tests/unit/test_chat_retrieval.py
# 可选：实际调用当前模型，验证网页上传、入库、问答和删除；清理自身样例，不改模型配置
.\.venv\Scripts\python.exe scripts/smoke_management.py
```

当前入库完整性记录按文件内容去重，同一文件重复上传到同一知识库会跳过；相同内容导入另一个知识库会提示使用原知识库或先移除原文档。TXT/MD 支持 UTF-8 与常见中文编码；DOCX 读取正文及表格文本。
