"""Ask Gemini Live every question under one condition and save what it said.

    python run.py naive                 all questions, naive condition
    python run.py tools --limit 5       the first five, to try it out
    python run.py tools --repeats 3     each question three times

Each question gets a fresh session, so nothing carries over from one to the
next. Answers go to evals/results/<condition>-<time>.jsonl; grade.py scores them.
With --live the app's own model answers over the Live API, in audio, and is
graded on the transcript of what it said. Without it, the same conditions run
through the standard API on --model (default gemini-3.5-flash).
"""

import argparse
import asyncio
import json
import time
from pathlib import Path

from google import genai
from google.genai import types

import conditions
import data as dataset
import questions as question_set

LIVE_MODEL = "gemini-3.1-flash-live-preview"  # the model the app uses (Gemini.cs)
MODEL = "gemini-3.5-flash"
MAX_TOOL_ROUNDS = 8
TIMEOUT = 120
RESULTS = Path(__file__).parent / "results"


def config(condition, data, text):
    if condition == "naive":
        instruction, tools = conditions.naive_instruction(data), None
    else:
        instruction, tools = conditions.tools_instruction(data), [types.Tool(function_declarations=conditions.DECLARATIONS)]
    extra = {} if text else {"output_audio_transcription": types.AudioTranscriptionConfig()}
    return types.LiveConnectConfig(
        response_modalities=["TEXT" if text else "AUDIO"],
        system_instruction=types.Content(parts=[types.Part(text=instruction)]),
        tools=tools, **extra)


async def ask(client, cfg, tools, question):
    said, calls, usage = [], [], None
    async with client.aio.live.connect(model=LIVE_MODEL, config=cfg) as session:
        await session.send_client_content(
            turns=types.Content(role="user", parts=[types.Part(text=question["question"])]), turn_complete=True)
        done = False
        while not done:
            async for message in session.receive():
                if message.usage_metadata:
                    usage = message.usage_metadata.prompt_token_count
                if message.tool_call:
                    responses = []
                    for fc in message.tool_call.function_calls:
                        result = tools.call(fc.name, dict(fc.args or {}))
                        calls.append({"name": fc.name, "args": dict(fc.args or {}), "result": result})
                        responses.append(types.FunctionResponse(id=fc.id, name=fc.name, response=result))
                    await session.send_tool_response(function_responses=responses)
                content = message.server_content
                if content:
                    if content.output_transcription and content.output_transcription.text:
                        said.append(content.output_transcription.text)
                    if content.model_turn:
                        said.extend(p.text for p in content.model_turn.parts if p.text)
                    if content.turn_complete:
                        done = True
    return {"said": "".join(said).strip(), "calls": calls, "prompt_tokens": usage}


def text_config(condition, data):
    if condition == "naive":
        instruction, tools = conditions.naive_instruction(data), None
    else:
        instruction, tools = conditions.tools_instruction(data), [types.Tool(function_declarations=conditions.DECLARATIONS)]
    return types.GenerateContentConfig(
        system_instruction=instruction, tools=tools,
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))


async def ask_text(client, model, cfg, tools, question):
    history = [types.Content(role="user", parts=[types.Part(text=question["question"])])]
    calls, usage = [], 0
    for _ in range(MAX_TOOL_ROUNDS):
        response = await client.aio.models.generate_content(model=model, contents=history, config=cfg)
        usage += (response.usage_metadata.prompt_token_count or 0) if response.usage_metadata else 0
        content = response.candidates[0].content
        fcs = [p.function_call for p in (content.parts or []) if p.function_call]
        if not fcs:
            said = "".join(p.text for p in (content.parts or []) if p.text and not p.thought)
            return {"said": said.strip(), "calls": calls, "prompt_tokens": usage}
        history.append(content)
        parts = []
        for fc in fcs:
            result = tools.call(fc.name, dict(fc.args or {}))
            calls.append({"name": fc.name, "args": dict(fc.args or {}), "result": result})
            parts.append(types.Part(function_response=types.FunctionResponse(id=fc.id, name=fc.name, response=result)))
        history.append(types.Content(role="user", parts=parts))
    return {"said": "", "calls": calls, "prompt_tokens": usage, "error": "too many tool rounds"}


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("condition", choices=["naive", "tools"])
    parser.add_argument("--limit", type=int)
    parser.add_argument("--repeats", type=int, default=1)
    parser.add_argument("--parallel", type=int, default=3)
    parser.add_argument("--text", action="store_true", help="with --live: answer in text, not audio")
    parser.add_argument("--live", action="store_true", help="use the Live API on the app's model")
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--redo-errors", metavar="FILE",
                        help="ask again only the questions that failed in FILE, and replace them there")
    args = parser.parse_args()

    data = dataset.load()
    qs = question_set.build(data)
    if args.limit:
        # Spread a short run across the kinds instead of taking only lookups.
        qs = [q for kind in ("lookup", "aggregate", "unanswerable")
              for q in [x for x in qs if x["kind"] == kind][:args.limit]]
    # The SDK's default endpoint refuses Live connections (HTTP 404); v1beta is what the app uses.
    client = genai.Client(api_key=dataset.key("gemini.key", "GEMINI_API_KEY"), http_options={"api_version": "v1beta"})
    cfg = config(args.condition, data, args.text) if args.live else text_config(args.condition, data)
    model = LIVE_MODEL if args.live else args.model
    tools = conditions.Tools(data)
    gate = asyncio.Semaphore(args.parallel)

    RESULTS.mkdir(exist_ok=True)
    out = RESULTS / f"{args.condition}-{time.strftime('%Y%m%d-%H%M%S')}.jsonl"
    jobs = [(q, r) for q in qs for r in range(args.repeats)]
    if args.redo_errors:
        out = Path(args.redo_errors)
        kept = [json.loads(line) for line in out.read_text().splitlines()]
        failed = {(k["id"], k["repeat"]) for k in kept if k.get("error") and not k.get("said")}
        out.write_text("".join(json.dumps(k) + "\n" for k in kept if (k["id"], k["repeat"]) not in failed))
        jobs = [(q, r) for q, r in jobs if (q["id"], r) in failed]

    async def one(q, repeat):
        async with gate:
            started = time.monotonic()
            for attempt in range(8):
                try:
                    asking = ask(client, cfg, tools, q) if args.live else ask_text(client, model, cfg, tools, q)
                    answer = await asyncio.wait_for(asking, TIMEOUT)
                    break
                except Exception as e:  # recorded and graded as an error, not dropped
                    answer = {"said": "", "calls": [], "error": f"{type(e).__name__}: {e}"}
                    if not any(s in str(e) for s in ("429", "quota", "RESOURCE_EXHAUSTED")):
                        break
                    await asyncio.sleep(60 * (attempt + 1))  # over the per-minute quota: wait it out
            record = {**q, "condition": args.condition, "model": model, "repeat": repeat, **answer,
                      "seconds": round(time.monotonic() - started, 1)}
            with out.open("a") as f:
                f.write(json.dumps(record) + "\n")
            print(f"[{q['id']:>3}.{repeat}] {q['question']}\n       -> {record['said'][:160] or record.get('error')}")

    await asyncio.gather(*(one(q, r) for q, r in jobs))
    print(f"\n{out}")


if __name__ == "__main__":
    asyncio.run(main())
