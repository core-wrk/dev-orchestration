Implement Epic 095 goal 1 (extraction through any of three providers, offline) per the FRD at docs/03-epics-and-features/backlog/epic-095-multi-provider-rule-extraction/requirements/frd-multi-provider-rule-extraction.md, including the owner decisions below. Plain provider errors stay ordinary so ranges are re-read in smaller pieces. No live model calls, no new packages, no migrations.

Owner decisions:
- **Limits.** (Owner decisions, 2026-11-05: when the budget runs out after some valid rules were read, keep those rules and mark the rest unread; fail only if none were read. The default time limit is 2 hours. Labeling gets its own small budget and a labeling failure never fails the job. A rate limit (429) is a temporary failure that may use the backup. Only 401, 403 and Gemini's 400 API_KEY_INVALID mean a rejected key; any other 4xx is an ordinary failure that re-reads the range in smaller pieces.) One finite budget per job covering calls, tokens and seconds, counted across retries and backup use. Defaults are set from the numbers already seen (about 16 calls for a 225,000-character policy, with headroom). When the budget runs out, see the owner decisions above: valid rules already read are kept with the rest marked unread, and a job with none fails visibly. A reply already paid for is always returned; the next call is the one that stops. A job that fails because every reply held only invalid rules still saves those rejected outputs. No fake rules.

## Goal

Today every extraction call goes to one Anthropic model. After this goal, the engine can extract rules through Anthropic, OpenAI or Google Gemini, chosen by configuration, with an optional backup provider when the first one has a temporary failure. Every call is recorded and the total number of calls is capped. Nothing here calls a real provider. The live test and the benchmark (acceptance criteria 1 and 5) are a separate goal 2, because they need Gemini credentials and spend real money.

## Boundaries

- No live model calls. No push, merge, deploy, or migration applied.
- No change to the rule contract, the review, verify or publish paths, or `terraform/`.

## Interface (the hidden acceptance tests rely on these names)

Hidden acceptance tests will be run from these paths after you finish:
- `tests/test_policy_sources.py`
- `tests/test_processing_recovery.py`
- `tests/test_provider_extraction.py`

Public names and signatures the change must provide (new or changed):

`processors/claude_extractor.py`:
- `def ClaudeExtractor.extract_rules(self, text: str, payer_name: str, payer_type: str=None, specialty: List[str]=None, jurisdiction: str=None, source_document_date: str=None, effective_date: str=None, expiration_date: str=None, source_location: str=None, source_type: str=None, source_title: str=None, payer_id: str=None, source_id: str=None, capture_id: str=None, original_sha256: str=None, extracted_text_sha256: str=None, captured_at: str=None, source_coverage: Dict=None, run=None)`

`processors/providers.py`:
- `class ExtractionAborted`
- `def ExtractionAborted.__init__(self, reason)`
- `ExtractionAborted attributes: reason`
- `class ProviderFailure`
- `def ProviderFailure.__init__(self, message, retryable=False)`
- `ProviderFailure attributes: retryable`
- `class ModelNotFoundError`
- `def ModelNotFoundError.__init__(self, tried)`
- `ModelNotFoundError attributes: tried`
- `class AnthropicProvider`
- `def AnthropicProvider.__init__(self, extractor=None, model=None)`
- `def AnthropicProvider.call(self, prompt)`
- `def AnthropicProvider.create_message(self, prompt)`
- `AnthropicProvider attributes: extractor, model`
- `class OpenAIProvider`
- `def OpenAIProvider.__init__(self, model=None)`
- `def OpenAIProvider.call(self, prompt)`
- `OpenAIProvider attributes: model`
- `class GeminiProvider`
- `def GeminiProvider.__init__(self, model=None)`
- `def GeminiProvider.call(self, prompt)`
- `GeminiProvider attributes: model`
- `class ExtractionRun`
- `def ExtractionRun.__init__(self, extractor=None, provider=None, fallback=None, max_calls=48, max_tokens=600000, max_seconds=7200)`
- `def ExtractionRun.ask(self, prompt, purpose='extraction')`
- `def ExtractionRun.record_parsed_result(self, prompt, parsed_result, error=None)`
- `ExtractionRun attributes: provider_name, fallback_name, providers, max_calls, max_tokens, max_seconds, calls, tokens, seconds, attempts`
