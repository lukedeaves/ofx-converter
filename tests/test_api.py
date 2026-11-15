from pathlib import Path

import ofx_convert

DATA = Path(__file__).parent / "data"


def test_all_names_exist():
    for name in ofx_convert.__all__:
        assert hasattr(ofx_convert, name), name


def test_convert_with_top_level_api():
    path = DATA / "bank_jan.ofx"
    data = path.read_bytes()
    reader = ofx_convert.choose_reader(path, data)
    statements = [
        ofx_convert.sort_statement(s)
        for s in reader.read(data, str(path), ofx_convert.ReadOptions())
    ]
    assert statements and all(isinstance(s, ofx_convert.Statement) for s in statements)

    text = ofx_convert.render(ofx_convert.WRITERS["qif"], statements, ofx_convert.WriteOptions())
    assert text.startswith("!")
