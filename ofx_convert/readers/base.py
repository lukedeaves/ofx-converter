from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field

from ..model import Statement


def _ignore(_message: str) -> None:
    pass


@dataclass(frozen=True)
class ReadOptions:
    qif_dates: str = "auto"  # auto, mdy or dmy
    qif_account: str = "unknown"  # account name for QIF files without !Account headers
    warn: Callable[[str], None] = field(default=_ignore)


@dataclass(frozen=True)
class Reader:
    name: str
    extensions: tuple[str, ...]
    read: Callable[[bytes, str, ReadOptions], list[Statement]]
    sniff: Callable[[bytes], bool]


def strip_preamble(data: bytes) -> bytes:
    """The start of the file without a byte order mark or leading whitespace."""
    return data[:4096].removeprefix(b"\xef\xbb\xbf").lstrip()
