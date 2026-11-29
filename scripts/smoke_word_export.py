"""Read-only HTTP download acceptance for an existing saved assistant report."""
import argparse
from io import BytesIO
from pathlib import Path
import sys

from docx import Document
import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("message_id", type=int)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    from src.chat.history_store import ChatHistoryStore
    store = ChatHistoryStore()
    original = store.export_message(args.message_id)
    with httpx.Client(base_url=args.url, timeout=30, trust_env=False) as client:
        response = client.get(f"/api/v1/messages/{args.message_id}/export.docx")
        response.raise_for_status()
        assert response.headers["content-type"] == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        assert "attachment" in response.headers["content-disposition"]
    doc = Document(BytesIO(response.content))
    assert doc.paragraphs and doc.paragraphs[0].style.name == "Title"
    if original["sources"]:
        assert any(p.text == "引用说明" for p in doc.paragraphs)
    assert store.export_message(args.message_id) == original
    output = ROOT / "data/export_qa" / f"downloaded-report-{args.message_id}.docx"
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_bytes(response.content)
    print({"status": "passed", "bytes": len(response.content), "editable_tables": len(doc.tables), "output": str(output)})


if __name__ == "__main__":
    main()
