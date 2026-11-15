import shutil
from pathlib import Path

import pytest

DATA = Path(__file__).parent / "data"


@pytest.fixture
def data_copy(tmp_path):
    """Copy fixture files into a temporary folder and return their paths."""

    def copy(*names: str, folder: Path | None = None) -> list[Path]:
        target = folder or tmp_path
        target.mkdir(parents=True, exist_ok=True)
        return [Path(shutil.copy(DATA / name, target / name)) for name in names]

    return copy
