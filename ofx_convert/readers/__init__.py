"""Input formats. Add a format by writing a module with a READER and listing it here."""

from __future__ import annotations

from pathlib import Path

from ..model import ConversionError
from . import ofx, qif
from .base import Reader, ReadOptions

READERS: dict[str, Reader] = {reader.name: reader for reader in (ofx.READER, qif.READER)}

__all__ = ["READERS", "ReadOptions", "Reader", "choose_reader", "extensions_for"]


def extensions_for(names: list[str] | None = None) -> set[str]:
    readers = [READERS[n] for n in names] if names else READERS.values()
    return {ext for reader in readers for ext in reader.extensions}


def choose_reader(path: Path | None, data: bytes, forced: str | None = None) -> Reader:
    """Pick a reader by explicit choice, then file extension, then file content."""
    if forced:
        return READERS[forced]
    if path is not None:
        suffix = path.suffix.lower()
        for reader in READERS.values():
            if suffix in reader.extensions:
                return reader
    for reader in READERS.values():
        if reader.sniff(data):
            return reader
    names = ", ".join(READERS)
    raise ConversionError(f"cannot tell the input format; use -i to choose one of: {names}")
