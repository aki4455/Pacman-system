#!/bin/bash
# ---------------------------------------------------------------------------
#  Maze Chase AI - launcher for macOS (and Linux).
#  Mac: double-click this file in Finder.   Terminal: bash run.command
#  Options are passed on, for example:      bash run.command --demo
# ---------------------------------------------------------------------------
cd "$(dirname "$0")" || exit 1
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"     # where uv and python usually are

# 1. The project's own environment, if it is already set up
if [ -x .venv/bin/python ] && .venv/bin/python -c "import pygame" >/dev/null 2>&1; then
    exec .venv/bin/python main.py "$@"
fi

# 2. uv installs the right Python and pygame by itself
if command -v uv >/dev/null 2>&1; then
    exec uv run main.py "$@"
fi

# 3. Plain Python 3.10 - 3.13 (pygame has no ready-made build for other versions):
#    create .venv once and install pygame into it
for python in python3.13 python3.12 python3.11 python3.10 python3; do
    if command -v "$python" >/dev/null 2>&1 &&
       "$python" -c "import sys; sys.exit(not (3, 10) <= sys.version_info[:2] <= (3, 13))"; then
        echo "First start: setting up .venv with $python ..."
        "$python" -m venv .venv && .venv/bin/python -m pip install --quiet "pygame>=2.6.1" || exit 1
        exec .venv/bin/python main.py "$@"
    fi
done

echo "Python 3.10 - 3.13 was not found (the python3 that comes with macOS is too old)."
echo "Easiest fix - install uv, then start this file again:"
echo "    curl -LsSf https://astral.sh/uv/install.sh | sh"
exit 1
