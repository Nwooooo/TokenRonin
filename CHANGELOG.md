# Changelog

## 0.2.0 - 2026-12-30
- Add GitHub Actions CI (Python 3.10 / 3.12, unittest + ruff).
- Add artifact retention: `.lean-dev/originals/` keeps at most
  `LEAN_DEV_MAX_ARTIFACTS` files (default 50), oldest pruned first.
- Add one-click install scripts (`install.ps1`, `install.sh`) with
  existing-directory protection.
- README: English summary, retention and sensitive-log notes.

## 0.1.0 - 2026-12-29
- Initial release: SKILL.md protocol, `lean_output.py` compressor
  with original preservation and line retrieval, references, tests.
