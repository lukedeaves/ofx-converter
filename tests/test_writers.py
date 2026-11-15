import csv
import io
from datetime import date
from decimal import Decimal

from conftest import DATA
from ofx_convert.model import AccountKind, NormalizedTransaction, Statement
from ofx_convert.readers import READERS, ReadOptions
from ofx_convert.writers import WRITERS, WriteOptions, render
from ofx_convert.writers.base import format_amount


def txn(day: int, amount: str, **fields) -> NormalizedTransaction:
    return NormalizedTransaction(account_id="1", date=date(2024, 1, day),
                                 amount=Decimal(amount), **fields)


def statement(*transactions, **fields) -> Statement:
    return Statement(account_id="1", transactions=list(transactions), **fields)


def test_format_amount_keeps_extra_precision():
    assert format_amount(Decimal("5")) == "5.00"
    assert format_amount(Decimal("-1.5")) == "-1.50"
    assert format_amount(Decimal("0.125")) == "0.125"


def test_qif_single_account():
    s = statement(txn(5, "-150", payee="CHEQUE", check_number="100", memo="m", category="Bills"))
    assert render(WRITERS["qif"], [s], WriteOptions()) == (
        "!Type:Bank\nD1/5/2024\nT-150.00\nN100\nPCHEQUE\nMm\nLBills\n^\n"
    )


def test_qif_credit_card_and_date_format():
    s = statement(txn(5, "-1"), kind=AccountKind.CREDIT_CARD)
    out = render(WRITERS["qif"], [s], WriteOptions(date_format="%Y-%m-%d"))
    assert out == "!Type:CCard\nD2024-01-05\nT-1.00\n^\n"


def test_qif_several_accounts_use_account_blocks():
    a = statement(txn(5, "-1"))
    b = Statement(account_id="Visa", kind=AccountKind.CREDIT_CARD,
                  transactions=[txn(6, "-2")])
    out = render(WRITERS["qif"], [a, b], WriteOptions())
    assert out == (
        "!Account\nN1\nTBank\n^\n!Type:Bank\nD1/5/2024\nT-1.00\n^\n"
        "!Account\nNVisa\nTCCard\n^\n!Type:CCard\nD1/6/2024\nT-2.00\n^\n"
    )


def test_csv_output():
    s = statement(txn(5, "-1", payee="A, B", transaction_type="debit", transaction_id="X",
                      category="Food"))
    out = render(WRITERS["csv"], [s], WriteOptions(date_format="%d/%m/%Y"))
    rows = list(csv.DictReader(io.StringIO(out)))
    assert rows == [{
        "account_id": "1", "date": "05/01/2024", "amount": "-1.00", "payee": "A, B",
        "memo": "", "type": "debit", "check_number": "", "transaction_id": "X",
        "category": "Food",
    }]


def read_back(text: str) -> list[Statement]:
    return READERS["ofx"].read(text.encode("utf-8"), "out.ofx", ReadOptions())


def test_ofx_round_trip_bank_and_credit_card():
    original = (
        READERS["ofx"].read((DATA / "bank_jan.ofx").read_bytes(), "jan", ReadOptions())
        + READERS["ofx"].read((DATA / "credit_card.ofx").read_bytes(), "cc", ReadOptions())
    )
    out = render(WRITERS["ofx"], original, WriteOptions())
    assert "<CREDITCARDMSGSRSV1>" in out and "Books &amp; Co" in out
    again = read_back(out)
    for before, after in zip(original, again, strict=True):
        assert after.account_id == before.account_id
        assert after.kind == before.kind
        assert after.closing_balance == before.closing_balance
        assert after.balance_date == before.balance_date
        assert [(t.date, t.amount, t.payee, t.memo, t.transaction_id, t.check_number)
                for t in after.transactions] == [
            (t.date, t.amount, t.payee, t.memo, t.transaction_id, t.check_number)
            for t in before.transactions
        ]


def test_ofx_generates_stable_ids_for_qif_input():
    s = statement(txn(5, "-1", payee="COFFEE"), txn(5, "-1", payee="COFFEE"),
                  txn(6, "2", payee="REFUND"))
    first = read_back(render(WRITERS["ofx"], [s], WriteOptions()))[0]
    second = read_back(render(WRITERS["ofx"], [s], WriteOptions()))[0]
    ids = [t.transaction_id for t in first.transactions]
    assert len(set(ids)) == 3
    assert ids == [t.transaction_id for t in second.transactions]
    assert [t.transaction_type for t in first.transactions] == ["debit", "debit", "credit"]
    assert first.currency == "GBP"
    assert first.closing_balance is None


def test_ofx_currency_option_and_unknown_account_type():
    s = statement(txn(5, "-1"), account_type="ODD")
    out = render(WRITERS["ofx"], [s], WriteOptions(currency="eur"))
    assert "<CURDEF>EUR</CURDEF>" in out
    assert "<ACCTTYPE>CHECKING</ACCTTYPE>" in out
