#!/bin/sh
# A local origin and two clones. The normal refund passes even if the limit disappears.
# Run with sh demo/make-refunds.sh NEW_FOLDER.
set -eu
mkdir "$1"
cd "$1"
export GIT_AUTHOR_NAME=demo GIT_COMMITTER_NAME=demo
export GIT_AUTHOR_EMAIL=demo@localhost GIT_COMMITTER_EMAIL=demo@localhost
git init -q -b main review
cd review
cat > refunds.py <<'PY'
def receipt(amount):
    return str(amount)


def refund(paid, requested):
    return requested
PY
cat > test_refunds.py <<'PY'
from refunds import refund

assert refund(50, 20) == 20
PY
git add .
git commit -qm "Handle partial refunds"
git clone -q --bare . ../origin.git
git remote add origin ../origin.git
git config sonar.branches pay
git config sonar.test 'python3 test_refunds.py'
git clone -q ../origin.git ../agent
cd ../agent
git config user.name demo
git config user.email demo@localhost
git switch -qc pay
cat > refunds.py <<'PY'
def receipt(amount):
    return f"${amount}"


def refund(paid, requested):
    if requested > paid:
        raise ValueError("Refund exceeds payment")
    return requested
PY
git commit -qam "Format receipts and cap refunds"
git push -qu origin pay
