# OFX to QIF and CSV Converter

Convert OFX bank statement files to QIF for import into [Manager.io](https://www.manager.io).

Banks such as Nationwide export statements in OFX format. Manager.io imports QIF. This tool bridges the gap.

## Requirements

- Python 3.10+
- [ofxparse](https://pypi.org/project/ofxparse/)

## Installation

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

## Usage

Convert a single statement:

```bash
python ofx_convert.py statement.ofx
```

Convert all OFX files in a folder:

```bash
python ofx_convert.py ~/Downloads/statements/
```

Write output to a different folder:

```bash
python ofx_convert.py statement.ofx -o ~/imports/
```

Search a folder recursively:

```bash
python ofx_convert.py ~/statements/ -o ~/imports/ -r
```

Export as CSV instead of QIF (e.g. for reviewing in a spreadsheet):

```bash
python ofx_convert.py statement.ofx -f csv
```

## Options

```
positional arguments:
  input       OFX file or folder of OFX files to convert

options:
  -o DIR      Folder for converted files (default: same folder as the input)
  -f FORMAT   Output format: qif or csv (default: qif)
  -r          Search input folder recursively for OFX files
```

## Supported file extensions

`.ofx`, `.qfx`, `.qbo`

## Supported account types

Only bank accounts (`!Type:Bank`) are supported. Credit card and investment account types are not handled.

## License

See [LICENSE.md](LICENSE.md).
