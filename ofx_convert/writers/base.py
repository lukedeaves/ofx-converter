from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal
from typing import TextIO

from ..model import Statement


@dataclass(frozen=True)
class WriteOptions:
    date_format: str | None = None  # strftime format; None uses the writer's default
    currency: str = "GBP"  # used for OFX output when the source has no currency


@dataclass(frozen=True)
class Writer:
    name: str
    extension: str
    write: Callable[[TextIO, list[Statement], WriteOptions], None]
    date_format_configurable: bool = True


def format_amount(amount: Decimal) -> str:
    """Two decimal places, without rounding away any extra precision."""
    rounded = amount.quantize(Decimal("0.01"))
    return format(rounded if rounded == amount else amount, "f")
