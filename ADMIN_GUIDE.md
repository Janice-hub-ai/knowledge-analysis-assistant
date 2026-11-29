# 管理工作台使用说明

当前页面按使用目的分开：

- [问答助手](http://localhost:8000/)：React 页面，提供提问、追问、知识库范围、文档导入、模型与 API 配置、历史记录、收藏及回答反馈。
- [独立管理后台](http://localhost:8501/)：Streamlit 页面，提供知识库管理、模型、提示词及诊断管理，仍可导入资料。
- 前台侧栏“管理工作台”在新标签页打开后台。后台“打开问答助手”返回问答入口。

## 后台页面

| 功能 | 用途 |
|---|---|
| 系统概览 | 知识库和组件配置摘要 |
| 数据浏览 | 文档分块、元数据、图片，删除与清空资料 |
| 文档导入 | 导入知识库资料 |
| 导入记录 | 导入阶段、耗时与处理详情 |
| 检索记录 | 语义/关键词检索、融合、重排及结果详情 |
| 评估面板 | 测试集、评估指标及历史 |
| 模型与服务 | 回答模型、向量模型、服务商、密钥与知识库配置 |
| 问答提示词 | Agent / 普通 RAG 模式、助手规则与回答风格，保存后下一轮问答生效 |

提示词独立地址：[问答提示词](http://localhost:8501/prompt)。它与 FastAPI 共用 `data/db/chat_history.sqlite3` 中的 `system_prompt`，保留已有设置，不迁移或覆盖原对话和收藏。“填入默认提示词”只填入编辑器，点击保存后才生效。

原前台 `/admin`、`/admin/data`、`/admin/ingestions`、`/admin/queries`、`/admin/evaluations`地址会通过 HTTP 302 跳转到对应后台页面。Vite 开发模式中，旧地址显示后台入口说明，不再挂载 React 管理表单。

## 启动与配置

问答服务继续使用已配置的后台常驻方式：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/manage_web.ps1 -Action Start
```

独立管理后台可通过以下命令启动：

```powershell
.\.venv\Scripts\python.exe scripts/start_dashboard.py --host 127.0.0.1 --port 8501
```

如后台地址变更，在启动问答服务前设置 `CHAT_ADMIN_URL`。它决定前台管理入口和旧地址的跳转目标；支持 HTTP/HTTPS，不接受脚本地址或嵌入凭据。后台返回问答助手的地址可通过 `CHAT_FRONTEND_URL` 配置。

前台通过“资源管理 → 知识库管理”（`/documents`）上传 PDF、TXT、MD 或 DOCX，每个文件最多 30 MB，每批最多 10 个文件。可下拉选择现有知识库，或通过“新建知识库”填写新标识。页面分为“文档导入”和“文档列表”，分别查看真实导入进度与已入库文档；完成后知识库列表自动更新，可返回问答。前台“模型与服务”（`/settings`）可选择服务商、填写模型名称和 API 地址、输入密钥、测试连接并保存。首页与对话页显示当前回答模型，保存后从下一轮问答生效。删除资料、问答提示词、追踪与评估等管理仍在独立后台。

前台展示问答、文档导入与模型 API 设置；原管理 API、数据及相关实现保留，避免丢失已有任务、历史和配置。当前平台仍为本机单人使用，无账号隔离。Ragas 评估仍需额外安装相应依赖。

## 验证

```powershell
.\.venv\Scripts\python.exe -m pytest tests/unit/test_dashboard_prompt.py tests/unit/test_web_admin.py tests/unit/test_web_api.py tests/e2e/test_dashboard_smoke.py -q
Set-Location frontend
npm test
npm run build
```

测试验证前台不再显示管理表单、后台入口在新标签页打开、旧管理地址跳转、后台提示词保存及前台问答读取同一设置，以及前台模型配置和连接测试。测试使用临时数据库，不更改真实提示词。

## 侧栏与最近对话

侧栏按工作区、资源管理、系统管理、最近对话排列。资源管理提供知识库管理和模型与服务；系统管理打开独立后台。最近对话位于最下方，独立滚动，默认加载 20 条，可逐页加载更早对话；历史记录保存在服务端，不因前端显示条数而清除。

## 知识库 Agent

网页默认启用 Qwen-Agent：每轮最多 3 次检索、5 次模型调用，使用最近 5 条历史消息。可在后台“问答提示词”切换为普通 RAG。沿用当前模型配置、知识库索引和系统提示词，详情及验收命令见 [Agent 使用说明](AGENT_README.md)。
