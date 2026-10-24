#!/usr/bin/env bash
# Stage shared libs/, contracts/, and vendored Python deps so that
# `serverless deploy` includes them in the Lambda zip. Idempotent.
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(cd ../.. && pwd)"

# Locate the venv python so we don't depend on pip being on PATH.
if [ -f "$ROOT/.venv/Scripts/python.exe" ]; then
    PYTHON="$ROOT/.venv/Scripts/python.exe"   # Windows (Git Bash, cmd, PowerShell)
elif [ -f "$ROOT/.venv/bin/python" ]; then
    PYTHON="$ROOT/.venv/bin/python"           # macOS / Linux
else
    echo "ERROR: no venv python found under $ROOT/.venv" >&2
    echo "Create one first: python -m venv .venv" >&2
    exit 1
fi

# 1. Stage the shared Python packages.
rm -rf libs contracts
cp -r "$ROOT/libs" .
cp -r "$ROOT/contracts" .

# 2. Vendor runtime dependencies into ./vendor (Lambda reads them via PYTHONPATH).
rm -rf vendor
mkdir -p vendor
"$PYTHON" -m pip install -r "$ROOT/requirements-dev.txt" \
    --target ./vendor \
    --no-deps \
    --quiet

echo "Staged libs/, contracts/, and vendor/ into $(pwd)"
echo "Next: serverless deploy"