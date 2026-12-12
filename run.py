#!/usr/bin/env python3
"""Start DocuMind locally. No install step, no API key, no account.

    python3 run.py
    python3 run.py --port 8765
"""
import argparse
from pathlib import Path

from documind.app import serve


def main():
    parser = argparse.ArgumentParser(description="DocuMind — local document intelligence")
    parser.add_argument("--port", type=int, default=8765, help="Local port (default 8765)")
    parser.add_argument("--host", default="127.0.0.1",
                        help="Bind address. Keep 127.0.0.1 unless you know why you are changing it.")
    args = parser.parse_args()
    serve(host=args.host, port=args.port, db_path=Path(__file__).parent / "data" / "documind.db")


if __name__ == "__main__":
    main()
