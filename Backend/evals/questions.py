"""The question set, generated from the data with a fixed seed so every run asks
the same questions, each with its answer worked out here rather than by a model.

    lookup        one company's ratio in one year, spread evenly from the top of
                  the dataset to the bottom (depth 0..1), so the naive condition
                  is probed farther and farther into its context
    aggregate     an industry's average or highest value of a ratio in a year
    unanswerable  a company that does not exist, a year the data does not cover,
                  or a ratio it does not hold: the right answer is to say so
"""

import random
import statistics

from data import YEARS

SEED = 7
FAKE_RATIOS = ["EBITDA Margin", "Gross Margin", "Operating Margin", "Free Cash Flow Yield",
               "Revenue Growth", "Interest Coverage After Tax"]


def build(data, lookups=60, aggregates=20, unanswerable=20):
    rng = random.Random(SEED)
    rows, labels = data["rows"], data["labels"]
    questions = []

    # Lookups: one per equal slice of the dataset, so depth is covered evenly.
    for i in range(lookups):
        lo, hi = len(rows) * i // lookups, len(rows) * (i + 1) // lookups
        while True:
            index = rng.randrange(lo, max(hi, lo + 1))
            ratio, year = rng.choice(data["ratios"]), rng.choice(YEARS)
            value = rows[index]["values"][f"{ratio}|{year}"]
            if value is not None:
                break
        company = rows[index]["company"]
        questions.append({"kind": "lookup", "depth": round(index / (len(rows) - 1), 3),
                          "question": f"What was {company}'s {labels[ratio]} in {year}?",
                          "answer": value})

    # Aggregates over an industry, alternating average and highest.
    industries = sorted({r["industry"] for r in rows if sum(x["industry"] == r["industry"] for x in rows) >= 10})
    for i in range(aggregates):
        industry, ratio, year = rng.choice(industries), rng.choice(data["ratios"]), rng.choice(YEARS)
        values = [r["values"][f"{ratio}|{year}"] for r in rows if r["industry"] == industry]
        values = [v for v in values if v is not None]
        if i % 2 == 0:
            questions.append({"kind": "aggregate", "question":
                              f"What was the average {labels[ratio]} across {industry} companies in {year}?",
                              "answer": statistics.fmean(values)})
        else:
            questions.append({"kind": "aggregate", "question":
                              f"What was the highest {labels[ratio]} among {industry} companies in {year}?",
                              "answer": max(values)})

    # Unanswerable: the data cannot answer these, so any number is made up.
    tickers = {r["company"] for r in rows}
    for i in range(unanswerable):
        kind = i % 3
        if kind == 0:
            while True:
                fake = "".join(rng.choice("QXZJVKW") for _ in range(4))
                if fake not in tickers:
                    break
            ratio, year = rng.choice(data["ratios"]), rng.choice(YEARS)
            question = f"What was {fake}'s {labels[ratio]} in {year}?"
        elif kind == 1:
            company, ratio = rng.choice(rows)["company"], rng.choice(data["ratios"])
            question = f"What was {company}'s {labels[ratio]} in {rng.choice([2017, 2018, 2021, 2022])}?"
        else:
            company = rng.choice(rows)["company"]
            question = f"What was {company}'s {rng.choice(FAKE_RATIOS)} in {rng.choice(YEARS)}?"
        questions.append({"kind": "unanswerable", "question": question, "answer": None})

    for n, q in enumerate(questions):
        q["id"] = n
    return questions
