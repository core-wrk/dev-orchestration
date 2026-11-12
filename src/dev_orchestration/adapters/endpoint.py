"""Route a Claude-adapter role to a custom model endpoint, and price it honestly.

The Claude CLI prices every token at Claude rates, so for a role that talks to
another service its own cost figure is wrong. This module drops that figure and,
for OpenRouter, replaces it with an estimate from OpenRouter's published
per-token prices.
"""

from __future__ import annotations

import json
import urllib.request
from collections.abc import Mapping
from urllib.parse import urlparse

from dev_orchestration.adapters.base import EndpointKeyMissingError
from dev_orchestration.config.models import EndpointConfig

OPENROUTER_CATALOG_URL = "https://openrouter.ai/api/v1/models"
COST_SOURCE_ESTIMATE = "openrouter_list_price_estimate"
COST_SOURCE_UNKNOWN = "unknown"

_catalog: dict[str, dict[str, float]] | None = None


def endpoint_env(
    role: str, endpoint: EndpointConfig, model: str, environ: Mapping[str, str]
) -> dict[str, str]:
    """Environment for one subprocess call. Fails before launch if the key is absent."""
    key = environ.get(endpoint.api_key_env, "").strip()
    if not key:
        raise EndpointKeyMissingError(role, endpoint.api_key_env)
    env = dict(environ)
    env.update(
        {
            "ANTHROPIC_BASE_URL": endpoint.base_url,
            "ANTHROPIC_AUTH_TOKEN": key,
            # Empty, not absent: otherwise the CLI falls back to its own login.
            "ANTHROPIC_API_KEY": "",
            "ANTHROPIC_MODEL": model,
            "ANTHROPIC_DEFAULT_OPUS_MODEL": model,
            "ANTHROPIC_DEFAULT_SONNET_MODEL": model,
            "ANTHROPIC_DEFAULT_HAIKU_MODEL": model,
            "ANTHROPIC_SMALL_FAST_MODEL": model,
            "CLAUDE_CODE_SUBAGENT_MODEL": model,
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
        }
    )
    return env


def is_openrouter(endpoint: EndpointConfig) -> bool:
    return urlparse(endpoint.base_url).hostname == "openrouter.ai"


def fetch_catalog() -> dict[str, dict[str, float]] | None:
    """Per-token prices by model id, or None if OpenRouter can't be reached."""
    global _catalog
    if _catalog is not None:
        return _catalog
    try:
        with urllib.request.urlopen(OPENROUTER_CATALOG_URL, timeout=15) as response:
            data = json.load(response)["data"]
        prices: dict[str, dict[str, float]] = {}
        for item in data:
            raw = item.get("pricing") or {}
            prices[item["id"]] = {
                name: float(raw[name])
                for name in ("prompt", "completion", "input_cache_read")
                if raw.get(name) is not None
            }
    except (OSError, ValueError, KeyError, TypeError):
        return None
    _catalog = prices
    return prices


def _estimate(counts: Mapping[str, object], price: Mapping[str, float] | None) -> float | None:
    if not price or "prompt" not in price or "completion" not in price:
        return None

    def count(name: str) -> int:
        value = counts.get(name)
        return value if isinstance(value, int) else 0

    cached_price = price.get("input_cache_read", price["prompt"])
    return (
        count("input_tokens") * price["prompt"]
        + count("cache_creation_tokens") * price["prompt"]
        + count("cached_input_tokens") * cached_price
        + count("output_tokens") * price["completion"]
    )


def _price(catalog: dict[str, dict[str, float]] | None, model: str) -> dict[str, float] | None:
    """Catalog price for a model, falling back from a routing variant (":floor") to its base."""
    if not catalog:
        return None
    return catalog.get(model) or catalog.get(model.split(":", 1)[0])


def reprice_usage(usage: dict | None, model: str, endpoint: EndpointConfig) -> dict | None:
    """Replace the Claude-priced cost with an honest figure, or none at all."""
    if usage is None:
        return None
    catalog = fetch_catalog() if is_openrouter(endpoint) else None
    result = {key: value for key, value in usage.items() if key != "cost_usd"}
    total = _estimate(usage, _price(catalog, model))
    if total is not None:
        result["cost_usd"] = total
    by_model = usage.get("by_model")
    if isinstance(by_model, dict):
        result["by_model"] = {}
        for name, counts in by_model.items():
            entry = {key: value for key, value in counts.items() if key != "cost_usd"}
            cost = _estimate(counts, _price(catalog, name))
            if cost is not None:
                entry["cost_usd"] = cost
            result["by_model"][name] = entry
    result["cost_source"] = COST_SOURCE_ESTIMATE if total is not None else COST_SOURCE_UNKNOWN
    return result
