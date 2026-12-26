#!/usr/bin/env python3
"""Read-only screening of tracked files and reachable Git history before publication."""
import argparse
import re
import subprocess
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parent.parent
PATTERNS = {
    "private key": re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH |DSA )?PRIVATE KEY-----"),
    "GitHub token": re.compile(rb"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})\b"),
    "AWS access key": re.compile(rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
}
MAX_BYTES = 2 * 1024 * 1024


def sensitive_path(name):
    path = PurePosixPath(name)
    base = path.name.lower()
    return (base == ".env" or (base.startswith(".env.") and base != ".env.example")
            or base.endswith((".pem", ".key", ".p12", ".pfx", ".dump", ".db", ".sqlite", ".sqlite3")))


def findings(name, content):
    result = []
    if sensitive_path(name):
        result.append("sensitive filename")
    if len(content) <= MAX_BYTES and b"\0" not in content:
        result.extend(label for label, pattern in PATTERNS.items() if pattern.search(content))
    return result


def git(*args):
    return subprocess.check_output(["git", *args], cwd=ROOT)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tree-only", action="store_true", help="Skip reachable Git history")
    args = parser.parse_args()
    alerts = set()
    skipped = 0
    for raw in git("ls-files", "-z").split(b"\0"):
        if not raw:
            continue
        name = raw.decode("utf-8", "surrogateescape")
        path = ROOT / name
        if not path.is_file() or path.is_symlink():
            continue
        if path.stat().st_size > MAX_BYTES:
            skipped += 1
            data = b""
        else:
            data = path.read_bytes()
        for label in findings(name, data):
            alerts.add(("working tree", name, label))
    if not args.tree_only:
        for entry in git("rev-list", "--objects", "--all").splitlines():
            oid, _, raw_name = entry.partition(b" ")
            if not raw_name:
                continue
            name = raw_name.decode("utf-8", "surrogateescape")
            if git("cat-file", "-t", oid.decode()).strip() != b"blob":
                continue
            size = int(git("cat-file", "-s", oid.decode()))
            if size > MAX_BYTES:
                skipped += 1
                data = b""
            else:
                data = git("cat-file", "blob", oid.decode())
            for label in findings(name, data):
                alerts.add((oid.decode()[:12], name, label))
    for revision, name, label in sorted(alerts):
        print(f"REVIEW {revision} {name}: {label}")
    print(f"Screening complete. Findings: {len(alerts)}. Oversized entries: {skipped}.")
    print("Binary contents and unrecognized secrets are not scanned. Review data, images and history manually.")
    return bool(alerts)


if __name__ == "__main__":
    raise SystemExit(main())
