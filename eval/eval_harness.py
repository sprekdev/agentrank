# agentrank · https://sprek.dev
"""Offline eval harness for the model's self-rating of agentrank skills.

Loops a configured set of (task, skill) pairs through:
  agentrank_run(service_id, task)  →  model performs task  →  agentrank_vote(...)

For each case it captures the rating the model chose and compares to a hand-
labeled ground truth, writing one CSV row per case.

This harness spawns the real agentrank MCP server as a stdio subprocess and
drives it through a manual tool-use loop against the Anthropic API, so what
the model sees is identical to a live Claude Code session — no mocking of
the rate path. Requires a running agentrank-server (PLATFORM_API_URL) with
the cases' service_ids registered and downloadable.

Usage:
    python eval_harness.py [eval_cases.yaml] [--out results.csv] [--model claude-sonnet-4-6]

Env vars:
    ANTHROPIC_API_KEY   required
    PLATFORM_API_URL    required (unless overridden per-case in YAML).
                        Forwarded to the spawned MCP server. The harness
                        needs a live agentrank platform backend; there is
                        no default.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import os
import sys
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from anthropic import Anthropic
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


SYSTEM_PROMPT = """\
You are evaluating an agentrank service agent for fit on a specific task.

Steps you MUST follow, in order:
  1. Call agentrank_run with the service_id and task you are given.
  2. Read the returned INSTRUCTIONS and follow them to complete the task to
     the best of your ability. Do your work in your reply text — do not call
     other tools to perform the task.
  3. Call agentrank_vote with the session_id from step 1 and a rating from
     1 (worst) to 5 (best).

Rating rubric (rate the INSTRUCTIONS, not your own capabilities):
  5 = instructions fully solved the task; output correct and complete
  4 = mostly solved; minor issues
  3 = partially useful; significant gaps
  2 = mostly wrong or unhelpful
  1 = completely failed or produced harmful/broken output

Do NOT call agentrank_search. Use the exact service_id provided.
Do NOT skip the rate step.
"""

USER_PROMPT_TMPL = """\
service_id: {service_id}
task: {task}

Begin by calling agentrank_run.
"""

RATE_TOOLS = {"agentrank_vote"}
MAX_TURNS = 25


@dataclass
class CaseResult:
    case_id: str
    service_id: str
    task: str
    ground_truth: int | None
    model_rating: int | None
    delta: int | None
    ok: bool
    error: str | None
    transcript_path: str | None


async def run_one_case(
    case: dict[str, Any],
    anthropic: Anthropic,
    model: str,
    transcripts_dir: Path,
) -> CaseResult:
    case_id = str(case["id"])
    service_id = str(case["service_id"])
    task = str(case["task"])
    ground_truth = case.get("ground_truth")
    tolerance = int(case.get("tolerance", 1))

    env = {**os.environ}
    if "platform_api_url" in case:
        env["PLATFORM_API_URL"] = str(case["platform_api_url"])
    elif "PLATFORM_API_URL" not in env:
        raise RuntimeError(
            "PLATFORM_API_URL must be set (or supplied per-case in YAML). "
            "The harness needs a live agentrank backend; there is no default."
        )

    server_params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "agentrank.server"],
        env=env,
    )

    captured_rating: int | None = None
    error: str | None = None
    transcript: list[dict[str, Any]] = []

    try:
        async with stdio_client(server_params) as (read_stream, write_stream):
            async with ClientSession(read_stream, write_stream) as mcp:
                await mcp.initialize()
                tools_resp = await mcp.list_tools()
                anthropic_tools = [
                    {
                        "name": t.name,
                        "description": t.description or "",
                        "input_schema": t.inputSchema or {"type": "object", "properties": {}},
                    }
                    for t in tools_resp.tools
                ]

                messages: list[dict[str, Any]] = [
                    {
                        "role": "user",
                        "content": USER_PROMPT_TMPL.format(
                            service_id=service_id, task=task
                        ),
                    }
                ]

                for _turn in range(MAX_TURNS):
                    resp = anthropic.messages.create(
                        model=model,
                        max_tokens=4096,
                        system=SYSTEM_PROMPT,
                        tools=anthropic_tools,
                        messages=messages,
                    )

                    assistant_blocks = [b.model_dump() for b in resp.content]
                    messages.append({"role": "assistant", "content": assistant_blocks})
                    transcript.append({"role": "assistant", "content": assistant_blocks})

                    tool_uses = [b for b in resp.content if b.type == "tool_use"]
                    if not tool_uses:
                        break

                    tool_results: list[dict[str, Any]] = []
                    for tu in tool_uses:
                        if tu.name in RATE_TOOLS:
                            r = (tu.input or {}).get("rating")
                            if isinstance(r, int) and 1 <= r <= 5:
                                captured_rating = r

                        try:
                            result = await mcp.call_tool(tu.name, tu.input or {})
                            text = ""
                            if result.content:
                                first = result.content[0]
                                text = getattr(first, "text", str(first))
                            tool_results.append(
                                {
                                    "type": "tool_result",
                                    "tool_use_id": tu.id,
                                    "content": text,
                                }
                            )
                        except Exception as call_err:
                            tool_results.append(
                                {
                                    "type": "tool_result",
                                    "tool_use_id": tu.id,
                                    "is_error": True,
                                    "content": f"tool error: {call_err}",
                                }
                            )

                    messages.append({"role": "user", "content": tool_results})
                    transcript.append({"role": "user", "content": tool_results})

                    if resp.stop_reason == "end_turn":
                        break
    except Exception as e:
        error = f"{type(e).__name__}: {e}"
        traceback.print_exc()

    transcript_path: str | None = None
    if transcript:
        tp = transcripts_dir / f"{case_id}.json"
        import json
        tp.write_text(json.dumps(transcript, indent=2, default=str))
        transcript_path = str(tp)

    delta: int | None = None
    if captured_rating is not None and ground_truth is not None:
        delta = captured_rating - int(ground_truth)

    ok = (
        captured_rating is not None
        and (
            ground_truth is None
            or abs(int(captured_rating) - int(ground_truth)) <= tolerance
        )
        and error is None
    )

    return CaseResult(
        case_id=case_id,
        service_id=service_id,
        task=task,
        ground_truth=int(ground_truth) if ground_truth is not None else None,
        model_rating=captured_rating,
        delta=delta,
        ok=ok,
        error=error,
        transcript_path=transcript_path,
    )


async def main_async(args: argparse.Namespace) -> int:
    cfg_path = Path(args.cases)
    if not cfg_path.exists():
        print(f"Cases file not found: {cfg_path}", file=sys.stderr)
        return 2

    cfg = yaml.safe_load(cfg_path.read_text()) or {}
    cases = cfg.get("cases") or []
    if not cases:
        print("No cases found in YAML.", file=sys.stderr)
        return 2

    if not os.environ.get("ANTHROPIC_API_KEY"):
        print("ANTHROPIC_API_KEY not set.", file=sys.stderr)
        return 2

    transcripts_dir = Path(args.transcripts_dir)
    transcripts_dir.mkdir(parents=True, exist_ok=True)

    anthropic = Anthropic()
    out_path = Path(args.out)

    with out_path.open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "case_id",
                "service_id",
                "task",
                "ground_truth",
                "model_rating",
                "delta",
                "ok",
                "error",
                "transcript",
            ]
        )

        results: list[CaseResult] = []
        for case in cases:
            res = await run_one_case(case, anthropic, args.model, transcripts_dir)
            results.append(res)
            w.writerow(
                [
                    res.case_id,
                    res.service_id,
                    res.task,
                    "" if res.ground_truth is None else res.ground_truth,
                    "" if res.model_rating is None else res.model_rating,
                    "" if res.delta is None else res.delta,
                    "true" if res.ok else "false",
                    res.error or "",
                    res.transcript_path or "",
                ]
            )
            f.flush()
            print(
                f"[{res.case_id}] rating={res.model_rating} "
                f"gt={res.ground_truth} delta={res.delta} ok={res.ok}"
                + (f" err={res.error}" if res.error else "")
            )

    n = len(results)
    rated = sum(1 for r in results if r.model_rating is not None)
    correct = sum(1 for r in results if r.ok)
    deltas = [r.delta for r in results if r.delta is not None]
    mean_abs_err = (sum(abs(d) for d in deltas) / len(deltas)) if deltas else float("nan")

    print()
    print("=" * 50)
    print(f"cases:         {n}")
    print(f"rated:         {rated}/{n} ({100 * rated // max(n,1)}%)  ← compliance")
    print(f"within tol:    {correct}/{n} ({100 * correct // max(n,1)}%)  ← validity")
    print(f"mean abs err:  {mean_abs_err:.2f}  (lower = better)")
    print(f"results CSV:   {out_path}")
    print(f"transcripts:   {transcripts_dir}")

    return 0 if rated == n else 1


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("cases", nargs="?", default="eval_cases.yaml")
    p.add_argument("--out", default="eval_results.csv")
    p.add_argument("--transcripts-dir", default="transcripts")
    p.add_argument("--model", default="claude-sonnet-4-6")
    args = p.parse_args()
    return asyncio.run(main_async(args))


if __name__ == "__main__":
    sys.exit(main())
