"""Claude Code adapter, driven in non-interactive print mode."""

import json
import os
import re
import shlex
import shutil
import signal
import subprocess
from datetime import UTC, datetime

from dev_orchestration.adapters.base import (
    AdapterStatus,
    AgentInterruptedError,
    AgentRequest,
    AgentResult,
    AgentTimeoutError,
    compose_prompt,
)
from dev_orchestration.adapters.endpoint import KeySpend, endpoint_env, reprice_usage
from dev_orchestration.adapters.tokens import claude_usage
from dev_orchestration.adapters.usage import UsageObservation, launch_provider

READ_ONLY_TOOLS = ("Read", "Grep", "Glob")
# What a write role may do without asking: read and edit files in its worktree.
# Shell access is limited to the project's declared validation commands, their test
# runners (so a single test file or a verbose run is allowed), and read-only commands.
WRITE_TOOLS = ("Read", "Grep", "Glob", "Edit", "Write")
# Commands that only read. Excluded on purpose: anything that runs arbitrary code
# (python -c, node -e), writes (sort -o, tee, sed -i), or can do either (find -exec).
READ_ONLY_SHELL = (
    "cat",
    "head",
    "tail",
    "wc",
    "ls",
    "grep",
    "git status",
    "git diff",
    "git log",
    "git show",
)
_TEST_MODULES = {"unittest", "pytest"}
_PACKAGE_RUNNERS = {"npm", "pnpm", "yarn"}
_NPX_TOOLS = {"vitest", "jest", "tsc", "eslint"}


def _runner_prefix(command: str) -> str | None:
    """The test-runner part of one validation command, or None to keep it exact."""
    try:
        tokens = shlex.split(command)
    except ValueError:
        return None
    if not tokens:
        return None
    program = os.path.basename(tokens[0])
    if (
        program.startswith("python")
        and tokens[1:2] == ["-m"]
        and tokens[2:3]
        and tokens[2] in _TEST_MODULES
    ):
        return " ".join(tokens[:3])
    if program == "node" and "--test" in tokens:
        return f"{tokens[0]} --test"
    if program in _PACKAGE_RUNNERS and tokens[1:2] == ["run"] and len(tokens) >= 3:
        return " ".join(tokens[:3])
    if program == "npx" and tokens[1:2] and tokens[1] in _NPX_TOOLS:
        return " ".join(tokens[:2])
    return None


def shell_allowlist(validation_commands: tuple[str, ...]) -> list[str]:
    """Bash permission rules for a write role, without duplicates, in a stable order."""
    rules: list[str] = []

    def add(prefix: str) -> None:
        rule = f"Bash({prefix}:*)"
        if rule not in rules:
            rules.append(rule)

    for command in validation_commands:
        add(command)
    for command in validation_commands:
        for part in re.split(r"\s*&&\s*", command):
            prefix = _runner_prefix(part.strip())
            if prefix:
                add(prefix)
    for command in READ_ONLY_SHELL:
        add(command)
    return rules


DEFAULT_TIMEOUT_SECONDS = 1800


class ClaudeAdapter:
    name = "claude"

    def __init__(self, binary: str = "claude") -> None:
        self.binary = binary

    def healthcheck(self) -> AdapterStatus:
        path = shutil.which(self.binary)
        if path is None:
            return AdapterStatus(
                name=self.name,
                available=False,
                detail="claude not found on PATH. Install Claude Code.",
            )
        # healthcheck never raises: a binary that is on PATH but errors, hangs
        # or is not executable is *unavailable*, which is a fact doctor should
        # report, not a traceback that takes the whole command down.
        try:
            proc = subprocess.run(
                [self.binary, "--version"],
                capture_output=True,
                text=True,
                timeout=30,
                check=False,
            )
        except (subprocess.SubprocessError, OSError) as exc:
            return AdapterStatus(
                name=self.name,
                available=False,
                path=path,
                detail=f"claude found at {path} but did not run: {exc}",
            )
        version = proc.stdout.strip() or None
        return AdapterStatus(
            name=self.name,
            available=True,
            version=version,
            path=path,
            detail=f"claude {version}",
            capabilities={"exec": True, "read_only_review": True},
        )

    def supports(self, capability: str) -> bool:
        return capability in {"exec", "read_only_review"}

    def observe_usage(self) -> UsageObservation:
        # The installed CLI does not expose a reliable read-only allowance probe.
        return UsageObservation(provider=self.name)

    def authenticated(self) -> bool:
        """Check login without reading credentials or starting a model turn."""
        try:
            proc = subprocess.run(
                [self.binary, "auth", "status", "--json"],
                capture_output=True,
                text=True,
                timeout=15,
                check=False,
            )
            status = json.loads(proc.stdout)
        except (OSError, ValueError, subprocess.SubprocessError):
            return False
        return proc.returncode == 0 and status.get("loggedIn") is True

    def build_command(self, request: AgentRequest) -> list[str]:
        cmd = [self.binary, "--output-format", "json"]
        if request.model_alias:
            cmd += ["--model", request.model_alias]
        if request.reasoning:
            cmd += ["--effort", request.reasoning]
        if request.allowed_tools:
            tools = ",".join(request.allowed_tools)
            # --tools is the actual restriction: it removes every other
            # built-in tool from the session. --allowedTools alone only
            # pre-approves the listed tools; anything else still exists and
            # merely needs approval. Only with the tool set fenced this way is
            # it safe to skip permission checks, which headless `-p` mode needs
            # because nothing can answer a permission or workspace-trust
            # prompt in a fresh, dev-orch-managed worktree.
            cmd += ["--tools", tools, "--allowedTools", tools, "--dangerously-skip-permissions"]
        elif request.write_access:
            # Headless mode cannot answer a permission prompt, so without this
            # every edit is refused. acceptEdits covers file edits only; any
            # command not listed here is still refused rather than run.
            allowed = [*WRITE_TOOLS, *shell_allowlist(request.validation_commands)]
            cmd += ["--permission-mode", "acceptEdits", "--allowedTools", ",".join(allowed)]
        if request.expected_schema:
            cmd += ["--json-schema", request.expected_schema.read_text(encoding="utf-8")]
        cmd += ["-p", compose_prompt(request)]
        return cmd

    def run(self, request: AgentRequest) -> AgentResult:
        started = datetime.now(UTC)
        timeout = request.timeout_seconds or DEFAULT_TIMEOUT_SECONDS
        extra: dict = {}
        spend = None
        if request.endpoint is not None:
            extra["env"] = endpoint_env(
                request.role, request.endpoint, request.model_alias or "", os.environ
            )
            spend = KeySpend(request.endpoint, os.environ)
        stdout, stderr, returncode = run_provider_command(
            self.build_command(request), request, self.name, timeout, **extra
        )
        output = _decode_output(stdout)
        try:
            envelope = json.loads(stdout)
        except json.JSONDecodeError:
            envelope = None
        diagnostic = None
        if isinstance(envelope, dict) and envelope.get("is_error"):
            diagnostic = {
                "type": "error",
                "is_error": True,
                "error": envelope.get("result") or envelope.get("error"),
                "reset_at": envelope.get("reset_at"),
            }
            returncode = returncode or 1
        model, usage = claude_call_usage(envelope, request.model_alias)
        if request.endpoint is not None:
            measured = spend.cost() if spend is not None else None
            usage = reprice_usage(usage, request.model_alias or "", request.endpoint, measured)
        return AgentResult(
            provider=self.name,
            model=model,
            exit_code=returncode,
            output=output,
            started_at=started,
            completed_at=datetime.now(UTC),
            usage=usage,
            stderr=stderr or "",
            diagnostic=diagnostic,
        )


def run_provider_command(
    cmd: list[str], request: AgentRequest, provider: str, timeout: int, **extra: object
) -> tuple[str, str, int]:
    """Run one headless provider call; returns (stdout, stderr, returncode).

    Raises AgentTimeoutError on timeout (killing the process group when the run
    tracks the provider's PID) and AgentInterruptedError when a signal ends it.
    """
    if request.on_process_started is None:
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                cwd=request.cwd,
                timeout=timeout,
                check=False,
                **extra,
            )
            stdout, stderr, returncode = proc.stdout, proc.stderr, proc.returncode
        except subprocess.TimeoutExpired as exc:
            raise AgentTimeoutError(request.role, timeout, provider) from exc
    else:
        proc = launch_provider(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            cwd=request.cwd,
            start_new_session=True,
            **extra,
        )
        request.on_process_started(proc.pid)
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    proc.wait()
                except ProcessLookupError:
                    pass
            raise AgentTimeoutError(request.role, timeout, provider) from exc
        finally:
            if request.on_process_finished is not None:
                request.on_process_finished()
        returncode = proc.returncode
    if returncode < 0:
        raise AgentInterruptedError(request.role, provider, -returncode) from (
            subprocess.CalledProcessError(returncode, cmd[0], output=stdout)
        )
    return stdout, stderr or "", returncode


def claude_call_usage(
    envelope: object, requested_model: str | None
) -> tuple[str | None, dict | None]:
    usage = claude_usage(envelope)
    models = envelope.get("modelUsage") if isinstance(envelope, dict) else None
    if not isinstance(models, dict) or not models:
        return requested_model, usage
    by_model = {}
    for model, counts in models.items():
        if not isinstance(counts, dict):
            continue
        by_model[model] = claude_usage(
            {
                "usage": {
                    "input_tokens": counts.get("inputTokens"),
                    "output_tokens": counts.get("outputTokens"),
                    "cache_read_input_tokens": counts.get("cacheReadInputTokens"),
                    "cache_creation_input_tokens": counts.get("cacheCreationInputTokens"),
                },
                "total_cost_usd": counts.get("costUSD"),
            }
        )
    if not by_model:
        return requested_model, usage
    model = next(iter(by_model)) if len(by_model) == 1 else requested_model
    return model, {**(usage or {}), "by_model": by_model}


def _decode_output(stdout: str) -> dict | str:
    """Normalize Claude's JSON result envelope to the provider payload."""
    try:
        output: dict | str = json.loads(stdout)
    except json.JSONDecodeError:
        return stdout
    if not isinstance(output, dict) or "result" not in output:
        return output
    result = output["result"]
    if isinstance(result, dict):
        return result
    if not isinstance(result, str):
        return output
    try:
        decoded = json.loads(result)
    except json.JSONDecodeError:
        return result
    return decoded if isinstance(decoded, dict) else result
