from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from conftest import DATA
from ofx_convert.model import AccountKind, ConversionError
from ofx_convert.readers import READERS, ReadOptions, choose_reader
from ofx_convert.readers.qif import parse_amount


def read(name: str, fmt: str, **options):
    warnings: list[str] = []
    opts = ReadOptions(warn=warnings.append, **options)
    statements = READERS[fmt].read((DATA / name).read_bytes(), name, opts)
    return statements, warnings


def read_qif_text(text: str, **options):
    warnings: list[str] = []
    opts = ReadOptions(warn=warnings.append, **options)
    return READERS["qif"].read(text.encode(), "test.qif", opts), warnings


# OFX


def test_ofx_bank_statement():
    [statement], warnings = read("bank_jan.ofx", "ofx")
    assert warnings == []
    assert statement.account_id == "12345678"
    assert statement.kind == AccountKind.BANK
    assert statement.account_type == "CHECKING"
    assert statement.bank_id == "070116"
    assert statement.currency == "GBP"
    assert statement.closing_balance == Decimal("2292.50")
    assert statement.balance_date == date(2024, 1, 31)
    assert (statement.start_date, statement.end_date) == (date(2024, 1, 1), date(2024, 1, 31))
    assert len(statement.transactions) == 5
    coffee = statement.transactions[0]
    assert (coffee.payee, coffee.memo) == ("COFFEE SHOP", "CARD 1234")


def test_ofx_keeps_the_banks_local_date():
    """ofxparse would convert 20240105000000[+1:BST] to 4 January in UTC."""
    [statement], _ = read("bank_jan.ofx", "ofx")
    cheque = next(t for t in statement.transactions if t.transaction_id == "J1")
    assert cheque.date == date(2024, 1, 5)
    assert cheque.check_number == "100123"


def test_ofx_multiple_accounts():
    statements, _ = read("multi_account.ofx", "ofx")
    assert [(s.account_id, s.account_type) for s in statements] == [
        ("11111111", "CHECKING"), ("22222222", "SAVINGS"),
    ]
    assert statements[1].closing_balance == Decimal("5500.00")


def test_ofx_credit_card_xml():
    [statement], _ = read("credit_card.ofx", "ofx")
    assert statement.kind == AccountKind.CREDIT_CARD
    assert statement.account_id == "4000123412341234"
    assert [t.payee for t in statement.transactions] == ["Books & Co", "Airline"]
    assert statement.transactions[1].memo == "Flight to Edinburgh"


def test_ofx_missing_amount_raises():
    with pytest.raises(ConversionError, match="Missing Transaction Amount"):
        read("missing_amount.ofx", "ofx")


def test_ofx_without_statements_raises():
    with pytest.raises(ConversionError):
        READERS["ofx"].read(b"OFXHEADER:100\n\n<OFX></OFX>", "empty.ofx", ReadOptions())


# QIF


def test_qif_simple():
    [statement], warnings = read("simple.qif", "qif")
    assert statement.account_id == "unknown"
    assert statement.kind == AccountKind.BANK
    first, salary, tesco = statement.transactions
    assert (first.date, first.amount, first.check_number) == (
        date(2024, 1, 5), Decimal("-150.00"), "100123")
    assert (salary.amount, salary.category) == (Decimal("2000.00"), "Income:Salary")
    assert (tesco.payee, tesco.memo) == ("TESCO STORES", "Weekly shop")
    assert warnings == []  # 1/15/2024 shows the dates are month first


def test_qif_ambiguous_dates_warn():
    statements, warnings = read_qif_text("!Type:Bank\nD01/05/2024\nT-1\n^\n")
    assert statements[0].transactions[0].date == date(2024, 1, 5)
    assert any("ambiguous" in w for w in warnings)


def test_qif_account_name_option():
    [statement], _ = read("simple.qif", "qif", qif_account="Current")
    assert statement.account_id == "Current"


def test_qif_detects_day_first_dates():
    [statement], warnings = read("dmy.qif", "qif")
    assert [t.date for t in statement.transactions] == [date(2024, 1, 5), date(2024, 1, 31)]
    assert warnings == []


def test_qif_explicit_day_first():
    statements, warnings = read_qif_text("!Type:Bank\nD05/01/2024\nT-1\n^\n", qif_dates="dmy")
    assert statements[0].transactions[0].date == date(2024, 1, 5)
    assert warnings == []


def test_qif_explicit_order_contradicted_by_data():
    with pytest.raises(ConversionError, match="invalid date"):
        read_qif_text("!Type:Bank\nD01/31/2024\nT-1\n^\n", qif_dates="dmy")


def test_qif_inconsistent_dates_raise():
    text = "!Type:Bank\nD31/01/2024\nT-1\n^\nD01/31/2024\nT-1\n^\n"
    with pytest.raises(ConversionError, match="inconsistent"):
        read_qif_text(text)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("1/ 5'24", date(2024, 1, 5)),
        ("1/5' 4", date(2004, 1, 5)),
        ("01/05/99", date(1999, 1, 5)),
        ("01-05-2024", date(2024, 1, 5)),
        ("2024-01-05", date(2024, 1, 5)),
    ],
)
def test_qif_date_formats(raw, expected):
    statements, _ = read_qif_text(f"!Type:Bank\nD{raw}\nT-1\n^\n")
    assert statements[0].transactions[0].date == expected


def test_qif_unrecognised_date():
    with pytest.raises(ConversionError, match="unrecognised date"):
        read_qif_text("!Type:Bank\nDyesterday\nT-1\n^\n")


def test_qif_missing_amount_raises():
    with pytest.raises(ConversionError, match="line 2: transaction has no amount"):
        read_qif_text("!Type:Bank\nD1/5/2024\nPSHOP\n^\n")


def test_qif_missing_date_raises():
    with pytest.raises(ConversionError, match="no date"):
        read_qif_text("!Type:Bank\nT-1\n^\n")


def test_qif_accounts_splits_and_unsupported_sections():
    statements, warnings = read("multi_account.qif", "qif")
    assert [(s.account_id, s.kind) for s in statements] == [
        ("Current Account", AccountKind.BANK), ("Visa", AccountKind.CREDIT_CARD),
    ]
    books = statements[1].transactions[0]
    assert (books.amount, books.category) == (Decimal("-25.99"), "")
    assert any("split lines were ignored" in w for w in warnings)
    assert any("!Type:Invst" in w for w in warnings)


def test_qif_cash_and_last_record_without_caret():
    statements, _ = read_qif_text("!Type:Cash\nD1/5/2024\nT-3.00\nPMARKET")
    assert statements[0].kind == AccountKind.CASH
    assert statements[0].transactions[0].payee == "MARKET"


def test_qif_cp1252_fallback():
    data = "!Type:Bank\nD1/5/2024\nT-1\nPCAFÉ\n^\n".encode("cp1252")
    [statement] = READERS["qif"].read(data, "x.qif", ReadOptions())
    assert statement.transactions[0].payee == "CAFÉ"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("-1,234.56", "-1234.56"),
        ("1.234,56", "1234.56"),
        ("1,234", "1234"),
        ("12,34", "12.34"),
        ("2000", "2000"),
    ],
)
def test_parse_amount(text, expected):
    assert parse_amount(text) == Decimal(expected)


@pytest.mark.parametrize("text", ["12,3456", "abc", "1.2.3"])
def test_parse_amount_rejects_garbage(text):
    with pytest.raises(ConversionError):
        parse_amount(text)


# Format detection


def test_choose_reader_by_extension_and_content():
    assert choose_reader(Path("a.QFX"), b"").name == "ofx"
    assert choose_reader(Path("a.qif"), b"").name == "qif"
    assert choose_reader(None, b"\xef\xbb\xbf  OFXHEADER:100").name == "ofx"
    assert choose_reader(None, b'<?xml version="1.0"?>\n<?OFX OFXHEADER="200"?>').name == "ofx"
    assert choose_reader(None, b"!Type:Bank\n").name == "qif"
    assert choose_reader(None, b"anything", forced="qif").name == "qif"
    with pytest.raises(ConversionError, match="cannot tell"):
        choose_reader(None, b"date,amount\n")
