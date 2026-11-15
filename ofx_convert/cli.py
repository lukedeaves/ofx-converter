"""Command line interface: ofx-convert."""

from __future__ import annotations

import argparse
import os
import re
import sys
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, InvalidOperation
from pathlib import Path

from . import __version__
from .model import Statement
from .processing import (
    check_balance_chain,
    check_opening_balance,
    describe,
    filter_dates,
    group_by_account,
    merge_statements,
    sort_statement,
)
from .readers import READERS, ReadOptions, choose_reader, extensions_for
from .writers import WRITERS, WriteOptions, render

STDIO = "-"

EPILOG = """\
examples:
  Convert a statement to QIF:
    ofx-convert statement.ofx

  Convert every statement in a folder and its subfolders, writing to another folder:
    ofx-convert ~/statements/ -r -o ~/imports/

  Combine overlapping monthly statements into one file per account:
    ofx-convert jan.ofx feb.ofx mar.ofx --merge -o ~/imports/

  Convert a QIF file to OFX:
    ofx-convert old-export.qif -f ofx

  Pipe through the tool, reading stdin and writing stdout:
    cat statement.ofx | ofx-convert - -f csv > statement.csv
"""


def _iso_date(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"expected a date as YYYY-MM-DD, got {text!r}") from exc


def _decimal(text: str) -> Decimal:
    try:
        value = Decimal(text.replace(",", ""))
    except InvalidOperation as exc:
        raise argparse.ArgumentTypeError(f"expected an amount, got {text!r}") from exc
    if not value.is_finite():
        raise argparse.ArgumentTypeError(f"expected an amount, got {text!r}")
    return value


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ofx-convert",
        description=(
            "Convert bank statements between OFX, QIF and CSV.\n\n"
            "Reads OFX (.ofx, .qfx, .qbo) and QIF (.qif) files and writes QIF, CSV or OFX.\n"
            "Each account in a statement is written to its own output file."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=EPILOG,
    )
    parser.add_argument(
        "inputs", nargs="+", metavar="INPUT",
        help="statement files or folders to convert; '-' reads from stdin",
    )
    parser.add_argument(
        "-o", "--output-dir", metavar="DIR",
        help="folder for converted files, or '-' for stdout "
             "(default: the input's folder; stdout when reading stdin)",
    )
    parser.add_argument(
        "-f", "--format", choices=sorted(WRITERS), default="qif",
        help="output format (default: qif)",
    )
    parser.add_argument(
        "-i", "--input-format", choices=sorted(READERS),
        help="input format (default: chosen from the file extension or content)",
    )
    parser.add_argument(
        "-r", "--recursive", action="store_true",
        help="search input folders recursively, mirroring subfolders in the output",
    )
    parser.add_argument(
        "--overwrite", action="store_true",
        help="replace output files that already exist",
    )
    parser.add_argument(
        "--merge", action="store_true",
        help="combine all inputs into one output per account, dropping duplicate transactions",
    )
    parser.add_argument("--start", type=_iso_date, metavar="YYYY-MM-DD",
                        help="only include transactions on or after this date")
    parser.add_argument("--end", type=_iso_date, metavar="YYYY-MM-DD",
                        help="only include transactions on or before this date")
    parser.add_argument(
        "--date-format", metavar="FORMAT",
        help="strftime format for dates in QIF or CSV output, e.g. '%%d/%%m/%%Y' "
             "(default: M/D/YYYY for QIF, YYYY-MM-DD for CSV)",
    )
    parser.add_argument(
        "--qif-dates", choices=("auto", "mdy", "dmy"), default="auto",
        help="date order in QIF input: auto detects it, falling back to month/day/year "
             "(default: auto)",
    )
    parser.add_argument(
        "--qif-account", metavar="NAME", default="unknown",
        help="account name for QIF input without !Account headers (default: unknown)",
    )
    parser.add_argument(
        "--currency", metavar="CODE", default="GBP",
        help="currency for OFX output when the input has none (default: GBP)",
    )
    parser.add_argument(
        "--opening-balance", type=_decimal, metavar="AMOUNT",
        help="check that this opening balance plus the transactions equals the closing "
             "balance (one account only)",
    )
    parser.add_argument("-q", "--quiet", action="store_true",
                        help="only report warnings and errors")
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    return parser


class Reporter:
    """Writes status to stderr, so stdout stays clean for piped output."""

    def __init__(self, quiet: bool) -> None:
        self.quiet = quiet
        self.failures = 0

    def info(self, message: str) -> None:
        if not self.quiet:
            print(message, file=sys.stderr)

    def warn(self, message: str) -> None:
        print(f"warning: {message}", file=sys.stderr)

    def error(self, message: str) -> None:
        self.failures += 1
        print(f"error: {message}", file=sys.stderr)


@dataclass
class Input:
    path: Path | None  # None means stdin
    root: Path | None = None  # the folder it was found in, for mirroring subfolders

    @property
    def label(self) -> str:
        if self.path is None:
            return "<stdin>"
        if self.root is not None:
            return str(self.path.relative_to(self.root))
        return self.path.name

    @property
    def stem(self) -> str:
        return self.path.stem if self.path else "stdin"


def find_files(folder: Path, recursive: bool, extensions: set[str]) -> list[Path]:
    pattern = "**/*" if recursive else "*"
    return sorted(
        path for path in folder.glob(pattern)
        if path.is_file() and path.suffix.lower() in extensions
    )


def collect_inputs(args: argparse.Namespace, report: Reporter) -> list[Input]:
    extensions = extensions_for([args.input_format] if args.input_format else None)
    inputs: list[Input] = []
    seen: set[Path] = set()

    def add(item: Input) -> None:
        if item.path is not None:
            resolved = item.path.resolve()
            if resolved in seen:
                return
            seen.add(resolved)
        inputs.append(item)

    for raw in args.inputs:
        if raw == STDIO:
            add(Input(None))
            continue
        path = Path(raw).expanduser()
        if path.is_dir():
            root = path.resolve()
            files = find_files(root, args.recursive, extensions)
            if not files:
                report.error(f"no statement files found in {path}")
            for file in files:
                add(Input(file, root))
        elif path.is_file():
            if not args.input_format and path.suffix.lower() not in extensions:
                expected = ", ".join(sorted(extensions))
                report.error(f"not a supported file: {path} (expected {expected}, or use -i)")
                continue
            add(Input(path.resolve()))
        else:
            report.error(f"input does not exist: {path}")
    return inputs


def read_input(item: Input, args: argparse.Namespace, report: Reporter) -> list[Statement]:
    data = sys.stdin.buffer.read() if item.path is None else item.path.read_bytes()
    reader = choose_reader(item.path, data, args.input_format)
    options = ReadOptions(qif_dates=args.qif_dates, qif_account=args.qif_account,
                          warn=report.warn)
    return [sort_statement(s) for s in reader.read(data, item.label, options)]


def safe_name(text: str) -> str:
    return re.sub(r"[^\w.-]+", "_", text).strip("._") or "account"


def default_output_dir(item: Input) -> Path:
    if item.path is None:
        return Path.cwd()
    return item.root or item.path.parent


@dataclass
class Job:
    destination: Path | None  # None means stdout
    statements: list[Statement]
    label: str


def plan_jobs(
    loaded: list[tuple[Input, list[Statement]]],
    args: argparse.Namespace,
    to_stdout: bool,
    report: Reporter,
) -> list[Job]:
    extension = WRITERS[args.format].extension
    output_dir = Path(args.output_dir).expanduser() if args.output_dir else None

    if args.merge:
        merged = []
        everything = [s for _, statements in loaded for s in statements]
        for group in group_by_account(everything).values():
            statement, dropped = merge_statements(group)
            report.info(
                f"account {statement.account_id}: merged {len(group)} statement(s) into "
                f"{len(statement.transactions)} transactions, dropped {dropped} duplicate(s)"
            )
            merged.append(statement)
        if to_stdout:
            return [Job(None, merged, "merged")]
        folder = output_dir or default_output_dir(loaded[0][0])
        return [
            Job(folder / f"{safe_name(s.account_id)}.{extension}", [s],
                f"account {s.account_id}")
            for s in merged
        ]

    if to_stdout:
        return [Job(None, [s for _, statements in loaded for s in statements], "output")]

    jobs = []
    for item, statements in loaded:
        folder = output_dir or default_output_dir(item)
        if item.root is not None and item.path is not None:
            folder = folder / item.path.relative_to(item.root).parent
        if len(statements) == 1:
            jobs.append(Job(folder / f"{item.stem}.{extension}", statements, item.label))
        else:
            for statement in statements:
                name = f"{item.stem}_{safe_name(statement.account_id)}.{extension}"
                jobs.append(Job(folder / name, [statement],
                                f"{item.label} (account {statement.account_id})"))
    return jobs


def write_jobs(jobs: list[Job], inputs: list[Input], args: argparse.Namespace,
               report: Reporter) -> None:
    writer = WRITERS[args.format]
    options = WriteOptions(date_format=args.date_format, currency=args.currency)
    input_paths = {item.path.resolve() for item in inputs if item.path is not None}
    planned: set[Path] = set()

    for job in jobs:
        if job.destination is not None and not any(s.transactions for s in job.statements):
            report.warn(f"{job.label}: no transactions in the selected dates; nothing written")
            continue
        try:
            content = render(writer, job.statements, options)
        except Exception as exc:  # noqa: BLE001 - report and continue with remaining files
            report.error(f"failed to write {job.label}: {exc}")
            continue

        if job.destination is None:
            sys.stdout.write(content)
            sys.stdout.flush()
            continue

        destination = job.destination.resolve()
        if destination in input_paths:
            report.error(f"{job.label}: output {destination} would replace an input file; "
                         "use -o to choose another folder")
            continue
        if destination in planned:
            report.error(f"{job.label}: another input already writes to {destination}; "
                         "use -i or separate runs")
            continue
        planned.add(destination)
        if destination.exists() and not args.overwrite:
            report.error(f"{destination} already exists; use --overwrite to replace it")
            continue
        try:
            destination.parent.mkdir(parents=True, exist_ok=True)
            mode = "w" if args.overwrite else "x"
            with destination.open(mode, encoding="utf-8", newline="") as handle:
                handle.write(content)
        except OSError as exc:
            report.error(f"failed to write {destination}: {exc}")
            continue
        report.info(f"{job.label} -> {destination}")


def run(args: argparse.Namespace, report: Reporter) -> int:
    inputs = collect_inputs(args, report)

    loaded: list[tuple[Input, list[Statement]]] = []
    for item in inputs:
        try:
            loaded.append((item, read_input(item, args, report)))
        except Exception as exc:  # noqa: BLE001 - report and continue with remaining files
            report.error(f"failed to convert {item.label}: {exc}")
    if not loaded:
        return 1

    everything = [s for _, statements in loaded for s in statements]
    for statement in everything:
        report.info(describe(statement))

    groups = group_by_account(everything)
    for group in groups.values():
        for warning in check_balance_chain(group):
            report.warn(warning)

    if args.opening_balance is not None:
        if len(groups) != 1:
            report.error(f"--opening-balance needs exactly one account, but the input has "
                         f"{len(groups)}")
            return 1
        ok, message = check_opening_balance(next(iter(groups.values())), args.opening_balance)
        if ok:
            report.info(message)
        else:
            report.warn(message)

    if args.start or args.end:
        loaded = [
            (item, [filter_dates(s, args.start, args.end) for s in statements])
            for item, statements in loaded
        ]

    to_stdout = args.output_dir == STDIO or (
        args.output_dir is None and any(item.path is None for item in inputs)
    )
    write_jobs(plan_jobs(loaded, args, to_stdout, report), inputs, args, report)
    return 1 if report.failures else 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.inputs.count(STDIO) > 1:
        parser.error("stdin ('-') can only be given once")
    if args.start and args.end and args.start > args.end:
        parser.error("--start is after --end")
    if args.date_format:
        if not WRITERS[args.format].date_format_configurable:
            parser.error(f"--date-format does not apply to {args.format} output, "
                         "which has a fixed date format")
        try:
            date(2024, 1, 31).strftime(args.date_format)
        except ValueError as exc:
            parser.error(f"invalid --date-format: {exc}")

    report = Reporter(args.quiet)
    try:
        return run(args, report)
    except BrokenPipeError:
        # The reader of a pipe went away (e.g. `| head`); stop quietly.
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
