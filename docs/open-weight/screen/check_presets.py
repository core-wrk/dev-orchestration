"""Confirm each Stage 1B OpenRouter preset serves from the provider we pinned.

    set -a; . ./.env; set +a
    .venv/bin/python -I docs/open-weight/screen/check_presets.py

Sends one tiny request to each preset (a few cents at most) and prints the provider that
answered. A preset that is missing, or that answers from a provider outside its allowed
list, is reported as a failure. Never prints the API key.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

PRESETS = {
    "@preset/dorch-deepseek": {"DeepInfra", "Parasail"},
    "@preset/dorch-qwen": {"Modal", "Near AI"},
}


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
    for preset, allowed in PRESETS.items():
        try:
            data = ask(preset)
        except urllib.error.HTTPError as exc:
            print(f"FAIL {preset}: HTTP {exc.code} {exc.read()[:200]!r}")
            failed += 1
            continue
        provider = data.get("provider", "?")
        ok = provider in allowed
        failed += not ok
        print(
            f"{'ok  ' if ok else 'FAIL'} {preset}: answered by {provider} (allowed: {sorted(allowed)})"
        )
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
