"""Write QIF files."""

from __future__ import annotations

from datetime import date
from typing import TextIO

from ..model import AccountKind, NormalizedTransaction, Statement
from .base import WriteOptions, Writer, format_amount

QIF_TYPES = {
    AccountKind.BANK: "Bank",
    AccountKind.CREDIT_CARD: "CCard",
    AccountKind.CASH: "Cash",
}


def format_date(value: date, date_format: str | None) -> str:
    if date_format:
        return value.strftime(date_format)
    return f"{value.month}/{value.day}/{value.year}"  # 1/5/2024, the usual QIF convention


def _transaction_lines(transaction: NormalizedTransaction, date_format: str | None) -> str:
    lines = [
        ("D", format_date(transaction.date, date_format)),
        ("T", format_amount(transaction.amount)),
        ("N", transaction.check_number),
        ("P", transaction.payee),
        ("M", transaction.memo),
        ("L", transaction.category),
    ]
    return "".join(f"{code}{value}\n" for code, value in lines if value) + "^\n"


def write(handle: TextIO, statements: list[Statement], options: WriteOptions) -> None:
    several = len(statements) > 1
    for statement in statements:
        qif_type = QIF_TYPES[statement.kind]
        if several:
            handle.write(f"!Account\nN{statement.account_id}\nT{qif_type}\n^\n")
        handle.write(f"!Type:{qif_type}\n")
        for transaction in statement.transactions:
            handle.write(_transaction_lines(transaction, options.date_format))


WRITER = Writer(name="qif", extension="qif", write=write)
