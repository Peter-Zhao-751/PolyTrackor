# Physics Spike — Findings

> Living document. Each spike task appends concrete results here.

## Environment / toolchain
- **Python: use `uv` with a *managed* CPython** (`uv python install 3.12` → 3.12.13). Do **not**
  use homebrew's `python@3.13`/`@3.14`: their `pyexpat` is linked against a newer `libexpat`
  symbol than macOS ships (`Symbol not found: _XML_SetAllocTrackerActivationThreshold`, expected
  in `/usr/lib/libexpat.1.dylib`), which breaks `ensurepip`/`pip`. The managed standalone build is
  self-contained and imports `xml.parsers.expat` fine.
- **Reproducible setup:**
  ```bash
  brew install uv
  uv python install 3.12
  uv venv --python 3.12 .venv
  VIRTUAL_ENV=.venv uv pip install -e . pytest    # dev dep; equivalently ".[dev]" from repo root
  .venv/bin/pytest -q                             # -> 1 passed
  ```
- **pyproject:** setuptools flat-layout auto-discovery fails because the repo has non-package
  top-level dirs (`extractor/`, `extension/`, `docs/`, `tests/`). Fixed with an explicit
  `[tool.setuptools.packages.find]` include list (`polytrackor*`, `polysim*`, `codec*`, `optimizer*`).
- **Versions:** uv 0.11.21 · Python 3.12.13 (managed) · pytest 9.1.0 · Node v25.8.2 · wabt 1.0.41 (`wasm-objdump`/`wasm2wat`).

## Pinned game version
- (filled in Task 3)

## WASM inventory
- (filled in Task 4)

## Headless stepping
- (filled in Task 5)

## Tick rate
- (filled in Task 6)

## Go / No-Go
- (filled in Task 7)
