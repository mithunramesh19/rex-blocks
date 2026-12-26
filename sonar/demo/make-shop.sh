#!/bin/sh
# Makes a small shop with three agents' unfinished work in it, for trying Sonar.
# Each agent's tests pass. pricing and checkout break when combined, and Git sees no conflict.
#   sh demo/make-shop.sh FOLDER    (FOLDER must not exist yet)
set -eu
here=$1
mkdir "$here"
mkdir "$here/main"
cd "$here/main"
git init -q -b main
git config user.name demo
git config user.email demo@localhost
# The pause stands in for a bigger project, so you can see the tests running.
git config sonar.test "sleep 0.5 && python3 -m unittest"

cat > prices.py <<'PY'
PRICES = {"tea": 4, "mug": 9}


def total(items):
    return sum(PRICES[i] for i in items)
PY
cat > search.py <<'PY'
from prices import PRICES


def search(word):
    return [name for name in PRICES if word in name]
PY
cat > test_shop.py <<'PY'
import unittest

from prices import total
from search import search


class Shop(unittest.TestCase):
    def test_total(self):
        self.assertEqual(total(["tea", "mug"]), 13)

    def test_search(self):
        self.assertEqual(search("mu"), ["mug"])
PY
echo __pycache__ > .gitignore
git add .
git commit -qm "A small shop"
for agent in pricing checkout search; do git worktree add -q -b $agent ../$agent; done

# pricing renames total() and updates every use it can see.
cd ../pricing
sed -i.old 's/def total(/def total_cents(/; s/sum(PRICES\[i\] for/sum(PRICES[i] * 100 for/' prices.py
sed -i.old 's/total(\["tea", "mug"\]), 13/total_cents(["tea", "mug"]), 1300/; s/import total/import total_cents/' test_shop.py

# checkout writes a new file that calls the old name.
cd ../checkout
cat > checkout.py <<'PY'
def receipt(items):
    from prices import total
    return f"You owe ${total(items)}"
PY
cat > test_checkout.py <<'PY'
import unittest

from checkout import receipt


class Checkout(unittest.TestCase):
    def test_receipt(self):
        self.assertEqual(receipt(["tea"]), "You owe $4")
PY

# search ignores capital letters, which gets in nobody's way.
cd ../search
sed -i.old 's/if word in name/if word.lower() in name/' search.py
echo '        self.assertEqual(search("MU"), ["mug"])' >> test_shop.py
rm -f ../*/*.old
