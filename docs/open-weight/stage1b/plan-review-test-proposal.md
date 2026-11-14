# Proposal: is Qwen worth keeping as plan reviewer? (not run)

## Goal

Decide, from evidence, whether Qwen3.8-27B should review plans in configuration B, or
whether DeepSeek V4.1 Flash should review everything. Today's runs can't answer it: B's
plan reviews cost about four times A's, and neither model has been tested on plans with
known flaws beyond two cases (PR1 flawed, PR2 clean, where both models wrongly rejected PR2).

## What would be tested

A set of 14 plans, each reviewed by both models, three times each (84 reviews).

| Part | Plans | Truth known from |
|---|---|---|
| Planted flaws | 6 clean approved plans from the Stage 1A epics, each paired with a copy that has exactly one flaw inserted | We insert it, so we know it |
| Past real cases | PR1 (three real blocking flaws) and PR2 (clean) | Historical review record |
| Plans the models wrote | The 6 plans DeepSeek wrote in Stage 1B version 1 that scored below 100% | Which hidden checks the finished code missed |

Planted flaws copy kinds of mistake that past reviewers really caught: a state the plan
never handles, a step that contradicts a decision, a migration that drops data, an
acceptance criterion nothing tests, an edit outside the allowed scope, an unsafe default.
One flaw per plan keeps the answer unambiguous.

## How it is scored

- **Caught:** a blocking finding names the planted flaw (matched by its key terms, then
  checked by hand).
- **False rejection:** a blocking finding on a clean plan that is not a real defect, judged
  by you.
- **Consistency:** the same verdict on all three repeats.
- **Cost per review**, from recorded tokens.

## Decision rule, fixed before any run

Keep Qwen as plan reviewer only if it does at least one of these:
1. catches at least as many flaws as DeepSeek with no more false rejections, or
2. catches at least two flaws DeepSeek misses, so that using both is worth the extra cost.

Otherwise DeepSeek reviews plans, and Qwen keeps only classify.

## Safeguards

- **Independence check:** for the DeepSeek-written plans, compare Qwen reviewing them with
  DeepSeek reviewing its own. That is the real "second opinion" case.
- **Planted flaws are written by me, which could leave tells.** You should read the
  answer key once, and I'll avoid wording that only appears in flawed plans.
- Answer key kept outside every folder the models can read, as in Stage 1A.

## Cost and effort

About $3–5 on OpenRouter at the pinned providers, under two hours of run time, and about
30 minutes of your time to approve the flaws and judge false rejections. Built on the
Stage 1A harness (it already runs plan-review tests), so the work is writing the 14 plans
and their answer key.

## Decision for you

Approve the set and decision rule, or change them, before anything is built.
