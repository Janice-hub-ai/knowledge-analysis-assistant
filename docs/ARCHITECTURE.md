# 系统架构

## 入口

React 前端由 FastAPI 托管，默认端口 8000。Streamlit 独立后台默认端口 8501，提供模型、提示词、文档、追踪和评测管理。网页通过 HTTP 调用业务服务，无需启动 MCP 服务；原有 MCP 工具仍保留为独立接入方式。

## 文档入库

`src/web/management.py` 接收文件并建立后台任务。`src/ingestion/pipeline.py` 组织解析、切分、可选增强、Embedding 和存储。文档使用内容摘要去重，向量存入 Chroma，关键词索引存入 BM25；文件、索引、入库记录均在本机 `data/` 下。

## 检索与生成

`src/core/query_engine/retrieval_service.py` 提供协议无关的混合检索、RRF 融合、可选重排和引用整理。普通 RAG 与 Qwen-Agent 复用该服务。Agent 根据对话上下文组织检索词，受模型调用次数和实际检索次数限制；最终返回完整正文及本轮证据。

## 持久化与报告

`src/chat/history_store.py` 使用 SQLite 保存对话、消息、反馈、收藏、请求状态和应用设置，提供事务保存、请求去重与并发保护。`src/web/report_export.py` 从已保存的回答生成 Word 正文、可编辑表格和引用说明，导出时不再调用模型。

## 可选 SQL 分析

`src/chat/sql_service.py` 通过单独配置的只读 MySQL 账号取数，限制查询类型、时间、表范围和返回大小。指标说明作为知识库文档，业务数值保留在 MySQL。数据源必须由使用者在本机配置；仓库不附带有效账号密码。

## 追踪与评测

入库与查询记录阶段状态和耗时，后台可检查候选文本、召回与重排结果。Custom 评测提供 Hit Rate 和 MRR；Ragas 评测需要额外模型调用。测试集必须与实际导入的知识库和来源标注对应，合成样例中的数字不是评测成绩。

## 使用范围

此副本用于本机单人运行。真实资料、索引、模型密钥与对话在运行后自行生成。GitHub Pages 静态站不包含 Python 后端，当前副本尚未配置静态在线演示模式。
