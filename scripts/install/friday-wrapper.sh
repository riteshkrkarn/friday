#!/usr/bin/env bash
# friday-wrapper.sh — symlinked to ~/.local/bin/friday.
# Activates the managed venv and execs the real Friday CLI.

OPENJARVIS_HOME="${FRIDAY_HOME:-${OPENJARVIS_HOME:-$HOME/.openjarvis}}"
VENV="$OPENJARVIS_HOME/.venv"

if [[ ! -d "$VENV" ]]; then
    echo "friday: venv not found at $VENV" >&2
    echo "Re-run the installer: curl -fsSL https://raw.githubusercontent.com/riteshkrkarn/friday/main/scripts/install/install.sh | bash" >&2
    exit 1
fi

exec "$VENV/bin/friday" "$@"
