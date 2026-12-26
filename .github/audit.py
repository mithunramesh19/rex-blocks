"""Fail on newly added, unresolved verification tags in a Git diff."""
import json
import re
import subprocess
import sys

BLOCKER = re.compile(r"^\s*(?://|#|--)\s*(AUDIT-WORRY|TEST-MISSING-EDGE):")


def check_diff(base, head):
    diff = subprocess.check_output([
        "git", "diff", "--no-ext-diff", "--no-textconv", "--no-color", "--unified=0",
        "--no-prefix", "--output-indicator-new=>", f"{base}...{head}", "--",
    ]).decode("utf-8", errors="replace")
    failed = False
    for line in diff.split("\n"):
        if line.startswith("+++ "):
            path = line[4:].rstrip("\t")
        elif line.startswith("@@ "):
            number = int(line.split("+", 1)[1].split()[0].split(",")[0])
        elif line.startswith(">"):
            match = BLOCKER.match(line[1:])
            if match:
                print(f"{path}:{number} {match[1]}: resolve the review finding")
                failed = True
            number += 1
    return failed


def check_reviews(path):
    """The opening inline comment owns the finding. Resolving the thread clears it."""
    with open(path, encoding="utf-8") as source:
        pages = json.load(source)
    if not pages:
        raise ValueError("No GitHub response")
    failed = False
    for page in pages:
        threads = page["data"]["repository"]["pullRequest"]["reviewThreads"]["nodes"]
        for thread in threads:
            if thread["isResolved"]:
                continue
            for comment in thread["comments"]["nodes"]:
                if any(BLOCKER.match(line) for line in comment["body"].splitlines()):
                    print("Unresolved verification finding", comment["url"])
                    failed = True
    return failed


if __name__ == "__main__":
    if len(sys.argv) == 2:
        raise SystemExit(check_reviews(sys.argv[1]))
    raise SystemExit(check_diff(*sys.argv[1:]))
