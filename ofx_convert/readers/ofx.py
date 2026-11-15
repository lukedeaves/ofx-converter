"""Read OFX, QFX and QBO statements."""

from __future__ import annotations

import io
import re
import warnings
from datetime import datetime

from ofxparse import AccountType, OfxParser, OfxParserException

from ..model import AccountKind, ConversionError, NormalizedTransaction, Statement, to_date
from .base import Reader, ReadOptions, strip_preamble

try:
    from bs4 import XMLParsedAsHTMLWarning
except ImportError:  # older BeautifulSoup releases do not have this warning
    XMLParsedAsHTMLWarning = None

_KINDS = {
    AccountType.Bank: AccountKind.BANK,
    AccountType.CreditCard: AccountKind.CREDIT_CARD,
}


class _LocalDateParser(OfxParser):
    """OfxParser that keeps dates as the bank wrote them.

    ofxparse converts timestamps with a time zone (e.g. 20240105000000[+1:BST])
    to UTC, which moves a transaction posted at local midnight onto the
    previous day. Statements should show the bank's own date.
    """

    @classmethod
    def parseOfxDateTime(cls, ofxDateTime):  # noqa: N802, N803 - overrides ofxparse
        value = ofxDateTime.strip()
        if value.startswith("00000000"):
            return None
        digits = re.match(r"\d*", value).group(0)
        for fmt, length in (("%Y%m%d%H%M%S", 14), ("%Y%m%d%H%M", 12), ("%Y%m%d", 8)):
            if len(digits) >= length:
                return datetime.strptime(digits[:length], fmt)
        raise ValueError(f"Unrecognised OFX date: {ofxDateTime!r}")


def _parse(data: bytes):
    with warnings.catch_warnings():
        if XMLParsedAsHTMLWarning is not None:
            warnings.simplefilter("ignore", XMLParsedAsHTMLWarning)
        # ofxparse calls BeautifulSoup methods that newer releases deprecate.
        warnings.filterwarnings("ignore", category=DeprecationWarning, module="ofxparse")
        try:
            return _LocalDateParser.parse(io.BytesIO(data))
        except OfxParserException as exc:
            raise ConversionError(f"invalid OFX: {exc}".strip()) from exc


def read(data: bytes, source: str, options: ReadOptions) -> list[Statement]:
    parsed = _parse(data)
    statements = []
    for account in parsed.accounts:
        account_id = " ".join((account.account_id or "").split()) or "unknown"
        kind = _KINDS.get(account.type)
        if kind is None:
            if account.type == AccountType.Investment:
                options.warn(f"{source}: skipped investment account {account_id} (not supported)")
            continue
        ofx_statement = account.statement
        if ofx_statement is None:
            continue

        transactions = []
        for ofx_transaction in ofx_statement.transactions:
            try:
                transactions.append(
                    NormalizedTransaction(
                        account_id=account_id,
                        date=ofx_transaction.date,
                        amount=ofx_transaction.amount,
                        payee=ofx_transaction.payee,
                        memo=ofx_transaction.memo,
                        transaction_type=ofx_transaction.type,
                        check_number=ofx_transaction.checknum,
                        transaction_id=ofx_transaction.id,
                    )
                )
            except ConversionError as exc:
                fitid = ofx_transaction.id or "without an ID"
                raise ConversionError(f"account {account_id}, transaction {fitid}: {exc}") from exc

        statements.append(
            Statement(
                account_id=account_id,
                kind=kind,
                transactions=transactions,
                account_type=(account.account_type or "").upper(),
                bank_id=account.routing_number or "",
                branch_id=account.branch_id or "",
                currency=(ofx_statement.currency or account.curdef or "").upper(),
                closing_balance=getattr(ofx_statement, "balance", None),
                balance_date=to_date(getattr(ofx_statement, "balance_date", None)),
                start_date=to_date(ofx_statement.start_date or None),
                end_date=to_date(ofx_statement.end_date or None),
                source=source,
            )
        )

    if not statements:
        raise ConversionError("no bank or credit card statements found")
    return statements


def sniff(data: bytes) -> bool:
    head = strip_preamble(data).upper()
    return head.startswith(b"OFXHEADER") or b"<OFX" in head or b"<?OFX" in head


READER = Reader(name="ofx", extensions=(".ofx", ".qfx", ".qbo"), read=read, sniff=sniff)
