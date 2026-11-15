from datetime import date, datetime
from decimal import Decimal

import pytest

from ofx_convert.model import ConversionError, NormalizedTransaction, clean_text


def test_clean_text_collapses_whitespace():
    assert clean_text("  COFFEE \t\n  SHOP  ") == "COFFEE SHOP"
    assert clean_text(None) == ""


def test_transaction_cleans_text_and_normalises_values():
    t = NormalizedTransaction(
        account_id="1", date=datetime(2024, 1, 5, 13, 30), amount="-1.5",
        payee="A\nB", memo="  x   y ",
    )
    assert t.date == date(2024, 1, 5)
    assert t.amount == Decimal("-1.5")
    assert (t.payee, t.memo) == ("A B", "x y")


@pytest.mark.parametrize("amount", [None, ""])
def test_missing_amount_raises(amount):
    with pytest.raises(ConversionError, match="has no amount"):
        NormalizedTransaction(account_id="1", date=date(2024, 1, 5), amount=amount, payee="SHOP")


@pytest.mark.parametrize("amount", ["abc", "NaN", "Infinity"])
def test_invalid_amount_raises(amount):
    with pytest.raises(ConversionError, match="invalid amount"):
        NormalizedTransaction(account_id="1", date=date(2024, 1, 5), amount=amount)


def test_missing_date_raises():
    with pytest.raises(ConversionError, match="no date"):
        NormalizedTransaction(account_id="1", date=None, amount=Decimal(1))


def test_dedupe_key_prefers_transaction_id():
    a = NormalizedTransaction("1", date(2024, 1, 5), Decimal(1), payee="A", transaction_id="X")
    b = NormalizedTransaction("1", date(2024, 1, 6), Decimal(2), payee="B", transaction_id="X")
    c = NormalizedTransaction("1", date(2024, 1, 5), Decimal(1), payee="A")
    assert a.dedupe_key == b.dedupe_key
    assert a.dedupe_key != c.dedupe_key
