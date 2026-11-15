import subprocess
import sys
from pathlib import Path

import pytest

from conftest import DATA
from ofx_convert.cli import main

PROJECT = Path(__file__).resolve().parent.parent


def test_single_file_to_qif(data_copy, capsys):
    [source] = data_copy("bank_jan.ofx")
    assert main([str(source)]) == 0
    output = source.with_suffix(".qif").read_text()
    assert output.startswith("!Type:Bank\nD1/5/2024\nT-150.00\n")
    err = capsys.readouterr().err
    assert "bank_jan.ofx -> " in err
    assert "implies opening balance 500.00" in err


def test_refuses_to_overwrite_without_flag(data_copy, capsys):
    [source] = data_copy("bank_jan.ofx")
    destination = source.with_suffix(".qif")
    destination.write_text("keep me")
    assert main([str(source)]) == 1
    assert destination.read_text() == "keep me"
    assert "already exists; use --overwrite" in capsys.readouterr().err

    assert main([str(source), "--overwrite"]) == 0
    assert destination.read_text().startswith("!Type:Bank")


def test_never_overwrites_an_input(data_copy, capsys):
    [source] = data_copy("bank_jan.ofx")
    assert main([str(source), "-f", "ofx", "--overwrite"]) == 1
    assert "would replace an input file" in capsys.readouterr().err
    assert "<BANKID>070116" in source.read_text()


def test_multi_account_file_writes_one_file_per_account(data_copy, tmp_path):
    [source] = data_copy("multi_account.ofx")
    assert main([str(source), "-o", str(tmp_path / "out")]) == 0
    assert sorted(p.name for p in (tmp_path / "out").iterdir()) == [
        "multi_account_11111111.qif", "multi_account_22222222.qif"]
    assert "TRANSFER FROM CURRENT" in (tmp_path / "out/multi_account_22222222.qif").read_text()


def test_credit_card_qif(data_copy):
    [source] = data_copy("credit_card.ofx")
    assert main([str(source)]) == 0
    assert source.with_suffix(".qif").read_text().startswith("!Type:CCard\n")


def test_folder_recursive_mirrors_subfolders(data_copy, tmp_path):
    data_copy("bank_jan.ofx", folder=tmp_path / "in")
    data_copy("simple.qif", folder=tmp_path / "in" / "2023")
    assert main([str(tmp_path / "in"), "-r", "-o", str(tmp_path / "out"), "-f", "csv"]) == 0
    assert (tmp_path / "out/bank_jan.csv").exists()
    assert (tmp_path / "out/2023/simple.csv").exists()


def test_folder_input_format_filter(data_copy, tmp_path):
    data_copy("bank_jan.ofx", "simple.qif", folder=tmp_path / "in")
    assert main([str(tmp_path / "in"), "-i", "qif", "-o", str(tmp_path / "out")]) == 0
    assert [p.name for p in (tmp_path / "out").iterdir()] == ["simple.qif"]


def test_two_inputs_that_would_write_the_same_file(data_copy, tmp_path, capsys):
    data_copy("bank_jan.ofx", folder=tmp_path / "in")
    (tmp_path / "in/bank_jan.qif").write_text((DATA / "simple.qif").read_text())
    assert main([str(tmp_path / "in"), "-f", "csv", "-o", str(tmp_path / "out")]) == 1
    assert "already writes to" in capsys.readouterr().err


def test_empty_folder_and_missing_input(tmp_path, capsys):
    assert main([str(tmp_path)]) == 1
    assert main([str(tmp_path / "nope.ofx")]) == 1
    err = capsys.readouterr().err
    assert "no statement files found" in err
    assert "input does not exist" in err


def test_unsupported_extension(tmp_path, capsys):
    path = tmp_path / "statement.txt"
    path.write_text("x")
    assert main([str(path)]) == 1
    assert "not a supported file" in capsys.readouterr().err


def test_missing_amount_fails_but_other_files_convert(data_copy, tmp_path, capsys):
    data_copy("missing_amount.ofx", "bank_jan.ofx", folder=tmp_path / "in")
    assert main([str(tmp_path / "in"), "-o", str(tmp_path / "out")]) == 1
    assert (tmp_path / "out/bank_jan.qif").exists()
    assert not (tmp_path / "out/missing_amount.qif").exists()
    assert "Missing Transaction Amount" in capsys.readouterr().err


def test_merge_combines_and_deduplicates(data_copy, tmp_path, capsys):
    jan, feb = data_copy("bank_jan.ofx", "bank_feb.ofx")
    assert main([str(feb), str(jan), "--merge", "-f", "csv", "-o", str(tmp_path / "out")]) == 0
    lines = (tmp_path / "out/12345678.csv").read_text().splitlines()
    assert len(lines) == 1 + 7
    assert [line.split(",")[7] for line in lines[1:]] == ["J1", "J2", "J3", "J4", "J5", "F1", "F2"]
    assert "dropped 1 duplicate(s)" in capsys.readouterr().err


def test_balance_gap_warning(data_copy, capsys):
    jan, feb = data_copy("bank_jan.ofx", "bank_feb.ofx")
    feb.write_text(feb.read_text().replace("<TRNAMT>-100.00", "<TRNAMT>-90.00"))
    assert main([str(jan), str(feb), "-o", "-"]) == 0
    assert "warning: account 12345678: balances do not reconcile" in capsys.readouterr().err


def test_opening_balance_option(data_copy, capsys):
    [jan] = data_copy("bank_jan.ofx")
    assert main([str(jan), "-o", "-", "--opening-balance", "500"]) == 0
    assert "matches the closing balance" in capsys.readouterr().err
    assert main([str(jan), "-o", "-", "--opening-balance", "1,000.00"]) == 0
    assert "warning:" in capsys.readouterr().err


def test_opening_balance_needs_one_account(data_copy, capsys):
    [source] = data_copy("multi_account.ofx")
    assert main([str(source), "-o", "-", "--opening-balance", "0"]) == 1
    assert "exactly one account" in capsys.readouterr().err


def test_start_and_end_filters(data_copy, capsys):
    [jan] = data_copy("bank_jan.ofx")
    assert main([str(jan), "-o", "-", "-f", "csv", "--start", "2024-01-10",
                 "--end", "2024-01-15", "-q"]) == 0
    out = capsys.readouterr().out.splitlines()
    assert [line.split(",")[7] for line in out[1:]] == ["J2", "J3", "J4"]


def test_filter_leaving_nothing_writes_nothing(data_copy, capsys):
    [jan] = data_copy("bank_jan.ofx")
    assert main([str(jan), "--start", "2025-01-01"]) == 0
    assert not jan.with_suffix(".qif").exists()
    assert "nothing written" in capsys.readouterr().err


def test_qif_to_ofx(data_copy):
    [source] = data_copy("multi_account.qif")
    assert main([str(source), "-f", "ofx", "-q"]) == 0
    bank = source.with_name("multi_account_Current_Account.ofx").read_text()
    card = source.with_name("multi_account_Visa.ofx").read_text()
    assert "<STMTRS>" in bank
    assert "<CCSTMTRS>" in card and "Books &amp; Co" in card


def test_date_format_option(data_copy, capsys):
    [source] = data_copy("bank_jan.ofx")
    assert main([str(source), "-o", "-", "--date-format", "%d/%m/%Y", "-q"]) == 0
    assert "D05/01/2024" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (["x.ofx", "-f", "ofx", "--date-format", "%d"], "does not apply to ofx"),
        (["x.ofx", "--start", "2024-02-01", "--end", "2024-01-01"], "--start is after --end"),
        (["x.ofx", "--start", "01/02/2024"], "YYYY-MM-DD"),
        (["-", "-"], "only be given once"),
        (["x.ofx", "--opening-balance", "lots"], "expected an amount"),
    ],
)
def test_argument_errors(args, message, capsys):
    with pytest.raises(SystemExit) as exc:
        main(args)
    assert exc.value.code == 2
    assert message in capsys.readouterr().err


def run_module(args: list[str], stdin: bytes) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "ofx_convert", *args],
        input=stdin, capture_output=True, cwd=PROJECT, check=False,
    )


def test_pipe_ofx_through_stdin_and_stdout():
    result = run_module(["-", "-f", "csv"], (DATA / "bank_jan.ofx").read_bytes())
    assert result.returncode == 0, result.stderr
    lines = result.stdout.decode().splitlines()
    assert lines[0].startswith("account_id,date,amount")
    assert len(lines) == 6
    assert b"<stdin>: account 12345678" in result.stderr


def test_pipe_detects_qif_on_stdin():
    result = run_module(["-", "-f", "ofx", "-q"], (DATA / "dmy.qif").read_bytes())
    assert result.returncode == 0, result.stderr
    assert result.stdout.startswith(b"OFXHEADER:100")
    assert b"<DTPOSTED>20240131</DTPOSTED>" in result.stdout
    assert result.stderr == b""


def test_version(capsys):
    with pytest.raises(SystemExit):
        main(["--version"])
    assert capsys.readouterr().out.startswith("ofx-convert ")
