"""The data model shared by every reader and writer."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from enum import Enum


class ConversionError(Exception):
    """A statement could not be read, checked or written."""


class AccountKind(str, Enum):
    BANK = "bank"
    CREDIT_CARD = "ccard"
    CASH = "cash"


def clean_text(value: object) -> str:
    """Collapse runs of whitespace (including tabs and newlines) to single spaces."""
    if value is None:
        return ""
    return " ".join(str(value).split())


def to_date(value: date | datetime | None) -> date | None:
    if value is None:
        return None
    return value.date() if isinstance(value, datetime) else value


_TEXT_FIELDS = ("account_id", "payee", "memo", "transaction_type", "check_number",
                "transaction_id", "category")


@dataclass(frozen=True)
class NormalizedTransaction:
    account_id: str
    date: date
    amount: Decimal
    payee: str = ""
    memo: str = ""
    transaction_type: str = ""
    check_number: str = ""
    transaction_id: str = ""
    category: str = ""

    def __post_init__(self) -> None:
        label = f"{clean_text(self.payee) or 'transaction'}"
        if self.date is None:
            raise ConversionError(f"{label} has no date")
        object.__setattr__(self, "date", to_date(self.date))

        if self.amount is None or self.amount == "":
            raise ConversionError(f"{label} on {self.date.isoformat()} has no amount")
        try:
            amount = Decimal(str(self.amount))
        except InvalidOperation as exc:
            raise ConversionError(f"{label} has an invalid amount: {self.amount!r}") from exc
        if not amount.is_finite():
            raise ConversionError(f"{label} has an invalid amount: {self.amount!r}")
        object.__setattr__(self, "amount", amount)

        for name in _TEXT_FIELDS:
            object.__setattr__(self, name, clean_text(getattr(self, name)))

    @property
    def dedupe_key(self) -> tuple:
        """Identity used to spot the same transaction in overlapping statements.

        The bank's transaction ID (FITID) when there is one, otherwise the content.
        """
        if self.transaction_id:
            return ("id", self.transaction_id)
        return ("content", self.date, self.amount, self.payee, self.memo, self.check_number)


@dataclass
class Statement:
    """The transactions for one account from one source."""

    account_id: str
    kind: AccountKind = AccountKind.BANK
    transactions: list[NormalizedTransaction] = field(default_factory=list)
    account_type: str = ""  # OFX ACCTTYPE, e.g. CHECKING or SAVINGS
    bank_id: str = ""
    branch_id: str = ""
    currency: str = ""
    closing_balance: Decimal | None = None
    balance_date: date | None = None
    start_date: date | None = None
    end_date: date | None = None
    source: str = ""

    @property
    def account_key(self) -> tuple[AccountKind, str]:
        return (self.kind, self.account_id)

    @property
    def total(self) -> Decimal:
        return sum((t.amount for t in self.transactions), Decimal(0))

    @property
    def first_date(self) -> date | None:
        dates = [t.date for t in self.transactions]
        return min(dates) if dates else self.start_date

    @property
    def last_date(self) -> date | None:
        dates = [t.date for t in self.transactions]
        return max(dates) if dates else self.end_date

    @property
    def period_end(self) -> date | None:
        return self.balance_date or self.end_date or self.last_date
