#!/bin/sh
# DocuMind — start locally. No install step, no API key.
# Usage: ./run.sh   (then open http://127.0.0.1:8765)
cd "$(dirname "$0")"
exec python3 run.py "$@"
