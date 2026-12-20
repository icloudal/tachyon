#!/usr/bin/env bash
# Alle Prüfungen: Stil, Sicherheit, Abhängigkeiten, Tests
set -euo pipefail
cd "$(dirname "$0")/.."
ruff check .
ruff format --check .
bandit -q -c pyproject.toml -r . -ll
pip-audit -r requirements.txt --require-hashes --disable-pip
python -m pytest
