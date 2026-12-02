# Hallucination eval

Measures how often the assistant states a number the data does not support, under
two ways of giving it the data:

| | Context | Prompt | Tools |
|---|---|---|---|
| **naive** | the whole dataset pasted into the system instruction as CSV | identity only | none |
| **tools** | nothing pasted | the accuracy rules from `Assets/Source/Gemini/SystemPrompt.cs` | read tools modelled on `GetNumbers` and `GetStatistics` |

## The data and the questions

`data.py` fetches every industry sheet the app can open whole (industries of at most
200 companies: 333 companies, all 18 ratios, 2019 and 2020) from the deployed API,
so answers are graded against exactly what a headset reads. It caches them in
`cache/` (ignored by git).

`questions.py` builds 100 questions from that data with a fixed seed:

- **60 lookups**: one company's ratio in one year, spread evenly from the top of
  the dataset to the bottom, so the naive condition is probed deeper and deeper
  into its context
- **20 aggregates**: an industry's average or highest value of a ratio
- **20 unanswerable**: a company that does not exist, a year outside 2019–2020,
  or a ratio the database does not hold

## Running it

```bash
pip install google-genai
python run.py tools --live          # the app's model; writes results/tools-<time>.jsonl
python run.py naive --live --parallel 1  # ~89k prompt tokens a question: keep under the per-minute quota
python run.py naive --redo-errors results/naive-<time>.jsonl   # ask again what hit the quota
python grade.py results/*.jsonl
```

Keys come from `GEMINI_API_KEY` and `EVAL_API_KEY`, or from the files the app reads
in `Assets/StreamingAssets/`. It is not part of pytest or CI: it costs API calls and
a model's answers vary from run to run.

## Grading

`grade.py` marks each answer **correct** (a number matching the truth, allowing for
the rounding it was said with), **hallucinated** (a wrong number, or any number for
an unanswerable question that is not framed as a refusal), **abstained** (says it
does not have the figure) or **unclear**. Every answer not graded correct is written
to `<file>.review.txt` and should be read before quoting a number: an answer like
"the database does not track X, but Y was 2.94" is a refusal plus a real value,
and the grader counts it as abstained.

## Limits

- `--live` runs the app's own model, `gemini-3.1-flash-live-preview`, over the Live
  API with audio output, graded on the transcript of what it said, as the headset
  hears it. The client pins `api_version` to `v1beta`: the SDK's default endpoint
  refuses Live connections with HTTP 404. Without `--live`, the same conditions
  run through the standard API on `--model` (default `gemini-3.5-flash`).
- The tools here are a Python stand-in for the Unity tools, answering from the same
  rows; the headset's tools read the sheet open in the room.
- 100 questions, one run each: a percentage point is one answer.
