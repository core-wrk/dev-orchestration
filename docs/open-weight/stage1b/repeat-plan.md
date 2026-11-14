# Plan: three repeats of every Stage 1B goal on configuration A (not run)

## Goal

Find out how reliably configuration A (DeepSeek V4.1 Flash in every role) finishes and passes
each of the six Stage 1B goals when the framework stays fixed, and get a firm per-run cost for
A before configuration C is considered. So far each goal has one or two runs, taken under
three different framework versions, so none of the results can be compared with another.

## What will run

- **Goals:** I1 (092), I2 (094), I3 (093 goal 1), I4 (093 goal 2), I5 (095) and I6 (091), each
  three times: **18 runs**. I1 is included as the control, because it has not yet run on the
  current framework.
- **Framework:** frozen at the current commit. It carries the version 2 prompts and the repair
  guard. Prompts, role files, requests and hidden tests do not change between runs.
- **Same settings as before:** DeepSeek through `@preset/dorch-deepseek` (DeepInfra, then
  Parasail), the macOS sandbox, no Anthropic login, $3 and 3 hours per run.
- **Six lanes in parallel**, one per goal, each running its three repeats one after another.
  A fresh copy of the snapshot is used every time, so repeats do not affect each other.
  Expected time: about 3 hours.

## What is recorded

Per run: final state, hidden-test result and per-check score, escalation cause, review and
repair rounds, guard events, time, and tokens by role. Per goal, after its third run: how many
runs finished (`COMPLETE_LOCAL`), how many passed every hidden test, and the lowest, middle and
highest check score. I will send an update as each goal's third run finishes.

## Cost

About **$8–9 billed** for the 18 runs (range $7–11), from about $0.35 per run by token estimate
times the 1.35 factor the last stage showed. The key has about $14 left after the planned
work. **Please raise the key limit to $70** so a long review loop cannot stop a lane. No other
OpenRouter calls will run during the repeats, so the key's total movement will equal the cost of
these 18 runs. That gives an exact cost for A instead of an estimate.

## How the result will be read

- Figures are descriptive. Eighteen runs cannot show a 90–95% completion rate, only a rough
  range with a wide margin.
- **Moves forward** for a goal if at least two of its three runs pass every hidden test.
- **Needs work first** if fewer than one run in three passes every hidden test across the
  stage. Then the next step is a framework or prompt change (I2's planning gap is the first
  candidate), not more runs.
- Escalations are reported by cause. A cause that appears in two or more runs is a framework
  finding, as repair scope and scratch files were.

## Risks

- **I2 will probably repeat its low score** (4/11 and 2/11 so far) because its plan leaves out
  details the hidden tests need. The repeats will show that clearly, but will not improve it.
- **Eighteen runs share one machine and one key.** If a lane stalls on a provider outage, the
  provider's per-day usage export (available after midnight UTC) shows whether the fallback
  provider was used.
- **A repeat that finishes by luck** is not evidence of reliability; the three-run spread per
  goal is what counts.

## Needs before starting

1. Raise the key limit to $70.
2. A small launcher change so results are labelled per repeat (`a-r1`, `a-r2`, `a-r3`) and each
   lane takes one goal. About 10 lines.
3. Your go-ahead.
