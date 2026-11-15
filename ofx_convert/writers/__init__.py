"""Output formats. Add a format by writing a module with a WRITER and listing it here."""

from __future__ import annotations

import io

from ..model import Statement
from . import csvfile, ofx, qif
from .base import WriteOptions, Writer

WRITERS: dict[str, Writer] = {
    writer.name: writer for writer in (qif.WRITER, csvfile.WRITER, ofx.WRITER)
}

__all__ = ["WRITERS", "WriteOptions", "Writer", "render"]


def render(writer: Writer, statements: list[Statement], options: WriteOptions) -> str:
    """Produce the whole output in memory so a failure never leaves a partial file."""
    buffer = io.StringIO(newline="")
    writer.write(buffer, statements, options)
    return buffer.getvalue()
