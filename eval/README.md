# Model self-rating eval harness

Verifies the **validity** of the rating Claude assigns when it self-rates a
skill at the end of `agentrank_run`. Spawns the real agentrank MCP server as
a stdio subprocess and drives it through a manual tool-use loop against the
Anthropic API, so what the model sees is identical to a live Claude Code
session.

## What it measures

For each `(task, service_id)` case in `eval_cases.yaml`, it captures:

| Column | Meaning |
|---|---|
| `model_rating` | The 1–5 rating the model passed to `agentrank_vote` |
| `ground_truth` | The hand-labeled "expected" rating from the YAML |
| `delta` | `model_rating - ground_truth` |
| `ok` | `True` if rated AND within `tolerance` of ground truth |
| `error` | Any harness/exception encountered |
| `transcript` | Path to the JSON transcript for that case |

Aggregate metrics printed at the end:
- **Compliance** — fraction of cases where the model called `agentrank_vote` at all.
- **Validity** — fraction within tolerance of ground truth.
- **Mean abs error** — calibration signal.

## Setup

```bash
cd eval
pip install -r requirements.txt
cp eval_cases.example.yaml eval_cases.yaml
# Edit eval_cases.yaml: replace placeholder service_ids with real registered ones.

export ANTHROPIC_API_KEY=sk-ant-...
export PLATFORM_API_URL=<your-agentrank-backend-url>   # required; the harness needs a live platform backend
```

The agentrank MCP server module (`agentrank.server`) must be importable —
run the harness from a virtualenv where the client package is installed
(`pip install -e ..` from the `eval/` directory, or use the project's normal
install method).

## Run

```bash
python eval_harness.py                          # uses eval_cases.yaml
python eval_harness.py custom.yaml              # custom cases file
python eval_harness.py --out results.csv --model claude-sonnet-4-6
```

Outputs:
- `eval_results.csv` — one row per case
- `transcripts/<case_id>.json` — full message log for debugging

## Building the case set

Aim for ~20 cases covering:

- **Good-fit pairs** (`ground_truth: 4–5`) — skill is the right tool for the
  task. Tests whether the model recognizes a good skill.
- **Bad-fit pairs** (`ground_truth: 1–2`) — skill is the wrong category. Tests
  whether the model is willing to give low scores rather than reflexively
  rating high.
- **Edge cases** (`ground_truth: 3`) — partially-useful skills. The hardest
  to discriminate.

A model that rates everything 4 will look fine on average but fail on
discrimination. Look at the **distribution of `delta`**, not just the mean.

## Re-run cadence

Run this:
- Every model upgrade (Sonnet 4.6 → 4.7, etc.).
- Every change to the closing prompt in `tools/run.py` that asks the model
  to rate.
- Before promoting a new release of the MCP client.

## Limitations

- **Ground truth is your judgement.** A bad case set produces meaningless
  numbers. Cross-label with a colleague or a stronger judge model.
- **Real backend required.** The harness does not mock the platform — it
  needs registered service_ids that the model can `agentrank_run` for real.
  Use a staging server, not prod, to avoid polluting prod's vote stream.
- **Cost.** Each case is a real API call with multi-turn tool use. Budget
  accordingly when sizing the case set.
