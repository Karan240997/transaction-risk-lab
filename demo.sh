#!/bin/sh
set -eu
cd "$(dirname "$0")"
PYTHON="${PYTHON:-python3}"
"$PYTHON" risk_lab.py --output "${1:-build}"
"$PYTHON" demo.py --report "${1:-build}/report.json" --output "${1:-build}/risk-desk.html"
