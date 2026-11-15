PYTHON ?= python3

.PHONY: help dev test build check publish-test publish clean

help:
	@echo "make dev           install the package in editable mode with test and build tools"
	@echo "make test          run the test suite"
	@echo "make build         run tests, then build sdist and wheel into dist/ and check them"
	@echo "make publish-test  build, then upload dist/ to TestPyPI"
	@echo "make publish       build, then upload dist/ to PyPI"
	@echo "make clean         remove build output"

dev:
	$(PYTHON) -m pip install -e '.[dev]'

test:
	$(PYTHON) -m pytest

build: clean test
	$(PYTHON) -m build
	$(PYTHON) -m twine check --strict dist/*

check:
	$(PYTHON) -m twine check --strict dist/*

publish-test: build
	$(PYTHON) -m twine upload --repository testpypi dist/*

publish: build
	$(PYTHON) -m twine upload dist/*

clean:
	rm -rf build dist *.egg-info ofx_convert.egg-info
