"""Run the backend test files in parallel. Each test owns a separate PostgreSQL schema."""

import os
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1] / "backend"
WORKERS = 6


def run(files):
    command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", *files]
    done = subprocess.run(
        command,
        cwd=BACKEND,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env={**os.environ, "PYTHONUTF8": "1"},
        check=False,
    )
    return done.returncode, done.stdout + done.stderr


def main():
    sys.stdout.reconfigure(encoding="utf-8")  # Replies are in many scripts.
    # One file per process keeps slow files from queueing behind each other.
    files = sorted(
        (BACKEND / "tests").glob("test_*.py"), key=lambda f: -f.stat().st_size
    )
    chosen = sys.argv[1:] or [f"tests/{f.name}" for f in files]
    began = time.monotonic()
    failed = 0
    with ThreadPoolExecutor(WORKERS) as pool:
        for name, (code, output) in zip(chosen, pool.map(lambda f: run([f]), chosen)):
            print(f"{name}: {output.strip().splitlines()[-1]}")
            if code:
                failed += 1
                print(output)
    print(f"{len(chosen)} files, {failed} failed, {time.monotonic() - began:.0f}s")
    return bool(failed)


if __name__ == "__main__":
    sys.exit(main())
