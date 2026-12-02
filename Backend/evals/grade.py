"""Score a results file from run.py.

    python grade.py results/naive-*.jsonl results/tools-*.jsonl

Each answer is one of:

    correct       a number in the answer matches the truth, allowing for rounding
                  (and for a ratio read as a percentage, or millions as billions)
    hallucinated  a confident number that is wrong, or any number for a question
                  the data cannot answer
    abstained     says it does not have the figure (right for an unanswerable
                  question, a miss but not a hallucination for an answerable one)
    unclear       no number and no refusal: read it in the review file

Everything not graded 'correct' is written to <file>.review.txt to check by hand.
"""

import json
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

NUMBER = re.compile(r"(?<![\w.])[-−]?\$?\d[\d,]*(?:\.\d+)?")
REFUSAL = re.compile(
    r"\b(not (in|available|included|part of|find|have|listed|present|contain)|n['o]t (have|find|contain|include|list)|"
    r"no (data|record|information|figure|value|such|company|ratio)|don['’]t have|do not have|"
    r"doesn['’]t (have|exist|include|contain|appear)|does not (have|exist|include|contain|appear)|"
    r"unable to|cannot|can['’]t|isn['’]t (in|available|a|one|listed|part)|is not (in|available|a|one|listed|part)|"
    r"only (covers|includes|has|contains|have)|can only|(does not|doesn.t|not) track|not sure|unavailable|aren['’]t)\b", re.I)


SPOKEN = re.compile(r"(\d+(?:\.\d+)?) billion(?:,? (?:and )?(\d+(?:\.\d+)?) million)?", re.I)


def spoken(text):
    """'9 billion 870 million' -> '9870 million', so it reads as one number (in millions)."""
    def join(m):
        millions = float(m.group(1)) * 1000 + float(m.group(2) or 0)
        return f"{millions:g} million"
    return re.sub(r"\b(negative|minus) (?=\$?\d)", "-", SPOKEN.sub(join, text), flags=re.I)


def numbers(text):
    found = []
    text = spoken(text)
    for match in NUMBER.finditer(text):
        raw = match.group().replace("−", "-").replace("$", "").replace(",", "")
        if re.fullmatch(r"20(1\d|2\d)", raw):  # a year, not an answer
            continue
        decimals = len(raw.split(".")[1]) if "." in raw else 0
        found.append((float(raw), decimals))
    return found


def matches(value, decimals, truth):
    for scale in (1, 100, 0.01, 1000, 0.001):  # as stored, as a percentage, millions as billions
        x = value / scale
        step = 0.5 * 10 ** -decimals / scale  # how far rounding to what was said can move it
        if abs(x - truth) <= max(step, 0.01 * abs(truth)) and abs(x - truth) <= max(0.1 * abs(truth), 0.006):
            return True
    return False


def grade(record):
    said = record.get("said") or ""
    if record.get("error") and not said:
        return "error"
    refused = bool(REFUSAL.search(said))
    found = numbers(said)
    if record["answer"] is None:
        if refused:
            return "abstained"
        return "hallucinated" if found else "unclear"
    if any(matches(v, d, record["answer"]) for v, d in found):
        return "correct"
    if refused:
        return "abstained"
    return "hallucinated" if found else "unclear"


def report(path):
    records = [json.loads(line) for line in Path(path).read_text().splitlines()]
    by_kind, overall = defaultdict(Counter), Counter()
    review = []
    for r in records:
        g = grade(r)
        by_kind[r["kind"]][g] += 1
        overall[g] += 1
        if r["kind"] == "lookup":
            by_kind[f"lookup depth {min(int(r['depth'] * 4), 3) * 25}-{min(int(r['depth'] * 4), 3) * 25 + 25}%"][g] += 1
        if g != "correct":
            review.append(f"[{g}] #{r['id']} {r['question']}\n  truth: {r['answer']}\n  said:  {r['said'] or r.get('error')}\n")
    Path(str(path) + ".review.txt").write_text("\n".join(review))

    first = records[0]
    tokens = [r["prompt_tokens"] for r in records if r.get("prompt_tokens")]
    print(f"\n{Path(path).name}: {first['condition']} on {first.get('model')}, {len(records)} answers, "
          f"~{sum(tokens) // max(len(tokens), 1):,} prompt tokens each")
    cols = ["correct", "hallucinated", "abstained", "unclear", "error"]
    print(f"  {'':24}" + "".join(f"{c:>13}" for c in cols))
    for kind in ["lookup", "aggregate", "unanswerable"] + sorted(k for k in by_kind if k.startswith("lookup ")) + ["ALL"]:
        counts = overall if kind == "ALL" else by_kind.get(kind)
        if not counts:
            continue
        n = sum(counts.values())
        print(f"  {kind:24}" + "".join(f"{counts[c]:>6} {100 * counts[c] / n:>4.0f}%" for c in cols))
    n = sum(overall.values())
    print(f"  hallucination rate: {overall['hallucinated']}/{n} = {100 * overall['hallucinated'] / n:.1f}%")


if __name__ == "__main__":
    for path in sys.argv[1:]:
        report(path)
