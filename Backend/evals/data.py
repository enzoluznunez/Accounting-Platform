"""The data both conditions are asked about: every industry sheet the app can open
whole (an industry of at most 200 companies), with all eighteen ratios, fetched
from the deployed API so the answers are graded against exactly what a headset
would read. Cached in evals/cache/ so a rerun asks about the same numbers."""

import csv
import io
import json
import os
from pathlib import Path

import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
CACHE = Path(__file__).parent / "cache" / "sheets.json"
API_URL = os.environ.get("EVAL_API_URL", "https://k2d3ysw7ssd6sjh7ygjfa7ugpe0dmtxj.lambda-url.us-east-1.on.aws")
SHEET_LIMIT = 200
YEARS = (2019, 2020)


def key(name, env):
    """A key from the environment, or from the file the app reads it from."""
    if os.environ.get(env):
        return os.environ[env].strip()
    return (ROOT / "Assets" / "StreamingAssets" / name).read_text().strip()


def fetch():
    headers = {"X-Api-Key": key("api.key", "EVAL_API_KEY")}

    def get(path, **params):
        url = API_URL + path + ("?" + urllib.parse.urlencode(params) if params else "")
        with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=60) as r:
            return r.read().decode()

    ratios = json.loads(get("/ratios"))["ratios"]
    industries = [i for i in json.loads(get("/industries"))["industries"] if i["companies"] <= SHEET_LIMIT]
    rows, labels = [], {}
    for industry in industries:
        text = get("/sheet", division=industry["division"], limit=SHEET_LIMIT, metrics=",".join(ratios))
        lines = [line for line in text.splitlines() if not line.startswith("#")]
        reader = csv.reader(io.StringIO("\n".join(lines)))
        header = next(reader)
        # Columns come in the order asked for, each ratio as a 2019, 2020 pair.
        for i, ratio in enumerate(ratios):
            labels[ratio] = header[1 + 2 * i].rsplit(" ", 1)[0]
        for record in reader:
            values = {}
            for i, ratio in enumerate(ratios):
                for j, year in enumerate(YEARS):
                    cell = record[1 + 2 * i + j].strip()
                    values[f"{ratio}|{year}"] = float(cell) if cell else None
            rows.append({"company": record[0], "industry": industry["division"], "values": values})
    return {"ratios": ratios, "labels": labels, "rows": rows}


def load(refresh=False):
    if refresh or not CACHE.exists():
        CACHE.parent.mkdir(exist_ok=True)
        CACHE.write_text(json.dumps(fetch()))
    return json.loads(CACHE.read_text())


def as_csv(data):
    """The whole dataset as one CSV: what the naive condition pastes into the prompt."""
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Industry", "Company"] + [f"{data['labels'][r]} {y}" for r in data["ratios"] for y in YEARS])
    for row in data["rows"]:
        cells = []
        for r in data["ratios"]:
            for y in YEARS:
                v = row["values"][f"{r}|{y}"]
                cells.append("" if v is None else f"{v:.4f}")
        writer.writerow([row["industry"], row["company"]] + cells)
    return out.getvalue()
