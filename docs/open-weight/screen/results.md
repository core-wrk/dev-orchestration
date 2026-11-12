# Stage 1A results

Plan: [`../screen-plan.md`](../screen-plan.md).

## Step 1: zero retention, key limit, candidates (2026-11-12)

**Key:** limit $40, usage $0.2936 after this step (step 1 cost about $0.0002).

**Zero-retention setting is enforced.** Two models that have no zero-retention server
(`nex-agi/nex-n2.6`, `kt/midm-k-3.0-pro`) were refused with HTTP 404: "0 endpoints … matching
your guardrail restrictions and data policy".

**Candidates.** Each answered a tool-call request ("use the add tool to add 2 and 3") through
OpenRouter's Anthropic-format endpoint, the route dev-orch uses, with a correct
`add(a=2, b=3)` call. A plain request was served by a server on OpenRouter's zero-retention
list (`/api/v1/endpoints/zdr`).

| Model | Size | Fits | Serving company seen | Zero-retention servers with tools |
|---|---|---|---|---|
| `qwen/qwen3.8-27b` | 27B dense | Mac mini | Wafer | Nebius, PrimeIntellect, Modal, Tenstorrent, Wafer, DekaLLM |
| `nvidia/nemotron-3-super-120b-a12b` | 120B total, 12B active | Mac Studio | DekaLLM | DekaLLM, DeepInfra |
| `google/gemma-4-31b-it` | 30.7B dense | Mac mini | CoreWeave | several, including CoreWeave |

**Why Gemma 4 31B is the third model:** it's a different model family from the other two,
its size is published, it fits the mini, and it costs $0.20/$0.40 per million tokens.
Not chosen: GLM-5.3-Flash (size not published, so it can't be checked against the size
limit), Nemotron 3.5 Lightning and Qwen3.6-35B-A3B (same families as existing candidates,
3B active), and Ling 3.1 Flash, MiMo v2.6 Flash and Step 3.7 Flash (over 120B).

**Cost note:** zero-retention servers charge different prices. For Qwen, they range from
$0.04 to $0.45 per million input tokens and from $0.66 to $3.00 per million output tokens,
against a catalog default of $0.15/$1.88. The ledger estimate uses the catalog price, so it
can be off in either direction. The check against OpenRouter's counter after each round
stays the real limit.
