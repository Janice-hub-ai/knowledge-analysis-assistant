"""Generate deterministic synthetic MySQL data; never connects to a database.

Run: .venv/Scripts/python.exe scripts/prepare_sql_demo.py
All monetary calculations use integer cents. The SQL output uses exact DECIMAL literals.
"""

from __future__ import annotations

import argparse
import calendar
from collections import defaultdict
from datetime import datetime, timedelta
import json
from pathlib import Path
import random


ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = datetime(2026, 11, 1)
MONTHS = [(2025, 11), (2025, 12)] + [(2026, m) for m in range(1, 11)]
COLUMNS = {
    "customers": ("customer_id", "customer_name", "registered_at", "region", "acquisition_channel"),
    "products": ("product_id", "product_name", "category", "list_price", "unit_cost"),
    "orders": ("order_id", "customer_id", "created_at", "paid_at", "order_status", "paid_amount"),
    "order_items": ("order_item_id", "order_id", "product_id", "quantity", "unit_price", "unit_cost", "paid_amount"),
    "refunds": ("refund_id", "order_item_id", "requested_at", "completed_at", "refund_status", "refund_amount", "reason"),
}
MONEY = {"list_price", "unit_cost", "unit_price", "paid_amount", "refund_amount"}


def build_data(order_count: int = 10000, seed: int = 20261129) -> dict[str, list[dict]]:
    if not 1 <= order_count <= 100000:
        raise ValueError("order_count must be between 1 and 100000")
    rng = random.Random(seed)
    tables = {table: [] for table in COLUMNS}
    regions = ["华东", "华南", "华北", "西南", "华中"]
    channels = ["自然访问", "搜索广告", "社交推广", "老客推荐"]
    for cid in range(1, 1501):
        tables["customers"].append(dict(zip(COLUMNS["customers"], (
            cid, f"模拟用户{cid:04d}", datetime(2024, 1, 1) + timedelta(days=rng.randrange(660)),
            rng.choice(regions), rng.choice(channels),
        ))))
    categories = ["数码配件", "家居日用", "运动户外", "食品饮料"]
    for pid in range(1, 101):
        category = categories[(pid - 1) // 25]
        price = rng.randint(20, 450) * 100 + 90
        tables["products"].append(dict(zip(COLUMNS["products"], (
            pid, f"{category}演示商品{pid:03d}", category, price, price * rng.randint(35, 65) // 100,
        ))))
    weights = [1.0] * 11 + [0.65]  # A deliberate synthetic volume change, not a discovered cause.
    for oid in range(1, order_count + 1):
        month_index = rng.choices(range(12), weights=weights)[0]
        year, month = MONTHS[month_index]
        created = datetime(year, month, rng.randint(1, calendar.monthrange(year, month)[1]),
                           rng.randrange(24), rng.randrange(60), rng.randrange(60))
        status = rng.choices(["unpaid", "cancelled", "paid", "fulfilled"], [4, 8, 18, 70])[0]
        is_paid = status in {"paid", "fulfilled"}
        paid_at = min(created + timedelta(minutes=rng.randint(1, 2160)),
                      SNAPSHOT - timedelta(seconds=1)) if is_paid else None
        customer_id = rng.randint(1, 1500)
        order_total = 0
        for product in rng.sample(tables["products"], rng.randint(1, 4)):
            quantity = rng.randint(1, 3)
            gross = product["list_price"] * quantity
            paid = gross - gross * rng.randint(0, 20) // 100 if is_paid else 0
            item_id = len(tables["order_items"]) + 1
            item = dict(zip(COLUMNS["order_items"], (
                item_id, oid, product["product_id"], quantity, product["list_price"],
                product["unit_cost"], paid,
            )))
            tables["order_items"].append(item)
            order_total += paid
            # Elevated simulated refund requests in October's digital category.
            refund_chance = 0.22 if month_index == 11 and product["category"] == "数码配件" else 0.06
            if is_paid and rng.random() < refund_chance:
                requested = paid_at + timedelta(days=rng.randint(1, 35), minutes=rng.randrange(120))
                if requested >= SNAPSHOT:
                    continue
                refund_status = rng.choices(["succeeded", "processing", "rejected"], [80, 12, 8])[0]
                completed = requested + timedelta(hours=rng.randint(1, 48))
                if refund_status == "succeeded" and completed >= SNAPSHOT:
                    refund_status = "processing"
                amount = paid if rng.random() < 0.4 else max(1, paid * rng.randint(10, 80) // 100)
                tables["refunds"].append(dict(zip(COLUMNS["refunds"], (
                    len(tables["refunds"]) + 1, item_id, requested,
                    completed if refund_status == "succeeded" else None,
                    refund_status, amount, rng.choice(["不符合预期", "商品质量", "重复购买", "其他"]),
                ))))
        tables["orders"].append(dict(zip(COLUMNS["orders"], (
            oid, customer_id, created, paid_at, status, order_total,
        ))))
    return tables


def money(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


def validate_data(tables: dict[str, list[dict]]) -> None:
    customers = {row["customer_id"]: row for row in tables["customers"]}
    products = {row["product_id"]: row for row in tables["products"]}
    orders = {row["order_id"]: row for row in tables["orders"]}
    items = {row["order_item_id"]: row for row in tables["order_items"]}
    totals: dict[int, int] = defaultdict(int)
    refunds: dict[int, int] = defaultdict(int)
    for row in items.values():
        assert row["order_id"] in orders and row["product_id"] in products
        assert 0 <= row["paid_amount"] <= row["unit_price"] * row["quantity"]
        assert row["quantity"] > 0
        totals[row["order_id"]] += row["paid_amount"]
    for row in orders.values():
        assert row["customer_id"] in customers
        assert customers[row["customer_id"]]["registered_at"] <= row["created_at"]
        assert row["paid_amount"] == totals[row["order_id"]]
        if row["order_status"] in {"paid", "fulfilled"}:
            assert row["created_at"] <= row["paid_at"] < SNAPSHOT and row["paid_amount"] > 0
        else:
            assert row["paid_at"] is None and row["paid_amount"] == 0
    for row in tables["refunds"]:
        order = orders[items[row["order_item_id"]]["order_id"]]
        assert order["paid_at"] is not None
        assert order["paid_at"] <= row["requested_at"] < SNAPSHOT
        assert 0 < row["refund_amount"] <= items[row["order_item_id"]]["paid_amount"]
        if row["refund_status"] == "succeeded":
            assert row["requested_at"] <= row["completed_at"] < SNAPSHOT
            refunds[row["order_item_id"]] += row["refund_amount"]
        else:
            assert row["completed_at"] is None
    assert all(amount <= items[item_id]["paid_amount"] for item_id, amount in refunds.items())


def summarize(tables: dict[str, list[dict]]) -> dict:
    items = {row["order_item_id"]: row for row in tables["order_items"]}
    orders = {row["order_id"]: row for row in tables["orders"]}
    monthly = {f"{year}-{month:02d}": {"paid_orders": 0, "paid_cents": 0, "refund_cents": 0}
               for year, month in MONTHS}
    for row in orders.values():
        if row["paid_at"]:
            bucket = monthly[row["paid_at"].strftime("%Y-%m")]
            bucket["paid_orders"] += 1
            bucket["paid_cents"] += row["paid_amount"]
    for row in tables["refunds"]:
        if row["refund_status"] == "succeeded":
            order = orders[items[row["order_item_id"]]["order_id"]]
            monthly[order["paid_at"].strftime("%Y-%m")]["refund_cents"] += row["refund_amount"]
    return {
        "synthetic": True,
        "snapshot_exclusive": SNAPSHOT.isoformat() + "+08:00",
        "counts": {key: len(rows) for key, rows in tables.items()},
        "payment_cohort_monthly": [
            {"month": key, "paid_orders": value["paid_orders"],
             "paid_amount": money(value["paid_cents"]),
             "successful_refund_amount": money(value["refund_cents"]),
             "net_sales": money(value["paid_cents"] - value["refund_cents"])}
            for key, value in monthly.items()
        ],
    }


def literal(value: object, column: str) -> str:
    if value is None:
        return "NULL"
    if column in MONEY:
        return money(value)
    if isinstance(value, datetime):
        value = value.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, str):
        return "'" + value.replace("\\", "\\\\").replace("'", "''") + "'"
    return str(value)


def write_bundle(output: Path, tables: dict[str, list[dict]], seed: int) -> dict:
    output.mkdir(parents=True, exist_ok=True)
    summary = summarize(tables)
    summary["seed"] = seed
    target = output / "IMPORT_DEMO.sql"
    # Exclusive create prevents overwriting a previous generated sample by accident.
    if target.exists() or (output / "expected_results.json").exists():
        raise FileExistsError(f"Output already exists. Use another --output directory: {output}")
    schema = (ROOT / "docs/sql_demo/01_schema.sql").read_text(encoding="utf-8")
    with target.open("x", encoding="utf-8", newline="\n") as handle:
        handle.write(schema + "\nSTART TRANSACTION;\n")
        for table, columns in COLUMNS.items():
            rows = tables[table]
            for start in range(0, len(rows), 250):
                values = ["(" + ",".join(literal(row[column], column) for column in columns) + ")"
                          for row in rows[start:start + 250]]
                handle.write(f"INSERT INTO {table} ({','.join(columns)}) VALUES\n")
                handle.write(",\n".join(values) + ";\n")
        handle.write("COMMIT;\n")
    (output / "expected_results.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--orders", type=int, default=10000)
    parser.add_argument("--seed", type=int, default=20261129)
    parser.add_argument("--output", type=Path, default=ROOT / "data/sql_demo")
    args = parser.parse_args()
    tables = build_data(args.orders, args.seed)
    validate_data(tables)
    summary = write_bundle(args.output, tables, args.seed)
    print(json.dumps({"output": str(args.output.resolve()), **summary["counts"]}, ensure_ascii=True))


if __name__ == "__main__":
    main()
