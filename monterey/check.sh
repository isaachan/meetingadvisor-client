#!/bin/sh
set -eu
compat=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
root=$(dirname "$compat")
cd "$root"
export PYTHONDONTWRITEBYTECODE=1
export QT_QPA_PLATFORM=offscreen
export PYTHONPATH="$compat/src:$compat:$root/gui/src:$root/recorder/src"
python=$compat/.venv/bin/python
"$compat/.venv/bin/ruff" check "$compat" "$root/gui/src" "$root/gui/tests" "$root/recorder/src" "$root/recorder/tests"
"$compat/.venv/bin/pyright" --project "$compat"
"$compat/.venv/bin/pyright" --project "$root/gui" --pythonpath "$python"
"$compat/.venv/bin/pyright" --project "$root/recorder" --pythonpath "$python"
"$python" "$compat/tools/compile_helpers.py"
"$python" -m unittest discover -s "$compat/tests" -v
"$python" -m unittest discover -s "$root/gui/tests" -v
"$python" -m unittest discover -s "$root/recorder/tests" -v
