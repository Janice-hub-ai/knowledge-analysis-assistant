"""Accounting and reproducibility checks for the synthetic SQL demo data."""

from copy import deepcopy
from datetime import datetime
from decimal import Decimal
import json
import sqlite3

import pytest

from scripts.prepare_sql_demo import COLUMNS, MONEY, ROOT, build_data, summarize, validate_data, write_bundle


@pytest.fixture(scope="module")
def sample():
    return build_data(800)


def test_generated_data_is_reproducible_and_accounting_balances(sample):
    assert sample == build_data(800)
    assert sample != build_data(800, seed=2)
    validate_data(sample)
    assert {row["order_status"] for row in sample["orders"]} == {"paid", "fulfilled", "cancelled", "unpaid"}
    assert {row["refund_status"] for row in sample["refunds"]} == {"succeeded", "processing", "rejected"}
    assert any(row["paid_at"] and row["created_at"].month != row["paid_at"].month for row in sample["orders"])


def test_accounting_validation_rejects_payment_corruption(sample):
    bad = deepcopy(sample)
    bad["orders"][0]["paid_amount"] += 1
    with pytest.raises(AssertionError):
        validate_data(bad)


def test_accounting_validation_rejects_over_refund(sample):
    bad = deepcopy(sample)
    refund = bad["refunds"][0]
    item = next(row for row in bad["order_items"] if row["order_item_id"] == refund["order_item_id"])
    refund["refund_amount"] = item["paid_amount"] + 1
    with pytest.raises(AssertionError):
        validate_data(bad)


def test_sql_literals_round_trip_and_monthly_totals(sample, tmp_path):
    summary = write_bundle(tmp_path, sample, 20261129)
    saved = json.loads((tmp_path / "expected_results.json").read_text(encoding="utf-8"))
    assert saved == summary
    # SQLite checks generated INSERT contents, not MySQL DDL/auth compatibility.
    sql = (tmp_path / "IMPORT_DEMO.sql").read_text(encoding="utf-8")
    inserts = sql.split("START TRANSACTION;\n", 1)[1].removesuffix("COMMIT;\n")
    conn = sqlite3.connect(":memory:")
    try:
        for table, columns in COLUMNS.items():
            conn.execute(f"CREATE TABLE {table} (" + ",".join(f"{column} TEXT" for column in columns) + ")")
        conn.executescript(inserts)
        for table, rows in sample.items():
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == len(rows)
            for column in MONEY.intersection(COLUMNS[table]):
                values = conn.execute(f"SELECT {column} FROM {table}").fetchall()
                assert [int(Decimal(row[0]) * 100) for row in values] == [row[column] for row in rows]
        totals = summarize(sample)["payment_cohort_monthly"]
        assert sum(int(Decimal(row["paid_amount"]) * 100) for row in totals) == sum(
            row["paid_amount"] for row in sample["orders"])
        assert sum(int(Decimal(row["successful_refund_amount"]) * 100) for row in totals) == sum(
            row["refund_amount"] for row in sample["refunds"] if row["refund_status"] == "succeeded")
        assert all(Decimal(row["net_sales"]) == Decimal(row["paid_amount"]) -
                   Decimal(row["successful_refund_amount"]) for row in totals)
        # Run the delivered monthly-report CTE too. Only DATE_FORMAT needs a shim;
        # this verifies join cardinality and SQL/Python agreement, not MySQL parsing.
        conn.create_function("DATE_FORMAT", 2, lambda value, fmt: datetime.fromisoformat(value).strftime(fmt))
        examples = (ROOT / "docs/sql_demo/03_analysis_examples.sql").read_text(encoding="utf-8")
        monthly_sql = examples.split("-- 2.", 1)[0]
        monthly_sql = monthly_sql[monthly_sql.index("WITH item_refunds"):]
        actual = conn.execute(monthly_sql, {"as_of": "2026-11-01 00:00:00"}).fetchall()
        expected = [row for row in totals if row["paid_orders"]]
        assert len(actual) == len(expected)
        for row, benchmark in zip(actual, expected):
            assert row[0] == benchmark["month"] and row[1] == benchmark["paid_orders"]
            for index, key in [(2, "paid_amount"), (3, "successful_refund_amount"), (4, "net_sales")]:
                assert Decimal(str(row[index])).quantize(Decimal("0.01")) == Decimal(benchmark[key])
    finally:
        conn.close()


def test_bundle_never_overwrites_existing_output(sample, tmp_path):
    write_bundle(tmp_path, sample, 20261129)
    original = (tmp_path / "IMPORT_DEMO.sql").read_bytes()
    with pytest.raises(FileExistsError):
        write_bundle(tmp_path, sample, 20261129)
    assert (tmp_path / "IMPORT_DEMO.sql").read_bytes() == original


def test_bad_order_count_rejected():
    with pytest.raises(ValueError):
        build_data(0)
