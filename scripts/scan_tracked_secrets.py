"""Fail when committable source contains a recognizable production secret."""

import re
import subprocess
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DISCORD_TOKEN_PATTERN = re.compile(
    rb"(?<![A-Za-z0-9_-])[A-Za-z0-9_-]{20,}\.[A-Za-z0-9_-]{6,}\."
    rb"[A-Za-z0-9_-]{20,}(?![A-Za-z0-9_-])"
)
PRIVATE_KEY_PATTERN = re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")
DATABASE_CREDENTIAL_PATTERN = re.compile(
    rb"postgres(?:ql)?(?:\+[A-Za-z0-9_]+)?://[^\s:/@]+:[^\s@]+@",
    re.IGNORECASE,
)


def committable_files():
    output = subprocess.check_output(
        [
            "git",
            "ls-files",
            "-z",
            "--cached",
            "--others",
            "--exclude-standard",
        ],
        cwd=ROOT,
    )
    return [ROOT / item.decode("utf-8") for item in output.split(b"\0") if item]


def scan():
    findings = []
    for path in committable_files():
        try:
            content = path.read_bytes()
        except OSError:
            continue
        for label, pattern in (
            ("Discord token", DISCORD_TOKEN_PATTERN),
            ("private key", PRIVATE_KEY_PATTERN),
            ("database credentials", DATABASE_CREDENTIAL_PATTERN),
        ):
            if pattern.search(content):
                findings.append(f"{path.relative_to(ROOT)}: possible {label}")
    return findings


def main():
    findings = scan()
    if findings:
        raise SystemExit("Committable secret scan failed:\n" + "\n".join(findings))
    print("Committable secret scan passed.")


if __name__ == "__main__":
    main()
