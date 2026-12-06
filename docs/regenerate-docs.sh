#!/usr/bin/env bash
# Regenerate the auto-generated code documentation under docs/api/.
#
# Python API docs come from docstrings via pdoc; JavaScript docs come from
# JSDoc comments via the jsdoc npm package. Re-run this after changing any
# docstring or JSDoc comment so the hosted docs stay current.
#
# Usage:  docs/regenerate-docs.sh
set -euo pipefail
cd "$(dirname "$0")/.."

VENV=.venv-docs
if [ ! -x "$VENV/bin/pdoc" ]; then
    python3 -m venv "$VENV"
    "$VENV/bin/pip" install -q pdoc -r requirements.txt
fi

rm -rf docs/api
PYTHONPATH=. "$VENV/bin/pdoc" -o docs/api --docformat google \
    src.app src.customer src.kitchen src.staff \
    generate_customer_data generate_customer_table generate_nutritional_value

npm exec --yes --package=jsdoc -- jsdoc \
    src/customer/static/customer.js src/staff/static/staff.js \
    -d docs/api/js

echo "Docs regenerated under docs/api/ (open docs/api/index.html)."
