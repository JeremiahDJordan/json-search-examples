#!/usr/bin/env bash
set -euo pipefail
cd "${0%/*}/.."
# shellcheck source=cluster/checks.bash
source cluster/checks.bash
check_tools check git

# Check both the ignore rule and the index. A forced add bypasses .gitignore.
git check-ignore -q --no-index dist/ || { echo 'dist/ must be ignored' >&2; exit 1; }
if [[ -n $(git ls-files -- dist/) || -n $(git ls-files --others --exclude-standard -- dist/) ]]; then
    echo 'Remove dist/ from the Git index and keep its contents ignored' >&2
    exit 1
fi
