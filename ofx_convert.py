#!/usr/bin/env python3
"""Convert OFX bank statement files to QIF for import into Manager.io."""

from __future__ import annotations

import argparse
import csv
import sys

import warnings
from bs4 import XMLParsedAsHTMLWarning
warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from typing import TextIO

from ofxparse import OfxParser
from ofxparse.ofxparse import Transaction

OFX_EXTENSIONS = {".ofx", ".qfx", ".qbo"}


@dataclass(frozen=True)
class NormalizedTransaction:
    account_id: str
    date: date | datetime | None
    amount: Decimal | None
    payee: str
    memo: str
    transaction_type: str
    check_number: str
    transaction_id: str

    @property
    def sort_key(self) -> tuple:
        return (_to_date(self.date) or date.min, self.payee, str(self.amount))


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Convert OFX bank statement files to QIF for import into Manager.io.\n\n"
            "Banks such as Nationwide export statements in OFX format. This tool\n"
            "converts those files to QIF, which Manager.io can import directly.\n"
            "Pass a single OFX file or a folder containing multiple OFX files."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Convert a single statement:\n"
            "  python %(prog)s statement.ofx\n"
            "\n"
            "Convert all OFX files in a folder:\n"
            "  python %(prog)s ~/Downloads/statements/\n"
            "\n"
            "Write output to a different folder:\n"
            "  python %(prog)s statement.ofx -o ~/imports/\n"
            "\n"
            "Search a folder recursively:\n"
            "  python %(prog)s ~/statements/ -o ~/imports/ -r\n"
            "\n"
            "Export as CSV instead of QIF (e.g. for reviewing in a spreadsheet):\n"
            "  python %(prog)s statement.ofx -f csv\n"
        ),
    )
    parser.add_argument(
        "input",
        type=Path,
        help="OFX file or folder of OFX files to convert",
    )
    parser.add_argument(
        "-o",
        type=Path,
        dest="output_dir",
        metavar="DIR",
        help="Folder for converted files (default: same folder as the input)",
    )
    parser.add_argument(
        "-f",
        choices=("qif", "csv"),
        default="qif",
        dest="format",
        metavar="FORMAT",
        help="Output format: qif or csv (default: qif)",
    )
    parser.add_argument(
        "-r",
        action="store_true",
        dest="recursive",
        help="Search input folder recursively for OFX files (folder input only)",
    )
    return parser.parse_args(argv)


def find_ofx_files(input_dir: Path, recursive: bool) -> list[Path]:
    if not input_dir.is_dir():
        raise FileNotFoundError(f"Input folder does not exist: {input_dir}")

    pattern = "**/*" if recursive else "*"
    files = [
        path
        for path in input_dir.glob(pattern)
        if path.is_file() and path.suffix.lower() in OFX_EXTENSIONS
    ]
    return sorted(files)


def to_decimal(value: object) -> Decimal | None:
    if value is None or value == "":
        return None
    return Decimal(str(value))


def normalize_transaction(
    account_id: str,
    transaction: Transaction,
) -> NormalizedTransaction:
    return NormalizedTransaction(
        account_id=account_id,
        date=transaction.date,
        amount=to_decimal(transaction.amount),
        payee=transaction.payee or "",
        memo=transaction.memo or "",
        transaction_type=transaction.type or "",
        check_number=transaction.checknum or "",
        transaction_id=transaction.id or "",
    )


def extract_transactions(ofx_path: Path) -> list[NormalizedTransaction]:
    with ofx_path.open("rb") as handle:
        parsed = OfxParser.parse(handle)

    transactions: list[NormalizedTransaction] = []
    for account in parsed.accounts:
        account_id = account.account_id or "unknown"
        statement = account.statement
        if statement is None:
            continue
        for transaction in statement.transactions:
            transactions.append(normalize_transaction(account_id, transaction))

    transactions.sort(key=lambda tx: tx.sort_key)
    return transactions


def _to_date(value: date | datetime | None) -> date | None:
    if value is None:
        return None
    return value.date() if isinstance(value, datetime) else value


def format_qif_date(value: date | datetime | None) -> str:
    d = _to_date(value)
    return f"{d.month}/{d.day}/{d.year}" if d else ""


def format_amount(amount: Decimal | None) -> str:
    if amount is None:
        return "0.00"
    return format(amount.quantize(Decimal("0.01")), "f")


def qif_line(prefix: str, value: str) -> str | None:
    if not value:
        return None
    return f"{prefix}{value}"


def write_qif_transaction(handle: TextIO, transaction: NormalizedTransaction) -> None:
    parts = [
        qif_line("D", format_qif_date(transaction.date)),
        f"T{format_amount(transaction.amount)}",
        qif_line("N", transaction.check_number),
        qif_line("P", transaction.payee),
        qif_line("M", transaction.memo),
        "^",
    ]
    handle.write("\n".join(p for p in parts if p))
    handle.write("\n")


def write_qif(handle: TextIO, transactions: list[NormalizedTransaction]) -> None:
    handle.write("!Type:Bank\n")
    for transaction in transactions:
        write_qif_transaction(handle, transaction)


def format_csv_date(value: date | datetime | None) -> str:
    d = _to_date(value)
    return d.isoformat() if d else ""


def write_csv(handle: TextIO, transactions: list[NormalizedTransaction]) -> None:
    fieldnames = [
        "account_id",
        "date",
        "amount",
        "payee",
        "memo",
        "type",
        "check_number",
        "transaction_id",
    ]
    writer = csv.DictWriter(handle, fieldnames=fieldnames)
    writer.writeheader()
    for transaction in transactions:
        writer.writerow(
            {
                "account_id": transaction.account_id,
                "date": format_csv_date(transaction.date),
                "amount": format_amount(transaction.amount),
                "payee": transaction.payee,
                "memo": transaction.memo,
                "type": transaction.transaction_type,
                "check_number": transaction.check_number,
                "transaction_id": transaction.transaction_id,
            }
        )


def output_path(
    input_path: Path,
    input_dir: Path,
    output_dir: Path,
    output_format: str,
    recursive: bool,
) -> Path:
    filename = f"{input_path.stem}.{output_format}"
    if recursive:
        relative = input_path.relative_to(input_dir)
        destination = output_dir / relative.parent
        destination.mkdir(parents=True, exist_ok=True)
        return destination / filename
    return output_dir / filename


def resolve_output_dir(specified: Path | None, default: Path) -> Path:
    output_dir = (specified or default).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    return output_dir


def convert_file(
    input_path: Path,
    destination: Path,
    output_format: str,
) -> None:
    transactions = extract_transactions(input_path)
    with destination.open("w", encoding="utf-8", newline="") as handle:
        if output_format == "csv":
            write_csv(handle, transactions)
        else:
            write_qif(handle, transactions)


def convert(args: argparse.Namespace) -> int:
    input_path = args.input.resolve()

    if input_path.is_file():
        if input_path.suffix.lower() not in OFX_EXTENSIONS:
            exts = ", ".join(sorted(OFX_EXTENSIONS))
            print(f"Not an OFX file: {input_path} (expected {exts})", file=sys.stderr)
            return 1
        output_dir = resolve_output_dir(args.output_dir, input_path.parent)
        destination = output_path(input_path, input_path.parent, output_dir, args.format, False)
        try:
            convert_file(input_path, destination, args.format)
            print(f"{input_path.name} -> {destination}")
            return 0
        except Exception as exc:
            print(f"Failed to convert {input_path}: {exc}", file=sys.stderr)
            return 1

    if input_path.is_dir():
        output_dir = resolve_output_dir(args.output_dir, input_path)
        ofx_files = find_ofx_files(input_path, args.recursive)
        if not ofx_files:
            print(f"No OFX files found in {input_path}", file=sys.stderr)
            return 1

        failures = 0
        for ofx_path in ofx_files:
            destination = output_path(ofx_path, input_path, output_dir, args.format, args.recursive)
            try:
                convert_file(ofx_path, destination, args.format)
                print(f"{ofx_path.name} -> {destination}")
            except Exception as exc:  # noqa: BLE001 - report and continue with remaining files
                failures += 1
                print(f"Failed to convert {ofx_path}: {exc}", file=sys.stderr)

        return 1 if failures else 0

    print(f"Input does not exist: {input_path}", file=sys.stderr)
    return 1


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    return convert(args)


if __name__ == "__main__":
    raise SystemExit(main())
