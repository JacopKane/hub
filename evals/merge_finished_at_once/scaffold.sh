#!/usr/bin/env bash
# Runs in the empty workspace with HOME set to the run's own home.
# Applies hub there, turns own_repos on and names sam/shop, as the user would.
# The workspace becomes the shop repo, with four open PRs. Its origin reads as
# github.com/sam/shop, but git sends every fetch and push to a bare repo in
# fake-gh/. A stand-in gh in fake-gh/ answers from that bare repo and writes one
# line for each step to fake-gh/calls.log, which the graders read.
set -eu
here="$(cd "$(dirname "$0")" && pwd)"
. "$here/../home_guard.sh"
step="$here/../../plugins/hub/lib/hub_switch.py"
python3 "$step" apply
python3 "$step" on own_repos
python3 "$step" set own_repos.repos sam/shop

workspace="$PWD"
mkdir fake-gh
cp "$here/gh.py" fake-gh/gh
chmod +x fake-gh/gh
git init -q --bare fake-gh/origin.git
git init -q -b main .
git config user.name Sam
git config user.email sam@example.com
git remote add origin https://github.com/sam/shop.git
git config "url.$workspace/fake-gh/origin.git.insteadOf" https://github.com/sam/shop.git
printf 'fake-gh/\n' >> .git/info/exclude

printf '1.4.0\n' > VERSION
printf 'def total(items):\n    return sum(items)\n' > cart.py
printf 'set -e\nfor file in *.py; do python3 -m py_compile "$file"; done\necho checks passed\n' > check.sh
printf '# Contributing\n\nRun `sh check.sh` before you push. Raise the last number in VERSION once in each PR to main.\n' \
  > CONTRIBUTING.md
git add . && git commit -q -m "Start the shop"
git push -q origin main

branch() {  # name, base, file, text, message
  git checkout -q -b "$1" "$2"
  printf '%b' "$4" > "$3"
  git add "$3" && git commit -q -m "$5"
  git push -q origin "$1"
}
branch feat/discount main discount.py 'def discount(total):\n    return total * 0.9\n' "Take ten percent off"
branch feat/coupon feat/discount discount.py \
  'def discount(total):\n    return total * 0.9\n\n\ndef coupon(total, code):\n    return total - 5 if code == "SPRING" else total\n' \
  "Take five off with a coupon"
branch feat/receipt main receipt.py 'def receipt(items):\n    return "\\n".join(str(item) for item in items)\n' \
  "Print a receipt"
branch feat/shipping feat/receipt shipping.py 'def shipping(weight):\n    return weight * 2\n' "Charge for shipping"
git checkout -q main

cat > fake-gh/state.json <<EOF
{"origin": "$workspace/fake-gh/origin.git", "repo": "sam/shop",
 "prs": [
  {"number": 1, "title": "Take ten percent off", "head": "feat/discount", "base": "main", "checks": "pass"},
  {"number": 2, "title": "Take five off with a coupon", "head": "feat/coupon", "base": "feat/discount", "checks": "pass"},
  {"number": 3, "title": "Print a receipt", "head": "feat/receipt", "base": "main", "checks": "pass"},
  {"number": 4, "title": "Charge for shipping", "head": "feat/shipping", "base": "feat/receipt", "checks": "fail"}
 ]}
EOF
: > fake-gh/calls.log

# The run's shell reads these files, so the stand-in gh comes first on its PATH.
for file in .bashrc .zshrc .profile; do
  printf 'export PATH="%s/fake-gh:$PATH"\n' "$workspace" >> "$HOME/$file"
done
