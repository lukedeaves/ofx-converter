"""Write OFX 1.02 (SGML) files."""

from __future__ import annotations

import hashlib
from collections import Counter
from datetime import date, datetime
from typing import TextIO

from ..model import AccountKind, NormalizedTransaction, Statement
from .base import WriteOptions, Writer, format_amount

HEADER = """OFXHEADER:100
DATA:OFXSGML
VERSION:102
SECURITY:NONE
ENCODING:UNICODE
CHARSET:NONE
COMPRESSION:NONE
OLDFILEUID:NONE
NEWFILEUID:NONE
"""

TRANSACTION_TYPES = {
    "CREDIT", "DEBIT", "INT", "DIV", "FEE", "SRVCHG", "DEP", "ATM", "POS", "XFER",
    "CHECK", "PAYMENT", "CASH", "DIRECTDEP", "DIRECTDEBIT", "REPEATPMT", "OTHER",
}
ACCOUNT_TYPES = {"CHECKING", "SAVINGS", "MONEYMRKT", "CREDITLINE", "CD"}
_STATUS = "<STATUS><CODE>0</CODE><SEVERITY>INFO</SEVERITY></STATUS>"


def escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _ofx_date(value: date) -> str:
    return value.strftime("%Y%m%d")


def _element(tag: str, value: str) -> str:
    return f"<{tag}>{escape(value)}</{tag}>"


def _transaction_type(transaction: NormalizedTransaction) -> str:
    declared = transaction.transaction_type.upper()
    if declared in TRANSACTION_TYPES:
        return declared
    return "CREDIT" if transaction.amount >= 0 else "DEBIT"


def _fitids(statement: Statement) -> list[str]:
    """The bank's IDs where present, otherwise stable IDs derived from the content.

    Derived IDs are the same every time a file is converted, so importers that
    skip already-imported FITIDs still recognise the transactions.
    """
    occurrences: Counter = Counter()
    ids = []
    for t in statement.transactions:
        if t.transaction_id:
            ids.append(t.transaction_id)
            continue
        content = (statement.account_id, t.date.isoformat(), str(t.amount), t.payee,
                   t.memo, t.check_number)
        occurrences[content] += 1
        seed = "|".join((*content, str(occurrences[content])))
        ids.append(hashlib.sha256(seed.encode("utf-8")).hexdigest()[:24])
    return ids


def _statement_lines(statement: Statement, uid: int, options: WriteOptions) -> list[str]:
    credit_card = statement.kind == AccountKind.CREDIT_CARD
    wrapper, body = ("CCSTMTTRNRS", "CCSTMTRS") if credit_card else ("STMTTRNRS", "STMTRS")
    lines = [f"<{wrapper}>", f"<TRNUID>{uid}</TRNUID>", _STATUS, f"<{body}>",
             _element("CURDEF", statement.currency or options.currency.upper())]

    if credit_card:
        lines.append(f"<CCACCTFROM>{_element('ACCTID', statement.account_id)}</CCACCTFROM>")
    else:
        account_type = statement.account_type if statement.account_type in ACCOUNT_TYPES else "CHECKING"
        branch = _element("BRANCHID", statement.branch_id) if statement.branch_id else ""
        lines.append(
            "<BANKACCTFROM>"
            + _element("BANKID", statement.bank_id or "0")
            + branch
            + _element("ACCTID", statement.account_id)
            + _element("ACCTTYPE", account_type)
            + "</BANKACCTFROM>"
        )

    start = statement.start_date or statement.first_date or date.today()
    end = statement.end_date or statement.last_date or date.today()
    lines += ["<BANKTRANLIST>", f"<DTSTART>{_ofx_date(start)}</DTSTART>",
              f"<DTEND>{_ofx_date(end)}</DTEND>"]
    for transaction, fitid in zip(statement.transactions, _fitids(statement), strict=True):
        parts = [
            _element("TRNTYPE", _transaction_type(transaction)),
            _element("DTPOSTED", _ofx_date(transaction.date)),
            _element("TRNAMT", format_amount(transaction.amount)),
            _element("FITID", fitid),
        ]
        if transaction.check_number:
            parts.append(_element("CHECKNUM", transaction.check_number))
        if transaction.payee:
            parts.append(_element("NAME", transaction.payee))
        if transaction.memo:
            parts.append(_element("MEMO", transaction.memo))
        lines.append("<STMTTRN>" + "".join(parts) + "</STMTTRN>")
    lines.append("</BANKTRANLIST>")

    if statement.closing_balance is not None:
        as_of = statement.balance_date or end
        lines.append(
            "<LEDGERBAL>"
            + _element("BALAMT", format_amount(statement.closing_balance))
            + _element("DTASOF", _ofx_date(as_of))
            + "</LEDGERBAL>"
        )
    lines += [f"</{body}>", f"</{wrapper}>"]
    return lines


def write(handle: TextIO, statements: list[Statement], options: WriteOptions) -> None:
    now = datetime.now().strftime("%Y%m%d%H%M%S")
    lines = [
        "<OFX>",
        "<SIGNONMSGSRSV1><SONRS>" + _STATUS
        + f"<DTSERVER>{now}</DTSERVER><LANGUAGE>ENG</LANGUAGE></SONRS></SIGNONMSGSRSV1>",
    ]
    banking = [s for s in statements if s.kind != AccountKind.CREDIT_CARD]
    cards = [s for s in statements if s.kind == AccountKind.CREDIT_CARD]
    uid = 0
    for wrapper, group in (("BANKMSGSRSV1", banking), ("CREDITCARDMSGSRSV1", cards)):
        if not group:
            continue
        lines.append(f"<{wrapper}>")
        for statement in group:
            uid += 1
            lines += _statement_lines(statement, uid, options)
        lines.append(f"</{wrapper}>")
    lines.append("</OFX>")
    handle.write(HEADER + "\n" + "\n".join(lines) + "\n")


WRITER = Writer(name="ofx", extension="ofx", write=write, date_format_configurable=False)
