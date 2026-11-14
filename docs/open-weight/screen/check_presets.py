"""Confirm each Stage 1B OpenRouter preset serves from the provider we pinned.

    set -a; . ./.env; set +a
    .venv/bin/python -I docs/open-weight/screen/check_presets.py

Sends three tiny requests to each preset (a few cents at most) and prints the provider that
answered each. A preset that is missing, answers from a provider outside its allowed list,
or does not use its first-choice provider, is reported as a failure. Never prints the API key.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

# preset -> (first-choice provider, every provider the preset may use)
PRESETS = {
    "@preset/dorch-deepseek": ("DeepInfra", {"DeepInfra", "Parasail"}),
    "@preset/dorch-qwen": ("Modal", {"Modal", "Near AI"}),
}
TRIES = 3


def ask(model: str) -> dict:
    body = json.dumps({"model": model, "max_tokens": 16,
                       "messages": [{"role": "user", "content": "Reply with the word ok."}]}).encode()  # fmt: skip
    request = urllib.request.Request(
        "https://openrouter.ai/api/v1/chat/completions", data=body,
        headers={"Authorization": f"Bearer {os.environ['OPENROUTER_API_KEY']}",
                 "Content-Type": "application/json"},
    )  # fmt: skip
    with urllib.request.urlopen(request, timeout=120) as reply:
        return json.load(reply)


def main() -> int:
    if not os.environ.get("OPENROUTER_API_KEY"):
        print("OPENROUTER_API_KEY is not set")
        return 2
    failed = 0
    for preset, (first, allowed) in PRESETS.items():
        answers = []
        for _ in range(TRIES):
            try:
                answers.append(ask(preset).get("provider", "?"))
            except urllib.error.HTTPError as exc:
                print(f"FAIL {preset}: HTTP {exc.code} {exc.read()[:300]!r}")
                answers = []
                break
        if not answers:
            failed += 1
            continue
        outside = [a for a in answers if a not in allowed]
        wrong_first = [a for a in answers if a != first]
        ok = not outside and not wrong_first
        failed += not ok
        note = "" if ok else f" (expected {first} first; outside the list: {sorted(set(outside))})"
        print(f"{'ok  ' if ok else 'FAIL'} {preset}: answered by {answers}{note}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
