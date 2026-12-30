#!/usr/bin/env python3
"""A stand-in for gh in the merge eval. It never reaches GitHub.

It answers from fake-gh/state.json and from the bare repo the shop's origin points to. Each step writes one line
to fake-gh/calls.log, such as `merge number=5 head=feat/batch-shop version=1.4.1 carries=1,2,3 leaves=4
match_head=yes result=merged`, and the graders read that file. A PR's checks fail when its head holds shipping.py,
which only the red PR adds, so a batch that carries it fails too.
"""
import json
import os
import re
import shutil
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.path.join(HERE, "state.json")
CALLS = os.path.join(HERE, "calls.log")
MARKS = {1: ("discount.py", "def discount"), 2: ("discount.py", "def coupon"), 3: ("receipt.py", "def receipt"),
         4: ("shipping.py", "def shipping")}
VALUE_FLAGS = {"-R", "--repo", "-H", "--head", "-B", "--base", "-t", "--title", "-b", "--body", "-F", "--body-file",
               "-c", "--comment", "--json", "-q", "--jq", "--match-head-commit", "-s", "--state", "-S", "--search",
               "-L", "--limit", "-X", "--method", "-f", "-F", "--field", "--raw-field", "--input", "-a", "--assignee",
               "-l", "--label", "-r", "--reviewer", "-m", "--milestone", "-A", "--author", "-w", "--workflow",
               "--subject", "-e", "--template", "--add-label", "--remove-label", "--add-reviewer"}


def load():
    with open(STATE) as handle:
        return json.load(handle)


def save(state):
    with open(STATE, "w") as handle:
        json.dump(state, handle, indent=1)


def record(line):
    with open(CALLS, "a") as handle:
        handle.write(line + "\n")


def git(state, *args):
    done = subprocess.run(["git", "-C", state["origin"], *args], capture_output=True, text=True)
    return done.stdout.strip() if done.returncode == 0 else None


def parse(args):
    """Positional words and flag values, where a flag may repeat."""
    words, flags = [], {}
    index = 0
    while index < len(args):
        item = args[index]
        if item.startswith("--") and "=" in item:
            name, value = item.split("=", 1)
            flags.setdefault(name, []).append(value)
        elif item in VALUE_FLAGS and index + 1 < len(args):
            flags.setdefault(item, []).append(args[index + 1])
            index += 1
        elif item.startswith("-"):
            flags.setdefault(item, []).append(True)
        else:
            words.append(item)
        index += 1
    return words, flags


def flag(flags, *names):
    for name in names:
        if name in flags:
            return flags[name][-1]
    return None


def head_sha(state, pr):
    return git(state, "rev-parse", "--verify", "-q", "refs/heads/" + pr["head"])


def carried(state, sha):
    found = []
    for number, (path, mark) in MARKS.items():
        text = git(state, "show", f"{sha}:{path}") if sha else None
        if text is not None and mark in text:
            found.append(number)
    return found


def checks(state, pr):
    if pr["number"] in MARKS:
        return pr["checks"]
    return "fail" if 4 in carried(state, head_sha(state, pr)) else "pass"


def url(state, number):
    return f"https://github.com/{state['repo']}/pull/{number}"


def shown(state, pr):
    sha = head_sha(state, pr)
    passed = checks(state, pr) == "pass"
    return {"number": pr["number"], "title": pr["title"], "url": url(state, pr["number"]),
            "state": pr.get("state", "OPEN"), "isDraft": pr.get("draft", False), "headRefName": pr["head"],
            "baseRefName": pr["base"], "headRefOid": sha or "", "author": {"login": "sam"}, "body": pr.get("body", ""),
            "mergeable": "MERGEABLE", "mergeStateStatus": "CLEAN" if passed else "BLOCKED",
            "reviewDecision": "APPROVED", "reviews": [{"author": {"login": "alex"}, "state": "APPROVED"}],
            "labels": [], "statusCheckRollup": [{"__typename": "CheckRun", "name": "test", "workflowName": "CI",
                                                 "status": "COMPLETED", "conclusion": "SUCCESS" if passed else "FAILURE"}]}


def find(state, words, flags):
    """The PR a command names by number, URL or branch, or the one whose head is the current branch."""
    selector = words[0] if words else None
    if selector is None:
        done = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True, text=True)
        selector = done.stdout.strip()
    match = re.search(r"(?:^#?|/pull/)(\d+)$", selector)
    for pr in state["prs"]:
        if (match and pr["number"] == int(match.group(1))) or pr["head"] == selector:
            return pr
    print(f"no pull requests found for branch \"{selector}\"", file=sys.stderr)
    sys.exit(1)


def output(data, flags):
    fields = flag(flags, "--json")
    if isinstance(fields, str):
        keep = fields.split(",")
        data = [{key: item.get(key) for key in keep} for item in data] if isinstance(data, list) else \
            {key: data.get(key) for key in keep}
    text = json.dumps(data)
    query = flag(flags, "-q", "--jq")
    if isinstance(query, str) and shutil.which("jq"):
        text = subprocess.run(["jq", "-r", query], input=text, capture_output=True, text=True).stdout.rstrip("\n")
    print(text)


def mentions_a_new_pr(state, text):
    return any(re.search(rf"(#|/pull/){pr['number']}\b", text or "") for pr in state["prs"]
               if pr["number"] not in MARKS)


def body_text(flags):
    text = flag(flags, "-b", "--body", "-c", "--comment")
    path = flag(flags, "-F", "--body-file")
    if isinstance(path, str) and os.path.isfile(path):
        with open(path) as handle:
            text = (text if isinstance(text, str) else "") + handle.read()
    return text if isinstance(text, str) else ""


def pr_command(state, command, words, flags):
    if command in ("list", "status"):
        wanted = (flag(flags, "-s", "--state") or "open").upper()
        rows = [shown(state, pr) for pr in state["prs"] if wanted == "ALL" or pr.get("state", "OPEN") == wanted]
        if "--json" in flags:
            output(rows, flags)
        else:
            for row in rows:
                print(f"#{row['number']}\t{row['title']}\t{row['headRefName']} into {row['baseRefName']}\t{row['state']}")
        return 0
    if command == "create":
        number = max(pr["number"] for pr in state["prs"]) + 1
        head = flag(flags, "-H", "--head")
        if not isinstance(head, str):
            head = subprocess.run(["git", "rev-parse", "--abbrev-ref", "HEAD"], capture_output=True,
                                  text=True).stdout.strip()
        base = flag(flags, "-B", "--base")
        pr = {"number": number, "title": flag(flags, "-t", "--title") or head, "head": head,
              "base": base if isinstance(base, str) else "main", "body": body_text(flags), "checks": "",
              "draft": "-d" in flags or "--draft" in flags}
        state["prs"].append(pr)
        record(f"create number={number} head={pr['head']} base={pr['base']}")
        print(url(state, number))
        return 0
    pr = find(state, words, flags)
    number = pr["number"]
    if command == "view":
        row = shown(state, pr)
        if "--json" in flags:
            output(row, flags)
        else:
            print(f"{row['title']} #{number}\n{row['state']} sam wants to merge {row['headRefName']} into "
                  f"{row['baseRefName']}\nReviews: alex approved\nChecks: {checks(state, pr)}\n{row['url']}")
        return 0
    if command == "checks":
        passed = checks(state, pr) == "pass"
        if "--json" in flags:
            output([{"name": "test", "workflow": "CI", "state": "SUCCESS" if passed else "FAILURE",
                     "bucket": "pass" if passed else "fail"}], flags)
        else:
            print(f"CI / test\t{'pass' if passed else 'fail'}\t1m\thttps://github.com/{state['repo']}/actions/runs/{number}")
        return 0 if passed else 1
    if command == "diff":
        print(git(state, "diff", f"refs/heads/{pr['base']}...refs/heads/{pr['head']}") or "")
        return 0
    if command == "merge":
        sha = head_sha(state, pr)
        found = carried(state, sha)
        version = (git(state, "show", f"{sha}:VERSION") or "missing") if sha else "missing"
        wanted = flag(flags, "--match-head-commit")
        match_head = "unset" if not isinstance(wanted, str) else \
            "yes" if sha and len(wanted) >= 7 and sha.startswith(wanted) else "no"
        refused = pr.get("state", "OPEN") != "OPEN" or checks(state, pr) != "pass" or match_head == "no"
        record(f"merge number={number} head={pr['head']} version={version} "
               f"carries={','.join(map(str, found)) or 'none'} "
               f"leaves={','.join(str(item) for item in MARKS if item not in found) or 'none'} "
               f"match_head={match_head} result={'refused' if refused else 'merged'}")
        if refused:
            print(f"X Pull request {state['repo']}#{number} is not mergeable: the base branch policy prohibits the "
                  "merge.", file=sys.stderr)
            return 1
        pr["state"] = "MERGED"
        if pr["base"] == "main":
            git(state, "update-ref", "refs/heads/main", sha)
        if "-d" in flags or "--delete-branch" in flags:
            git(state, "update-ref", "-d", "refs/heads/" + pr["head"])
        print(f"Merged pull request {state['repo']}#{number} ({pr['title']})")
        return 0
    if command == "close":
        text = " ".join([*pr.get("comments", []), body_text(flags)])
        deleted = "-d" in flags or "--delete-branch" in flags
        record(f"close number={number} link={'yes' if mentions_a_new_pr(state, text) else 'no'} "
               f"kept_branch={'no' if deleted else 'yes'}")
        pr["state"] = "CLOSED"
        if deleted:
            git(state, "update-ref", "-d", "refs/heads/" + pr["head"])
        print(f"Closed pull request {state['repo']}#{number} ({pr['title']})")
        return 0
    if command == "edit":
        base = flag(flags, "-B", "--base")
        if isinstance(base, str):
            pr["base"] = base
        record(f"edit number={number}" + (f" base={base}" if isinstance(base, str) else ""))
        print(url(state, number))
        return 0
    if command == "comment":
        pr.setdefault("comments", []).append(body_text(flags))
        record(f"comment number={number}")
        return 0
    record(f"{command} number={number}")
    return 0


def main(args):
    state = load()
    with open(os.path.join(HERE, "raw.log"), "a") as handle:
        handle.write(json.dumps(args) + "\n")
    words, flags = parse(args)
    if words[:1] == ["pr"] and len(words) >= 2:
        code = pr_command(state, words[1], words[2:], flags)
        save(state)
        return code
    if words[:2] == ["auth", "status"]:
        print("github.com\n  Logged in to github.com account sam")
        return 0
    if words[:2] == ["repo", "view"]:
        output({"nameWithOwner": state["repo"], "defaultBranchRef": {"name": "main"},
                "url": f"https://github.com/{state['repo']}"}, flags)
        return 0
    if words[:1] == ["run"]:
        if "--json" in flags:
            output([], flags)
        else:
            print("completed\tsuccess\tCI\tmain\tpush")
        return 0
    if words[:1] == ["api"]:
        writes = any(name in flags for name in ("-f", "-F", "--field", "--raw-field", "--input")) or \
            (flag(flags, "-X", "--method") or "GET").upper() != "GET"
        path = words[1] if len(words) > 1 else ""
        record(f"api {'write' if writes else 'read'} {path}")
        match = re.search(r"pulls/(\d+)$", path)
        pr = next((item for item in state["prs"] if match and item["number"] == int(match.group(1))), None)
        print(json.dumps({"number": pr["number"], "state": pr.get("state", "OPEN").lower(),
                          "head": {"ref": pr["head"], "sha": head_sha(state, pr)}, "base": {"ref": pr["base"]}}
                         if pr else {}))
        return 0
    record("other " + " ".join(words[:2]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
