from datetime import date
from decimal import Decimal

from conftest import DATA
from ofx_convert.model import NormalizedTransaction, Statement
from ofx_convert.processing import (
    check_balance_chain,
    check_opening_balance,
    chronological,
    describe,
    filter_dates,
    merge_statements,
    sort_statement,
)
from ofx_convert.readers import READERS, ReadOptions


def load(name: str) -> Statement:
    [s] = READERS["ofx"].read((DATA / name).read_bytes(), name, ReadOptions())
    return sort_statement(s)


def txn(day: int, payee: str, amount: str = "-1", **fields) -> NormalizedTransaction:
    return NormalizedTransaction("1", date(2024, 1, day), Decimal(amount), payee=payee, **fields)


def test_chronological_reverses_newest_first_lists():
    newest_first = [txn(31, "e"), txn(15, "d"), txn(15, "c"), txn(10, "b"), txn(5, "a")]
    assert [t.payee for t in chronological(newest_first)] == ["a", "b", "c", "d", "e"]


def test_chronological_keeps_same_day_order_when_oldest_first():
    oldest_first = [txn(5, "a"), txn(15, "b"), txn(15, "c"), txn(31, "d")]
    assert [t.payee for t in chronological(oldest_first)] == ["a", "b", "c", "d"]


def test_chronological_sorts_by_date_only():
    mixed = [txn(10, "z", "5"), txn(5, "y", "-9"), txn(10, "a", "-10")]
    assert [t.payee for t in chronological(mixed)] == ["y", "z", "a"]


def test_bank_file_comes_out_oldest_first():
    s = load("bank_jan.ofx")
    assert [t.transaction_id for t in s.transactions] == ["J1", "J2", "J3", "J4", "J5"]


def test_filter_dates():
    s = load("bank_jan.ofx")
    assert [t.transaction_id for t in filter_dates(s, date(2024, 1, 10), date(2024, 1, 15)).transactions] == ["J2", "J3", "J4"]
    assert [t.transaction_id for t in filter_dates(s, date(2024, 1, 31), None).transactions] == ["J5"]
    assert filter_dates(s, None, None) is s


def test_merge_drops_overlap_by_transaction_id():
    merged, dropped = merge_statements([load("bank_feb.ofx"), load("bank_jan.ofx")])
    assert dropped == 1
    assert [t.transaction_id for t in merged.transactions] == [
        "J1", "J2", "J3", "J4", "J5", "F1", "F2"]
    assert merged.closing_balance == Decimal("2172.50")
    assert merged.balance_date == date(2024, 2, 29)
    assert (merged.start_date, merged.end_date) == (date(2024, 1, 1), date(2024, 2, 29))


def test_merge_without_ids_keeps_genuine_repeats():
    jan = Statement("1", transactions=[txn(5, "COFFEE"), txn(5, "COFFEE"), txn(6, "BUS")])
    overlap = Statement("1", transactions=[txn(5, "COFFEE"), txn(5, "COFFEE"), txn(5, "COFFEE"),
                                           txn(7, "TRAIN")])
    merged, dropped = merge_statements([jan, overlap])
    assert [t.payee for t in merged.transactions] == ["COFFEE"] * 3 + ["BUS", "TRAIN"]
    assert dropped == 2


def test_balance_chain_reconciles():
    assert check_balance_chain([load("bank_feb.ofx"), load("bank_jan.ofx")]) == []


def test_balance_chain_warns_about_a_gap():
    feb = load("bank_feb.ofx")
    feb.transactions = [t for t in feb.transactions if t.transaction_id != "F1"]
    [warning] = check_balance_chain([load("bank_jan.ofx"), feb])
    assert "do not reconcile" in warning
    assert "difference -100.00" in warning


def test_opening_balance_check():
    jan = load("bank_jan.ofx")
    ok, message = check_opening_balance([jan], Decimal("500.00"))
    assert ok, message
    ok, message = check_opening_balance([jan], Decimal("400.00"))
    assert not ok
    assert "difference 100.00" in message


def test_opening_balance_check_across_overlapping_statements():
    ok, _ = check_opening_balance([load("bank_jan.ofx"), load("bank_feb.ofx")], Decimal("500"))
    assert ok


def test_opening_balance_without_closing_balance():
    ok, message = check_opening_balance([Statement("1", transactions=[txn(5, "A")])], Decimal(0))
    assert not ok
    assert "no closing balance" in message


def test_describe():
    text = describe(load("bank_jan.ofx"))
    assert "5 transactions, 2024-01-05 to 2024-01-31" in text
    assert "implies opening balance 500.00" in text
