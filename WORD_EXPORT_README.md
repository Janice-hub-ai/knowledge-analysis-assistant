# 报告 Word 导出

问答回答和收藏卡片增加“下载 Word”。导出当前这条已保存回答的正文、可编辑表格和引用说明，文件格式为 `.docx`。

## 使用

刷新 <http://localhost:8000/>，打开已有报告，在回答下方点击“下载 Word”。下载时显示“正在导出…”，完成后由浏览器保存文件；报错时保留原回答并显示提示。收藏页同样可以下载。

导出直接读取服务器保存的消息与来源，不再次调用模型、MySQL 或知识库；用户不必重新生成已有报告。导出不会修改标题、历史、收藏、反馈或对话请求状态。

## 本版包含

- Word 原生标题、段落、加粗、斜体、列表及代码文本。
- Markdown 表格转换成可编辑 Word 表格，保留原始数字文本；表头重复、中文字体、浅色表头及内容宽度适配。
- 正文的 `[编号]` 保留，文末按原编号列出实际引用的资料。资料包含文件名、可用页码和短摘录；SQL 来源包含查询时间、返回行数及是否完整。
- 文件名取报告首个标题；没有首标题时使用对话标题，并附消息 ID。

引用说明中的 SQL 查询时间不等于业务数据截至日期；正文中的统计口径和日期保持原样。第一版不导出网页图表、SQL 原始代码附录或全部查询明细；报告正文自身已有的代码块仍按原文保留。

文档使用统一中文字体与段落样式。生成时不下载图片或远程内容，不插入外部对象，也不把服务器绝对路径、连接配置和来源内部元数据写入引用说明。

## 接口与代码

`GET /api/v1/messages/{message_id}/export.docx`

- 服务器按消息 ID 读取助手回答；不存在或已删除返回 404，用户消息返回 422。
- 成功返回 Word MIME 类型、UTF-8 下载文件名和 `Cache-Control: no-store`。
- 直接在内存生成文件，默认不在服务器保存每次下载。
- 异常沿用现有 JSON 错误结构；超大正文/表格返回 422，避免生成不可用文件。

主要模块：`src/web/report_export.py`、`ChatHistoryStore.export_message`、`frontend/src/WordDownload.tsx`。依赖为 `python-docx>=1.2,<2` 和 `markdown-it-py>=3,<5`。

## 验证

```powershell
.\.venv\Scripts\python.exe -m pytest tests/unit/test_report_export.py tests/unit/test_web_api.py tests/unit/test_datasource_api.py -q
```

前端在 frontend 目录运行 `npm test` 与 `npm run build`。

检查 Word 文件中的文字、可编辑表格和引用编号，并用 LibreOffice 渲染已有销售报告，逐页检查中文、表格边界与分页。QA 文件保存在被 Git 忽略的 `data/export_qa/`；这些文件不影响用户报告和数据库。
