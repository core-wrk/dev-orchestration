"""Antigravity adapter: Google's `agy` command-line tool in non-interactive print mode.

Read-only roles run in `--mode plan`, which refuses file edits. The worker runs in
`--mode accept-edits`, which allows edits; in headless mode any shell command not
allow-listed through `--settings` is refused, and the refusal ends the turn.
"""

import json
import re
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

from dev_orchestration.adapters.base import (
    AdapterStatus,
    AgentRequest,
    AgentResult,
    compose_prompt,
)
from dev_orchestration.adapters.claude import (
    READ_ONLY_SHELL,
    run_provider_command,
    shell_allowlist,
)
from dev_orchestration.adapters.tokens import COUNT_FIELDS, _count, _finish
from dev_orchestration.adapters.usage import UsageObservation

DEFAULT_TIMEOUT_SECONDS = 1800
# Where the Antigravity installer puts `agy` when it is not on PATH.
INSTALL_LOCATION = Path.home() / ".gemini" / "bin" / "agy"


def discover_agy() -> str:
    on_path = shutil.which("agy")
    if on_path:
        return on_path
    if INSTALL_LOCATION.is_file():
        return str(INSTALL_LOCATION)
    return "agy"


def command_rules(validation_commands: tuple[str, ...]) -> list[str]:
    """The Claude worker's shell allow-list, in agy's `command(prefix)` rule form."""
    rules = []
    for rule in shell_allowlist(validation_commands):
        prefix = rule.removeprefix("Bash(").removesuffix(":*)")
        rules.append(f"command({prefix})")
    return rules


def _command_note(rules: list[str]) -> str:
    """Tell the model the shell fence up front: in headless mode a refused command ends
    the turn with no reply, so a stray `find` would otherwise fail the whole stage."""
    allowed = ", ".join(f"`{rule.removeprefix('command(').removesuffix(')')}`" for rule in rules)
    return (
        "\n\n## Shell commands in this session\n"
        f"You may run only commands starting with: {allowed or '(none)'}. "
        "Any other shell command is refused and ends your turn with no answer. "
        "To find, list or read files, use your built-in file viewing and search tools."
    )


class AntigravityAdapter:
    name = "antigravity"

    def __init__(self, binary: str | None = None) -> None:
        self.binary = binary or discover_agy()

    def healthcheck(self) -> AdapterStatus:
        path = shutil.which(self.binary)
        if path is None:
            return AdapterStatus(
                name=self.name,
                available=False,
                detail="agy not found. Install Antigravity's command-line tool "
                "(only needed for Antigravity roles).",
            )
        try:
            proc = subprocess.run(
                [self.binary, "--help"], capture_output=True, text=True, timeout=30, check=False
            )
        except (subprocess.SubprocessError, OSError) as exc:
            return AdapterStatus(
                name=self.name,
                available=False,
                path=path,
                detail=f"agy found at {path} but did not run: {exc}",
            )
        ok = proc.returncode == 0 or "--print" in (proc.stdout + proc.stderr)
        return AdapterStatus(
            name=self.name,
            available=ok,
            path=path,
            detail=f"agy at {path}",
            capabilities={"exec": ok, "read_only_review": ok},
        )

    def supports(self, capability: str) -> bool:
        return capability in {"exec", "read_only_review"}

    def observe_usage(self) -> UsageObservation:
        # agy exposes no read-only probe of the remaining plan allowance.
        return UsageObservation(provider=self.name)

    def build_command(self, request: AgentRequest) -> list[str]:
        cmd = [self.binary, "--output-format", "json"]
        if request.model_alias:
            cmd += ["--model", request.model_alias]
        if request.reasoning:
            cmd += ["--effort", request.reasoning]
        if request.allowed_tools:
            # Plan mode refuses file edits; reviewers may still run read-only commands.
            rules = [f"command({c})" for c in READ_ONLY_SHELL]
            cmd += ["--mode", "plan"]
        elif request.write_access:
            rules = command_rules(request.validation_commands)
            cmd += ["--mode", "accept-edits"]
        else:
            rules = []
            cmd += ["--mode", "plan"]
        # agy refuses reads outside its working folder unless allowed by folder prefix
        # (wildcards do not match). Claude and Codex roles can read the decisions
        # register and other repos, so allow reads under the home folder; writes stay
        # limited to the working folder.
        allow = [*rules, f"read_file({Path.home()})"]
        cmd += ["--settings", json.dumps({"permissions": {"allow": allow}})]
        if request.expected_schema:
            cmd += ["--json-schema", request.expected_schema.read_text(encoding="utf-8")]
        cmd += ["--print", compose_prompt(request) + _command_note(rules)]
        return cmd

    def run(self, request: AgentRequest) -> AgentResult:
        started = datetime.now(UTC)
        timeout = request.timeout_seconds or DEFAULT_TIMEOUT_SECONDS
        stdout, stderr, returncode = run_provider_command(
            self.build_command(request), request, self.name, timeout
        )
        try:
            envelope = json.loads(stdout)
        except json.JSONDecodeError:
            envelope = None
        diagnostic = None
        if isinstance(envelope, dict):
            denied = envelope.get("denied_actions") or []
            failed = envelope.get("status") not in (None, "SUCCESS")
            if failed or (denied and not envelope.get("response")):
                diagnostic = {
                    "type": "error",
                    "is_error": True,
                    "error": stderr.strip()
                    or f"agy ended with status {envelope.get('status')}; refused: {denied}",
                    "denied_actions": denied,
                }
                returncode = returncode or 1
        quota = quota_diagnostic(stderr, datetime.now(UTC)) if returncode else None
        if quota is not None:
            diagnostic = quota
        return AgentResult(
            provider=self.name,
            model=request.model_alias,
            exit_code=returncode,
            output=decode_output(envelope, stdout),
            started_at=started,
            completed_at=datetime.now(UTC),
            usage=antigravity_usage(envelope),
            stderr=stderr,
            diagnostic=diagnostic,
        )


_QUOTA = re.compile(r"RESOURCE_EXHAUSTED|quota reached", re.IGNORECASE)
_RESETS_IN = re.compile(r"Resets in (?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?", re.IGNORECASE)


def quota_diagnostic(stderr: str, now: datetime) -> dict | None:
    """Turn agy's plan-quota error into dev-orch's usage-limit signal, so the run pauses
    until the reset instead of escalating. agy reports e.g. "Individual quota reached.
    ... Resets in 156h28m49s." with status RESOURCE_EXHAUSTED."""
    if not _QUOTA.search(stderr):
        return None
    reset_at = None
    match = _RESETS_IN.search(stderr)
    if match and any(match.groups()):
        hours, minutes, seconds = (int(part or 0) for part in match.groups())
        reset_at = (now + timedelta(hours=hours, minutes=minutes, seconds=seconds)).isoformat()
    first_line = next((line for line in stderr.splitlines() if line.strip()), stderr)
    return {
        "type": "error",
        "is_error": True,
        "code": "usageLimitExceeded",
        "error": f"Antigravity usage limit reached: {first_line.strip()}",
        "reset_at": reset_at,
    }


def decode_output(envelope: object, stdout: str) -> dict | str:
    """The structured reply when a schema was given, else the reply text (as JSON if it is)."""
    if not isinstance(envelope, dict):
        return stdout
    structured = envelope.get("structured_output")
    if isinstance(structured, dict):
        return structured
    response = envelope.get("response")
    if not isinstance(response, str):
        return envelope
    try:
        decoded = json.loads(response)
    except json.JSONDecodeError:
        return response
    return decoded if isinstance(decoded, dict) else response


def antigravity_usage(envelope: object) -> dict | None:
    if not isinstance(envelope, dict) or not isinstance(envelope.get("usage"), dict):
        return None
    usage = envelope["usage"]
    counts = dict.fromkeys(COUNT_FIELDS, 0)
    # agy reports cache reads separately from input (they can exceed it).
    counts["input_tokens"] = _count(usage.get("input_tokens"))
    counts["cached_input_tokens"] = _count(usage.get("cache_read_tokens"))
    thinking = _count(usage.get("thinking_tokens"))
    counts["output_tokens"] = _count(usage.get("output_tokens")) + thinking
    counts["reasoning_tokens"] = thinking
    turns = envelope.get("num_turns")
    return _finish(counts, num_turns=turns if isinstance(turns, int) else None)
