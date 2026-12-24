"""Block private trading data from reaching git.

  --staged   everything about to be committed (pre-commit hook)
  --history  every version of every file in every commit, plus commit emails (pre-push hook)

Fails closed: if the private folder can't be read, nothing gets through.
Findings are printed without the matched value.
"""
import csv
import json
import re
import subprocess
import sys
from pathlib import Path

PRIVATE = Path(__file__).resolve().parents[2] / "portfolio-tracker-private"
BAD_NAME = re.compile(
    r"(\.(csv|tsv|xlsx?|xlsm|ods|numbers|db|sqlite)$)|activities.*export|(^|/)(private|raw|portfolio-tracker-private)/"
    r"|(^|/)(settings\.yaml|journal[^/]*\.ya?ml|\.env[^/]*)$", re.I)
BAD_KEYS = re.compile(r"quantity|shares|cash|deposit|amount|cost_basis|market_value|dollar|account", re.I)
EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+")
DOLLARS = re.compile(r"\$\s?\d")
# Company-scale figures ("$230-255M revenue") can't be personal amounts.
COMPANY = re.compile(r"\$\s?[\d.,]+(\s?[-–]\s?\$?[\d.,]+)?\s?(M|B|T|million|billion|trillion)\b")
CSV_HEADER = "commission,net_cash" + "_amount"  # split so this file does not match itself


def git(*args, binary=False):
    out = subprocess.run(["git", *args], capture_output=True, check=True).stdout
    return out if binary else out.decode("utf-8", "replace")


def private_numbers():
    """Distinctive share counts, cash amounts and deposit figures, read from the private folder."""
    files = sorted(PRIVATE.glob("*.csv"))
    settings = PRIVATE / "settings.yaml"
    if not files or not settings.exists():
        sys.exit(f"LEAK CHECK BLOCKED: no export or settings in {PRIVATE}, so nothing can be verified.")
    nums = set()
    for f in files:
        with open(f, encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                q = (row["quantity"] or "").lstrip("-")
                if len(q.partition(".")[2]) >= 3:
                    nums.add(q)
                c = (row["net_cash_amount"] or "").lstrip("-")
                if "." in c and float(c) >= 100:
                    nums.add(c)
    text = re.sub(r"\d{4}-\d\d-\d\d|#.*", "", settings.read_text(encoding="utf-8"))
    amounts = [int(n) for n in re.findall(r"amount:\s*(-?\d+)", text)]  # starting deposit, then each later one
    totals = {sum(amounts[:i]) for i in range(1, len(amounts) + 1)}
    for n in {int(n) for n in re.findall(r"\d+", text) if int(n) >= 1000} | totals:
        nums |= {str(n), f"{n:,}"}
    return re.compile(r"(?<![\d.])(" + "|".join(map(re.escape, sorted(nums))) + r")(?![\d]|\.\d)")


def json_keys(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield k
            yield from json_keys(v)
    elif isinstance(node, list):
        for v in node:
            yield from json_keys(v)


def check(name, data, numbers, allow):
    if BAD_NAME.search(name):
        return ["spreadsheet or private file"]
    if b"\0" in data:
        return [] if re.search(r"\.(png|ico|woff2?)$", name) else ["unknown binary file"]
    text, found = data.decode("utf-8", "replace"), []
    if CSV_HEADER in text:
        found.append("contents of the Wealthsimple export")
    for i, line in enumerate(text.splitlines(), 1):
        if line.strip() in allow:
            continue
        if numbers.search(line):
            found.append(f"line {i}: share count, cash amount or deposit figure")
        if any("noreply" not in m for m in EMAIL.findall(line)):
            found.append(f"line {i}: email address")
        if name.endswith((".yaml", ".yml", ".json", ".md", ".html")) and DOLLARS.search(COMPANY.sub("", line)):
            found.append(f"line {i}: dollar figure")
    if name.endswith(".json"):
        try:
            bad = {k for k in json_keys(json.loads(text)) if BAD_KEYS.search(k)}
            found += [f"private field name '{k}'" for k in sorted(bad)]
        except ValueError:
            found.append("unreadable JSON")
    return found


def main():
    numbers, problems = private_numbers(), []
    # Lines Tarun has personally approved, e.g. an option strike price. Kept outside the repo.
    allow_file = PRIVATE / "leak_allow.txt"
    allow = set(allow_file.read_text(encoding="utf-8").splitlines()) - {""} if allow_file.exists() else set()
    if "--staged" in sys.argv:
        names = git("diff", "--cached", "--name-only", "-z", "--diff-filter=ACMRT").split("\0")
        items = [(n, git("show", f":{n}", binary=True)) for n in names if n]
        email = git("var", "GIT_AUTHOR_IDENT")
        if "noreply.github.com" not in email:
            problems.append("commit author: real email instead of the GitHub no-reply address")
    elif "--history" in sys.argv:
        items = []
        for line in git("rev-list", "--objects", "--all").splitlines():
            sha, _, name = line.partition(" ")
            if name and git("cat-file", "-t", sha).strip() == "blob":
                items.append((name, git("cat-file", "blob", sha, binary=True)))
        emails = set(git("log", "--all", "--format=%ae%n%ce").split())
        if any(not e.endswith("noreply.github.com") for e in emails):
            problems.append("commit history: a real email address")
        msgs = git("log", "--all", "--format=%B")
        if numbers.search(msgs) or DOLLARS.search(msgs):
            problems.append("commit messages: a private figure")
    else:
        sys.exit("usage: leak_check.py --staged | --history")
    for name, data in items:
        problems += [f"{name}: {p}" for p in check(name, data, numbers, allow)]
    if problems:
        print("LEAK CHECK BLOCKED THIS:\n  " + "\n  ".join(problems))
        print("Stop and ask Tarun. Do not bypass with --no-verify.")
        sys.exit(1)
    print(f"Leak check passed: {len(items)} file versions checked.")


if __name__ == "__main__":
    main()
