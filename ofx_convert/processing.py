"""Ordering, filtering, merging and balance checks for statements."""

from __future__ import annotations

from collections import Counter
from dataclasses import replace
from datetime import date
from decimal import Decimal
from itertools import pairwise

from .model import AccountKind, NormalizedTransaction, Statement

KIND_LABELS = {
    AccountKind.BANK: "bank",
    AccountKind.CREDIT_CARD: "credit card",
    AccountKind.CASH: "cash",
}


def chronological(transactions: list[NormalizedTransaction]) -> list[NormalizedTransaction]:
    """Sort by date only, keeping the bank's order for transactions on the same day.

    Many banks list newest first. That order is reversed before sorting so that
    same-day transactions come out oldest first.
    """
    ordered = list(transactions)
    if len(ordered) > 1 and ordered[0].date > ordered[-1].date:
        ordered.reverse()
    return sorted(ordered, key=lambda t: t.date)


def sort_statement(statement: Statement) -> Statement:
    return replace(statement, transactions=chronological(statement.transactions))


def filter_dates(statement: Statement, start: date | None, end: date | None) -> Statement:
    if start is None and end is None:
        return statement
    kept = [
        t for t in statement.transactions
        if (start is None or t.date >= start) and (end is None or t.date <= end)
    ]
    return replace(statement, transactions=kept)


def group_by_account(
    statements: list[Statement],
) -> dict[tuple[AccountKind, str], list[Statement]]:
    groups: dict[tuple[AccountKind, str], list[Statement]] = {}
    for statement in statements:
        groups.setdefault(statement.account_key, []).append(statement)
    return groups


def _period_key(statement: Statement) -> tuple[date, date]:
    return (statement.first_date or date.min, statement.period_end or date.max)


def merge_statements(group: list[Statement]) -> tuple[Statement, int]:
    """Combine statements for one account, dropping transactions that appear in more than one.

    Duplicates are counted per statement: if a statement genuinely contains two
    identical transactions (two coffees on the same day), both are kept, and an
    overlapping statement only adds copies beyond those already kept.

    Returns the merged statement and the number of duplicates dropped.
    """
    ordered = sorted(group, key=_period_key)
    kept: list[NormalizedTransaction] = []
    seen: Counter = Counter()
    dropped = 0
    for statement in ordered:
        local: Counter = Counter()
        for transaction in statement.transactions:
            key = transaction.dedupe_key
            local[key] += 1
            if local[key] > seen[key]:
                seen[key] = local[key]
                kept.append(transaction)
            else:
                dropped += 1

    with_balance = [s for s in ordered if s.closing_balance is not None]
    latest = max(with_balance, key=lambda s: s.period_end or date.min, default=None)
    starts = [s.start_date for s in ordered if s.start_date]
    ends = [s.end_date for s in ordered if s.end_date]
    base = ordered[0]
    merged = replace(
        base,
        transactions=sorted(kept, key=lambda t: t.date),
        account_type=next((s.account_type for s in ordered if s.account_type), ""),
        bank_id=next((s.bank_id for s in ordered if s.bank_id), ""),
        branch_id=next((s.branch_id for s in ordered if s.branch_id), ""),
        currency=next((s.currency for s in ordered if s.currency), ""),
        closing_balance=latest.closing_balance if latest else None,
        balance_date=latest.balance_date if latest else None,
        start_date=min(starts) if starts else None,
        end_date=max(ends) if ends else None,
        source=base.source if len(ordered) == 1 else f"{len(ordered)} merged statements",
    )
    return merged, dropped


def _sum_new(previous: Statement, following: Statement) -> tuple[Decimal, int]:
    """Total of the transactions in `following` that are not already in `previous`."""
    remaining = Counter(t.dedupe_key for t in previous.transactions)
    total = Decimal(0)
    count = 0
    for transaction in following.transactions:
        key = transaction.dedupe_key
        if remaining[key] > 0:
            remaining[key] -= 1
        else:
            total += transaction.amount
            count += 1
    return total, count


def fmt_money(value: Decimal) -> str:
    return format(value, "f")


def check_balance_chain(group: list[Statement]) -> list[str]:
    """Check consecutive statements for one account against each other.

    OFX statements carry a closing balance but no opening balance. Each
    statement's closing balance plus the new transactions in the next statement
    should equal the next statement's closing balance. A mismatch usually means
    transactions are missing between the two statements.
    """
    with_balance = sorted(
        (s for s in group if s.closing_balance is not None),
        key=lambda s: s.period_end or date.min,
    )
    warnings = []
    for previous, following in pairwise(with_balance):
        added, count = _sum_new(previous, following)
        expected = previous.closing_balance + added
        if expected != following.closing_balance:
            difference = following.closing_balance - expected
            warnings.append(
                f"account {following.account_id}: balances do not reconcile between "
                f"{previous.source} and {following.source}. {previous.source} closes at "
                f"{fmt_money(previous.closing_balance)}; adding {count} new transactions "
                f"({fmt_money(added)}) gives {fmt_money(expected)}, but {following.source} "
                f"closes at {fmt_money(following.closing_balance)} "
                f"(difference {fmt_money(difference)}). Transactions may be missing "
                f"between {previous.period_end} and {following.first_date}."
            )
    return warnings


def check_opening_balance(group: list[Statement], opening: Decimal) -> tuple[bool, str]:
    """Check opening balance + transactions = closing balance for one account.

    Returns (reconciles, message).
    """
    merged, _ = merge_statements(group)
    account = merged.account_id
    if merged.closing_balance is None:
        return False, f"account {account}: cannot check the opening balance because the input has no closing balance"
    expected = opening + merged.total
    if expected == merged.closing_balance:
        return True, (
            f"account {account}: opening balance {fmt_money(opening)} plus transactions "
            f"({fmt_money(merged.total)}) matches the closing balance "
            f"{fmt_money(merged.closing_balance)}"
        )
    return False, (
        f"account {account}: opening balance {fmt_money(opening)} plus transactions "
        f"({fmt_money(merged.total)}) is {fmt_money(expected)}, but the closing balance is "
        f"{fmt_money(merged.closing_balance)} "
        f"(difference {fmt_money(merged.closing_balance - expected)})"
    )


def describe(statement: Statement) -> str:
    count = len(statement.transactions)
    parts = [
        f"{statement.source}: account {statement.account_id} "
        f"({KIND_LABELS[statement.kind]}), {count} transaction{'' if count == 1 else 's'}"
    ]
    if count:
        parts.append(f"{statement.first_date} to {statement.last_date}")
    if statement.closing_balance is not None:
        opening = statement.closing_balance - statement.total
        as_of = f" on {statement.balance_date}" if statement.balance_date else ""
        parts.append(
            f"closing balance {fmt_money(statement.closing_balance)}{as_of} "
            f"(implies opening balance {fmt_money(opening)})"
        )
    return ", ".join(parts)
