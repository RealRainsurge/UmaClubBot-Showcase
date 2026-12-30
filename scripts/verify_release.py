"""Run the provider-independent release gate used locally and in CI."""

import argparse
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def run(*command):
    print("+", " ".join(command), flush=True)
    subprocess.run(command, cwd=ROOT, check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--skip-tests",
        action="store_true",
        help="Run fast source/package checks without the unittest suite.",
    )
    args = parser.parse_args()
    run("git", "diff", "--check")
    run(sys.executable, "scripts/scan_tracked_secrets.py")
    run(sys.executable, "scripts/generate_postgresql_baseline.py", "--check")
    run(sys.executable, "-m", "compileall", "-q", ".")
    if not args.skip_tests:
        run(sys.executable, "-m", "unittest", "discover", "-s", "tests")
    print("Release verification passed.")


if __name__ == "__main__":
    main()
