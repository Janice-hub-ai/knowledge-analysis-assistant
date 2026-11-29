"""Opt-in acceptance of the configured, read-only MySQL + real Agent + HTTP chain.

Only reads business tables. Creates clearly named test chat records, retained for inspection.
Never prints connection passwords, model credentials, raw database exceptions, or full reports.
"""
from __future__ import annotations

import argparse
from decimal import Decimal
import json
from pathlib import Path
import sys
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def main():
    import httpx
    from src.chat.history_store import ChatHistoryStore
    from src.chat.sql_service import DatabaseService

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    args = parser.parse_args()
    store = ChatHistoryStore()
    db = DatabaseService(store, ROOT)
    config = db.config()
    if not config.enabled:
        raise RuntimeError("Data source is not enabled")
    if store.get_setting("chat_mode", "agent") != "agent":
        raise RuntimeError("Chat mode must be agent")
    catalog = db.inspect(config)
    print(json.dumps({"phase": "database", "status": "connected_readonly", "table_count": len(catalog)}), flush=True)

    examples = (ROOT / "docs/sql_demo/03_analysis_examples.sql").read_text(encoding="utf-8")
    sql = examples.split("-- 2.", 1)[0]
    sql = sql[sql.index("WITH item_refunds"):].replace("@as_of", "'2026-11-01 00:00:00'")
    result = db.query(config, sql, set(config.allowed_tables))
    assert not result["truncated"]
    expected = json.loads((ROOT / "data/sql_demo/expected_results.json").read_text(encoding="utf-8"))["payment_cohort_monthly"]
    assert len(result["rows"]) == len(expected), "Unexpected number of months in demo data"
    for row, target in zip(result["rows"], expected):
        assert row[0] == target["month"] and int(row[1]) == target["paid_orders"], "Demo order count differs"
        for i, key in [(2, "paid_amount"), (3, "successful_refund_amount"), (4, "net_sales")]:
            assert Decimal(str(row[i])) == Decimal(target[key]), f"Demo metric differs: {key}"
    print(json.dumps({"phase": "accounting", "status": "matched", "months": len(expected)}), flush=True)

    queries = [
        "2026 年 10 月各品类净销售额是多少？请采用支付归属口径，数据快照固定为 2026-11-01 00:00:00 北京时间，列出精确金额和查询依据。",
        "请生成一份简短的 2026 年 9 月与 10 月净销售额对比报告。采用相同支付归属口径及快照，按品类分解变化额，明确局限，不推测无法验证的原因。请在 SQL 中完成计算并给出查询依据。",
    ]
    with httpx.Client(base_url=args.url, timeout=660, trust_env=False) as client:
        response = client.post("/api/v1/conversations", json={"collection": config.collection})
        response.raise_for_status()
        chat_id = response.json()["id"]
        client.patch(f"/api/v1/conversations/{chat_id}", json={"title": "SQL 功能验收（模拟数据）"}).raise_for_status()
        print(json.dumps({"phase": "agent", "conversation_id": chat_id}), flush=True)
        for number, question in enumerate(queries, 1):
            body = {"question": question, "request_id": "sql_smoke_" + uuid4().hex}
            response = client.post(f"/api/v1/conversations/{chat_id}/messages", json=body)
            if response.status_code != 200:
                value = response.json()
                raise RuntimeError(f"HTTP Agent failed: {value.get('code', 'HTTP_ERROR')}")
            value = response.json()
            message = value["assistant_message"]
            sources = message["sources"]
            sql_sources = [source for source in sources if source.get("kind") == "sql"]
            assert sql_sources and any(not s["truncated"] and s["rows"] for s in sql_sources), "Agent did not return complete SQL evidence"
            assert any(f"[{s['index']}]" in message["content"] for s in sql_sources), "SQL evidence was not cited"
            # Verify replay does not execute another model/query round or insert messages.
            replay = client.post(f"/api/v1/conversations/{chat_id}/messages", json=body)
            assert replay.status_code == 200 and replay.json() == value
            print(json.dumps({"phase": "agent", "turn": number, "status": "passed",
                              "sql_evidence": len(sql_sources), "elapsed_ms": value["elapsed_ms"]}), flush=True)
        detail = client.get(f"/api/v1/conversations/{chat_id}")
        detail.raise_for_status()
        assert len(detail.json()["messages"]) == 4
        client.patch(f"/api/v1/conversations/{chat_id}", json={"title": "SQL 功能验收（模拟数据）"}).raise_for_status()
        print(json.dumps({"status": "passed", "conversation_url": args.url + "/chat/" + chat_id}), flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Errors may contain driver credentials or connection details: only print the class/code.
        print(json.dumps({"status": "failed", "error_type": type(exc).__name__,
                          "code": getattr(exc, "code", "ACCEPTANCE_FAILED")}), flush=True)
        raise SystemExit(1)
