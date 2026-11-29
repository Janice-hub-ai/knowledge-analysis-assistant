# 文档测试样例

本目录用于文档加载、切分、图像处理、中文检索和长文档边界验证。

| 文件 | 用途 |
| --- | --- |
| `sample.txt` | 最小文本样例 |
| `simple.pdf` | 简单纯文本 PDF |
| `with_images.pdf` | 图片提取 |
| `complex_technical_doc.pdf` | 英文技术文本、表格和图片 |
| `chinese_technical_doc.pdf` | 中文技术文本 |
| `chinese_table_chart_doc.pdf` | 中文表格和图像 |
| `chinese_long_doc.pdf` | 电商运营业务规则，33 页合成长文档 |
| `test_vision_llm.jpg` | 视觉模型输入样例 |

长文档由 `tests/fixtures/generate_qa_test_pdfs.py` 中的 `generate_chinese_long_doc` 生成。所有合成业务数据和图表样例均不代表真实经营结果或本项目实测指标。生成 PDF 需要 ReportLab 和 Pillow，中文字体由脚本从系统字体中选择。

用于检索评测时，应按实际导入的资料维护预期来源或文本块标注，不能把无标注的示例直接当作有效测评分数。
