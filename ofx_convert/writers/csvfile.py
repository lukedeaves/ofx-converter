"""Write CSV files."""

from __future__ import annotations

import csv
from typing import TextIO

from ..model import Statement
from .base import WriteOptions, Writer, format_amount

FIELDNAMES = [
    "account_id",
    "date",
    "amount",
    "payee",
    "memo",
    "type",
    "check_number",
    "transaction_id",
    "category",
]


def write(handle: TextIO, statements: list[Statement], options: WriteOptions) -> None:
    date_format = options.date_format or "%Y-%m-%d"
    writer = csv.DictWriter(handle, fieldnames=FIELDNAMES)
    writer.writeheader()
    for statement in statements:
        for transaction in statement.transactions:
            writer.writerow(
                {
                    "account_id": transaction.account_id,
                    "date": transaction.date.strftime(date_format),
                    "amount": format_amount(transaction.amount),
                    "payee": transaction.payee,
                    "memo": transaction.memo,
                    "type": transaction.transaction_type,
                    "check_number": transaction.check_number,
                    "transaction_id": transaction.transaction_id,
                    "category": transaction.category,
                }
            )


WRITER = Writer(name="csv", extension="csv", write=write)
