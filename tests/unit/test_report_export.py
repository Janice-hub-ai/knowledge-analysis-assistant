"""Saved-report fidelity and editable Word structure; no model or MySQL is required."""
from io import BytesIO
from zipfile import ZipFile

from docx import Document
from docx.oxml.ns import qn
from fastapi.testclient import TestClient
import pytest

from src.chat.history_store import ChatHistoryStore
from src.web.app import create_app
from src.web.report_export import DOCX_TYPE, export_docx


def report(**changes):
    return {"id": 7, "title": "原对话", "created_at": "2026-11-29T09:00:00+00:00",
        "content": "## 2026 年净销售额报告\n\n净销售额为 **123.40 元**，同比 *下降*。[1][2]\n\n"
            "| 品类 | 净销售额 |\n| --- | ---: |\n| 食品 | 123.40 |\n| 家居 | 0.00 |\n\n"
            "3. 核对订单数\n4. 核对客单价\n\n- 已完成统计\n  - 按支付时间统计\n\n"
            "保留字段 `paid_amount`。\n\n```sql\nSELECT 1;\n```",
        "sources": [{"index": 1, "file_name": "口径说明.md", "page": 2, "text_snippet": "净销售额扣除成功退款。"},
                    {"index": 2, "kind": "sql", "file_name": "SQL 查询 1", "row_count": 2,
                     "queried_at": "2026-11-29T17:00:00+08:00", "truncated": False,
                     "password": "must-not-export", "sql": "private SQL not part of this export"}], **changes}


def test_editable_table_rich_text_numbering_and_references_preserve_content():
    data, filename = export_docx(report())
    doc = Document(BytesIO(data))
    assert filename == "2026 年净销售额报告-7.docx"
    assert doc.paragraphs[0].style.name == "Title"
    assert doc.paragraphs[0].text == "2026 年净销售额报告"
    assert len(doc.tables) == 1
    assert [[cell.text for cell in row.cells] for row in doc.tables[0].rows] == [
        ["品类", "净销售额"], ["食品", "123.40"], ["家居", "0.00"]]
    assert doc.tables[0].rows[0]._tr.trPr.find(qn("w:tblHeader")) is not None
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "[1][2]" in text and "引用说明" in text and "第 2 页" in text
    assert "2026-11-29 17:00:00（北京时间）" in text
    assert "private SQL" not in text and "must-not-export" not in text
    paragraph = next(p for p in doc.paragraphs if "123.40 元" in p.text)
    assert any(run.bold and run.text == "123.40 元" for run in paragraph.runs)
    assert "**" not in paragraph.text
    assert any(p._p.pPr is not None and p._p.pPr.numPr is not None for p in doc.paragraphs)
    with ZipFile(BytesIO(data)) as z:
        assert 'w:val="3"' in z.read("word/numbering.xml").decode()
        assert not any(name.startswith("word/media/") for name in z.namelist())
        assert b"<w:pBdr>" not in z.read("word/styles.xml")


def test_unsafe_markup_and_remote_images_are_not_loaded_or_embedded():
    data, filename = export_docx(report(content="普通回答 [链接](https://example.com)。\n\n"
        "<script>secret-script</script>\n\n![图](http://127.0.0.1:3306/secret)\n\n这是结尾。", sources=[]))
    doc = Document(BytesIO(data))
    text = "\n".join(p.text for p in doc.paragraphs)
    assert "链接" in text and "这是结尾" in text
    assert "secret-script" not in text and "3306" not in text
    assert "引用说明" not in text
    with ZipFile(BytesIO(data)) as z:
        assert b"127.0.0.1" not in z.read("word/_rels/document.xml.rels")


def test_export_limits_and_filename_sanitizing():
    with pytest.raises(ValueError):
        export_docx(report(content="x" * 200001))
    _, name = export_docx(report(content="# 报告 / 地区 : 对比\n\n正文。"))
    assert "/" not in name and ":" not in name and name.endswith(".docx")


def test_export_endpoint_reads_saved_message_and_does_not_modify_history(tmp_path):
    path = tmp_path / "history.db"
    store = ChatHistoryStore(path)
    chat = store.create_conversation("导出验证", "shop")
    store.add_message(chat, "user", "生成报告")
    original = report()
    original["sources"][0]["file_name"] = "C:/private/口径说明.md"
    store.add_message(chat, "assistant", original["content"], original["sources"])
    messages = store.get_messages(chat)
    message_id = messages[1]["id"]
    with TestClient(create_app(path)) as client:
        route = f"/api/v1/messages/{message_id}/export.docx"
        result = client.get(route)
        assert result.status_code == 200 and result.headers["content-type"] == DOCX_TYPE
        assert "filename*=UTF-8''" in result.headers["content-disposition"]
        assert result.headers["cache-control"] == "no-store"
        doc = Document(BytesIO(result.content))
        exported = "\n".join(p.text for p in doc.paragraphs)
        assert "C:/private" not in exported and "口径说明.md" in exported
        assert len(doc.tables) == 1
        assert client.get(route).status_code == 200
        assert store.get_messages(chat) == messages
        assert client.get("/api/v1/messages/999999/export.docx").status_code == 404
        assert client.get(f"/api/v1/messages/{messages[0]['id']}/export.docx").status_code == 422
        assert client.get("/api/v1/messages/not-an-id/export.docx").status_code == 422
        store.delete_conversation(chat)
        assert client.get(route).status_code == 404
