"""Repository safety check, run by the gate on every PR and usable as a pre-commit hook.

Rejects what the force-push of 2026-12-12 used to plant malware, and similar tricks:
- editor or tool configs that run code when a folder is opened (.vscode/, tasks with
  runOn folderOpen, .githooks/, .husky/)
- code that loads a payload from a blockchain transaction or pipes a download into a shell
- extremely long lines in code files (obfuscated code hidden after whitespace)
- unpinned packages in the pipeline lock file

Checks the files git tracks plus the staged ones. Exit code 1 lists every finding.

Usage:  python tools/check_repo.py [--root DIR]
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

FORBIDDEN_DIRS = (".vscode/", ".githooks/", ".husky/", ".devcontainer/")
CODE_EXT = {".py", ".js", ".mjs", ".cjs", ".ts", ".sh", ".bash", ".cmd", ".bat", ".ps1", ".json", ".yaml", ".yml"}
MAX_LINE = 1000
PATTERNS = [
    (re.compile(r"runOn['\"]?\s*:\s*['\"]folderOpen"), "task that runs when the folder is opened"),
    (re.compile(r"allowAutomaticTasks"), "setting that allows automatic tasks"),
    (re.compile(r"ethplorer|eth_getTransaction|getAddressTransactions|publicnode\.com|trongrid|bsc-dataseed",
                re.I), "payload lookup on a blockchain"),
    (re.compile(r"(curl|wget)[^\n|]*\|\s*(ba|z)?sh\b"), "download piped into a shell"),
    (re.compile(r"require\(['\"](node:)?child_process['\"]\)"), "Node child_process"),
    (re.compile(r"""Popen\(\s*\[\s*['"]node['"]"""), "Python starting node"),
]
LOCK_FILES = ("requirements-pipeline.txt",)
SELF = "tools/check_repo.py"


def tracked_files(root):
    out = subprocess.run(["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                         cwd=root, capture_output=True, check=True).stdout
    return [p for p in out.decode().split("\0") if p]


def read_text(path):
    raw = path.read_bytes()
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        return raw.decode("utf-16")
    return raw.decode("utf-8", errors="replace")


def check_file(rel, path):
    findings = []
    if rel.startswith(FORBIDDEN_DIRS) or any(f"/{d}" in rel for d in FORBIDDEN_DIRS):
        findings.append(f"{rel}: forbidden directory")
    if rel == SELF or not path.is_file() or path.stat().st_size > 5_000_000:
        return findings
    suffix = path.suffix.lower()
    is_code = suffix in CODE_EXT or path.name in ("tasks.json", "eslint")
    text = read_text(path)
    if is_code or suffix in ("", ".txt", ".md"):
        for rx, what in PATTERNS:
            if rx.search(text):
                findings.append(f"{rel}: {what}")
    if is_code:
        for n, line in enumerate(text.splitlines(), 1):
            if len(line) > MAX_LINE:
                findings.append(f"{rel}:{n}: line of {len(line)} characters (obfuscated code?)")
                break
    if path.name in LOCK_FILES:
        for n, line in enumerate(text.splitlines(), 1):
            s = line.split("#")[0].strip()
            if s and not s.startswith("-") and "==" not in s:
                findings.append(f"{rel}:{n}: unpinned requirement {s!r}")
    return findings


def check(root):
    root = Path(root)
    findings = []
    for rel in tracked_files(root):
        findings += check_file(rel, root / rel)
    return findings


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", default=Path(__file__).resolve().parents[1])
    a = ap.parse_args(argv)
    findings = check(a.root)
    for f in findings:
        print("FAIL", f)
    print("repo check:", "FAIL" if findings else "PASS")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
