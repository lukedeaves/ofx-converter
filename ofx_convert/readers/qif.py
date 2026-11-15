"""Read QIF files."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from ..model import AccountKind, ConversionError, NormalizedTransaction, Statement, clean_text
from .base import Reader, ReadOptions, strip_preamble

_KIND_BY_TYPE = {
    "bank": AccountKind.BANK,
    "ccard": AccountKind.CREDIT_CARD,
    "cash": AccountKind.CASH,
}
# Lists rather than transactions; skipped without a warning.
_LIST_TYPES = {"cat", "class", "memorized", "prices", "security"}
_SPLIT_CODES = {"S", "E", "$", "%"}

# 1/5/2024, 01-05-24, 05.01.2024, Quicken's 1/ 5'24, and ISO 2024-01-05.
_DATE_RE = re.compile(r"^(\d{1,4})[/.\-](\d{1,2})([/.\-'])(\d{1,4})$")


@dataclass
class _Record:
    line: int
    fields: dict[str, str] = field(default_factory=dict)


@dataclass
class _ParsedDate:
    first: int
    second: int
    year_text: str
    separator: str
    iso: bool


def _decode(data: bytes) -> str:
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252")


def _split_date(text: str, line: int) -> _ParsedDate:
    match = _DATE_RE.match(re.sub(r"\s+", "", text))
    if not match:
        raise ConversionError(f"line {line}: unrecognised date {text!r}")
    first, second, separator, third = match.groups()
    if len(first) == 4:
        return _ParsedDate(int(second), int(third), first, "-", iso=True)
    return _ParsedDate(int(first), int(second), third, separator, iso=False)


def _year(text: str, separator: str) -> int:
    year = int(text)
    if len(text) >= 3:
        return year
    if separator == "'":  # Quicken writes 2000 onwards as 1/5'24
        return 2000 + year
    return 2000 + year if year < 70 else 1900 + year


def _date_order(dates: list[_ParsedDate], setting: str, source: str, options: ReadOptions) -> str:
    if setting in ("mdy", "dmy"):
        return setting
    ambiguous = [d for d in dates if not d.iso]
    day_first = any(d.first > 12 for d in ambiguous)
    month_first = any(d.second > 12 for d in ambiguous)
    if day_first and month_first:
        raise ConversionError(
            "dates are inconsistent: some are day/month/year and some month/day/year"
        )
    if day_first:
        return "dmy"
    if not month_first and any(d.first != d.second for d in ambiguous):
        options.warn(
            f"{source}: dates are ambiguous, so they were read as month/day/year. "
            "Use --qif-dates dmy if they are day/month/year."
        )
    return "mdy"


def _build_date(parsed: _ParsedDate, order: str, line: int) -> date:
    if parsed.iso:
        month, day = parsed.first, parsed.second
    elif order == "dmy":
        day, month = parsed.first, parsed.second
    else:
        month, day = parsed.first, parsed.second
    try:
        return date(_year(parsed.year_text, parsed.separator), month, day)
    except ValueError as exc:
        raise ConversionError(f"line {line}: invalid date ({exc}); check --qif-dates") from exc


def parse_amount(text: str) -> Decimal:
    value = text.replace(" ", "")
    if "," in value and "." in value:
        if value.rfind(",") > value.rfind("."):  # 1.234,56
            value = value.replace(".", "").replace(",", ".")
        else:  # 1,234.56
            value = value.replace(",", "")
    elif "," in value:
        if re.fullmatch(r"[-+]?\d{1,3}(,\d{3})+", value):  # 1,234
            value = value.replace(",", "")
        elif re.fullmatch(r"[-+]?\d+,\d{1,2}", value):  # 12,34
            value = value.replace(",", ".")
        else:
            raise ConversionError(f"invalid amount {text!r}")
    try:
        amount = Decimal(value)
    except InvalidOperation as exc:
        raise ConversionError(f"invalid amount {text!r}") from exc
    if not amount.is_finite():
        raise ConversionError(f"invalid amount {text!r}")
    return amount


def _parse_sections(
    text: str, source: str, options: ReadOptions
) -> dict[tuple[str, AccountKind], list[_Record]]:
    sections: dict[tuple[str, AccountKind], list[_Record]] = {}
    mode = None  # "account", "transactions" or "skip"
    account_name: str | None = None
    account_fields: dict[str, str] = {}
    current: list[_Record] | None = None
    record: _Record | None = None
    split_warned = False

    def finish_record() -> None:
        nonlocal record
        if record is not None and record.fields and current is not None:
            current.append(record)
        record = None

    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line:
            continue

        if line.startswith("!"):
            finish_record()
            header = line.lower()
            if header == "!account":
                mode = "account"
                account_fields = {}
            elif header.startswith("!type:"):
                type_name = line[6:].strip().lower()
                kind = _KIND_BY_TYPE.get(type_name)
                if kind is None:
                    mode = "skip"
                    if type_name not in _LIST_TYPES:
                        options.warn(
                            f"{source}: skipped unsupported section {line} (line {number})"
                        )
                else:
                    mode = "transactions"
                    key = (account_name or options.qif_account, kind)
                    current = sections.setdefault(key, [])
            elif header.startswith(("!option:", "!clear:")):
                pass
            else:
                mode = "skip"
            continue

        code, value = line[0], line[1:]
        if mode == "account":
            if code == "^":
                account_name = clean_text(account_fields.get("N")) or None
                mode = None
            else:
                account_fields.setdefault(code, value)
        elif mode == "transactions":
            if code == "^":
                finish_record()
                continue
            if record is None:
                record = _Record(line=number)
            if code in _SPLIT_CODES:
                if not split_warned:
                    options.warn(
                        f"{source}: split lines were ignored; each transaction's total "
                        "amount is kept"
                    )
                    split_warned = True
            else:
                record.fields.setdefault(code, value)

    finish_record()
    return sections


def read(data: bytes, source: str, options: ReadOptions) -> list[Statement]:
    sections = _parse_sections(_decode(data), source, options)

    parsed_dates: dict[int, _ParsedDate] = {}
    for records in sections.values():
        for record in records:
            if "D" not in record.fields:
                raise ConversionError(f"line {record.line}: transaction has no date (D line)")
            parsed_dates[id(record)] = _split_date(record.fields["D"], record.line)
    order = _date_order(list(parsed_dates.values()), options.qif_dates, source, options)

    statements = []
    for (account_id, kind), records in sections.items():
        transactions = []
        for record in records:
            fields = record.fields
            amount_text = fields.get("T", fields.get("U", "")).strip()
            if not amount_text:
                raise ConversionError(f"line {record.line}: transaction has no amount (T line)")
            try:
                amount = parse_amount(amount_text)
            except ConversionError as exc:
                raise ConversionError(f"line {record.line}: {exc}") from exc
            transactions.append(
                NormalizedTransaction(
                    account_id=account_id,
                    date=_build_date(parsed_dates[id(record)], order, record.line),
                    amount=amount,
                    payee=fields.get("P", ""),
                    memo=fields.get("M", ""),
                    check_number=fields.get("N", ""),
                    category=fields.get("L", ""),
                )
            )
        if transactions:
            statements.append(
                Statement(account_id=account_id, kind=kind, transactions=transactions,
                          source=source)
            )

    if not statements:
        raise ConversionError("no bank, cash or credit card transactions found")
    return statements


def sniff(data: bytes) -> bool:
    return strip_preamble(data).startswith(b"!")


READER = Reader(name="qif", extensions=(".qif",), read=read, sniff=sniff)
