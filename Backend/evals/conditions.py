"""The two ways of giving Gemini the data.

A  naive   the whole dataset pasted into the system instruction, no rules about
           accuracy, no tools: the model answers from its context.
C  tools   nothing pasted; the accuracy rules from Assets/Source/Gemini/SystemPrompt.cs
           (quoted, with the tool names changed) and read tools that answer from the
           same data, modelled on GetNumbers and GetStatistics.

The headset's tools read the sheet open in the room; these read the same rows
from the API. The approach is the same, the code is a Python stand-in.
"""

import statistics

from google.genai import types

from data import YEARS, as_csv

IDENTITY = ("You are Ada, a hands-free voice assistant in a data app that holds the financial ratios of "
            "public companies. You speak in a calm, clear, concise manner, and you always respond in English.\n\n")


def naive_instruction(data):
    return IDENTITY + "Here is the data:\n\n" + as_csv(data)


# Quoted from SystemPrompt.cs (Loop, and the paragraph on numbers), with
# GetNumbers/GetStatistics renamed to the tools below.
RULES = (
    "# Every request\n"
    "Every request runs the same loop: work out what the user wants, read whatever you need to be sure, "
    "act in as few calls as you can, check what came back, and only then speak. "
    "Never skip the check. What you say must come from a result you have just read, not from what you "
    "expected the call to do.\n\n"
    "# Numbers\n"
    "get_numbers reads a company's figures. get_statistics reads an industry's count, minimum, maximum, "
    "average and sum. These are your only source of numbers. Reach for get_statistics for totals, averages "
    "and extremes, get_numbers for individual figures, and work anything further out yourself. "
    "Never state a value you have not read, and never reuse a number from an earlier request; the sheet "
    "changes, so fetch it again.\n\n"
)


def tools_instruction(data):
    return IDENTITY + RULES


def _string(description):
    return types.Schema(type="STRING", description=description)


DECLARATIONS = [
    types.FunctionDeclaration(
        name="list_industries", description="List the industries the database holds and how many companies each has.",
        parameters=types.Schema(type="OBJECT", properties={})),
    types.FunctionDeclaration(
        name="list_ratios", description="List the financial ratios the database holds, by name.",
        parameters=types.Schema(type="OBJECT", properties={})),
    types.FunctionDeclaration(
        name="get_numbers",
        description="Read one company's value of a ratio: both years, or one year if 'year' is given. "
                    "A figure with no value reads as null, never as zero. This is the source for anything "
                    "numeric. Values are exact; round when you read one aloud.",
        parameters=types.Schema(type="OBJECT", required=["company", "ratio"], properties={
            "company": _string("The company's ticker, such as BKR."),
            "ratio": _string("The ratio's name, as list_ratios gives it."),
            "year": _string("'2019' or '2020'. Leave it out for both."),
        })),
    types.FunctionDeclaration(
        name="get_statistics",
        description="Read a ratio's count, minimum, maximum, average and sum across an industry (or every "
                    "company if 'industry' is left out) in one year, with 'minAt' and 'maxAt' naming the "
                    "companies at each extreme. Use this for totals, averages and highest/lowest questions "
                    "instead of reading figures one by one.",
        parameters=types.Schema(type="OBJECT", required=["ratio", "year"], properties={
            "ratio": _string("The ratio's name, as list_ratios gives it."),
            "year": _string("'2019' or '2020'."),
            "industry": _string("An industry as list_industries gives it. Leave it out for every company."),
        })),
]


class Tools:
    def __init__(self, data):
        self.data = data
        self.by_label = {data["labels"][r].lower(): r for r in data["ratios"]}
        self.by_label.update({r.lower(): r for r in data["ratios"]})

    def _ratio(self, name):
        ratio = self.by_label.get((name or "").strip().lower().replace("_", " ")) or \
            self.by_label.get((name or "").strip().lower())
        if ratio is None:
            raise LookupError(f"'{name}' is not a ratio this database holds; list_ratios has the names.")
        return ratio

    def _year(self, year):
        try:
            y = int(str(year).strip())
        except ValueError:
            y = None
        if y not in YEARS:
            raise LookupError(f"There is no {year} in the data; it covers {YEARS[0]} and {YEARS[1]} only.")
        return y

    def call(self, name, args):
        try:
            return getattr(self, name)(**(args or {}))
        except (LookupError, TypeError) as e:
            return {"error": str(e)}

    def list_industries(self):
        counts = {}
        for row in self.data["rows"]:
            counts[row["industry"]] = counts.get(row["industry"], 0) + 1
        return {"industries": [{"industry": k, "companies": v} for k, v in counts.items()]}

    def list_ratios(self):
        return {"ratios": [self.data["labels"][r] for r in self.data["ratios"]]}

    def get_numbers(self, company, ratio, year=None):
        ratio = self._ratio(ratio)
        matches = [r for r in self.data["rows"] if r["company"].lower() == company.strip().lower()]
        if not matches:
            raise LookupError(f"'{company}' is not a company in the database.")
        row = matches[0]
        years = [self._year(year)] if year else list(YEARS)
        return {"company": row["company"], "industry": row["industry"], "ratio": self.data["labels"][ratio],
                "values": {str(y): row["values"][f"{ratio}|{y}"] for y in years}}

    def get_statistics(self, ratio, year, industry=None):
        ratio, year = self._ratio(ratio), self._year(year)
        rows = self.data["rows"]
        if industry:
            rows = [r for r in rows if r["industry"].lower() == industry.strip().lower()]
            if not rows:
                raise LookupError(f"'{industry}' is not an industry; list_industries has the names.")
        pairs = [(r["company"], r["values"][f"{ratio}|{year}"]) for r in rows]
        pairs = [(c, v) for c, v in pairs if v is not None]
        values = [v for _, v in pairs]
        return {"ratio": self.data["labels"][ratio], "year": year, "count": len(values),
                "minimum": min(values), "maximum": max(values), "average": statistics.fmean(values),
                "sum": sum(values), "minAt": min(pairs, key=lambda p: p[1])[0],
                "maxAt": max(pairs, key=lambda p: p[1])[0]}
