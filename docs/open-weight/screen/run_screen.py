"""Run the Stage 1A tests against open-weight models through dev-orch's own role code.

    .venv/bin/python -I docs/open-weight/screen/run_screen.py --dry-run
    .venv/bin/python -I docs/open-weight/screen/run_screen.py --check-isolation
    .venv/bin/python -I docs/open-weight/screen/run_screen.py --round smoke --models qwen,nemotron,gemma

Each call goes through dev-orch's stage functions (role instructions, context packet,
schemas, one schema retry) and the Claude adapter with a per-role OpenRouter endpoint.
The adapter launches a per-run wrapper that:
  A. runs the Claude CLI inside a macOS sandbox that can read and write only that run's
     folder (plus shared, answer-free dependencies);
  B. points the CLI at an empty config folder, so no personal instructions, hooks,
     plugins, memory or MCP servers load.
After each run, C. audits the CLI transcript for paths outside the run folder and for any
answer-key tripwire string.

Every model call is appended to ledger.csv; graded outcomes go to screen-results.csv.
Budget limits from screen-plan.md are enforced before each test.
"""

from __future__ import annotations

import argparse
import csv
import dataclasses
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import textwrap
import threading
import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import yaml

from dev_orchestration.adapters.base import (
    AgentInterruptedError,
    AgentRequest,
    AgentResult,
    AgentTimeoutError,
)
from dev_orchestration.adapters.claude import READ_ONLY_TOOLS, ClaudeAdapter
from dev_orchestration.adapters.codex import CodexAdapter
from dev_orchestration.adapters.registry import RoleRegistry
from dev_orchestration.artifacts.store import RunStore
from dev_orchestration.config.models import EndpointConfig, ProjectConfig, RoleConfig
from dev_orchestration.context.assembler import Category, PromptBudgetError
from dev_orchestration.context.packet import ContextRef
from dev_orchestration.domain.enums import Tier
from dev_orchestration.domain.findings import Finding
from dev_orchestration.domain.run import GitBlock, RunManifest
from dev_orchestration.scope import ScopeFence
from dev_orchestration.workflow import stages
from dev_orchestration.workflow.bootstrap import (
    prepare_classification_references,
    resolve_run_policy,
    resolve_runtime_context,
)
from dev_orchestration.workflow.invoke import AgentInvocationError, SchemaEscalation

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "manifest"))
import check_oracles as co

USER_HOME = Path.home()
HOME = Path(os.environ.get("SCREEN_HOME", USER_HOME / ".dev-orchestration/open-weight-screen"))
TESTS, KEYS, REFS, DEPS, RUNS = (HOME / n for n in ("tests", "keys", "refs", "deps", "runs"))
ENGINE_BIN = DEPS / "engine-venv" / "bin"
CLAUDE_BINARY = shutil.which("claude") or str(USER_HOME / ".local/bin/claude")
CATALOG = yaml.safe_load((HERE / "catalog.yaml").read_text(encoding="utf-8"))
LEDGER = HERE / "ledger.csv"
RESULTS = HERE / "screen-results.csv"

MODELS = {
    "qwen": "qwen/qwen3.8-27b",
    "nemotron": "nvidia/nemotron-3-super-120b-a12b",
    "gemma": "google/gemma-4-31b-it",
    # Implementation round (2026-11-12): coding-focused candidates, all with a
    # zero-retention server on OpenRouter.
    "devstral": "mistralai/devstral-2512",
    "qwencoder": "qwen/qwen3-coder-next",
    "glm": "z-ai/glm-5.3",
    "mimo": "xiaomi/mimo-v2.6-pro",
    "dsflash": "deepseek/deepseek-v4.1-flash-1017",
    # Frontier baseline (2026-11-13): the same tests through each vendor's own headless
    # CLI on the user's subscriptions, so no OpenRouter spend.
    "sonnet": "claude-sonnet-5-5",
    "opus": "claude-opus-5-5",
    "terra": "gpt-6.1-terra",
    "sol": "gpt-6.1-sol",
    "luna": "gpt-6-luna",
}
# Which CLI runs each frontier model; every other model goes through OpenRouter.
FRONTIER = {
    "claude-sonnet-5-5": "claude",
    "claude-opus-5-5": "claude",
    "gpt-6.1-terra": "codex",
    "gpt-6.1-sol": "codex",
    "gpt-6-luna": "codex",
}
CODEX_BINARY = shutil.which("codex") or str(USER_HOME / ".local/bin/codex")
CODEX_INSTALL = USER_HOME / ".dev-orchestration" / "codex-cli"  # the CLI's own code, no answers
CODEX_AUTH = USER_HOME / ".codex" / "auth.json"


def provider_for(model: str) -> str:
    return FRONTIER.get(model, "claude")


# Lowest-price zero-retention server per request (OpenRouter ":floor"); default routing
# spread calls across servers whose cached-token prices differ up to 55-fold.
ROUTE_SUFFIX = ":floor"
# Server choice per model, set as OpenRouter presets on 2026-11-12 (cost/speed balance):
# Qwen -> Modal then DekaLLM; Nemotron -> DeepInfra only; both zero-retention, no fallback.
ROUTES = {
    "qwen/qwen3.8-27b": "@preset/screen-qwen",
    "nvidia/nemotron-3-super-120b-a12b": "@preset/screen-nemotron",
}


# Largest reply the CLI may request, per model. DeepInfra caps Nemotron at 16,384 output
# tokens; the CLI asks for 32,000 by default, which made routing fall back to DekaLLM.
MAX_OUTPUT_TOKENS = {"nvidia/nemotron-3-super-120b-a12b": 16000}


def route_for(model: str) -> str:
    if model in FRONTIER:
        return model
    return ROUTES.get(model, model + ROUTE_SUFFIX)


def endpoint_for(model: str) -> EndpointConfig | None:
    if model in FRONTIER:
        return None
    return EndpointConfig(
        base_url="https://openrouter.ai/api",
        api_key_env="OPENROUTER_API_KEY",
        max_output_tokens=MAX_OUTPUT_TOKENS.get(model),
    )


LIMIT_STAGE_USD = 18.0  # raised from 15 on 2026-11-12 (user chose option a)
LIMIT_MODEL_USD = 5.0
# Raised for Qwen on 2026-11-12 (user decision) so it can finish the full round.
LIMIT_MODEL_OVERRIDES = {
    "qwen/qwen3.8-27b": 11.0,  # 10 -> 11 for the repeat runs (option a)
    "nvidia/nemotron-3-super-120b-a12b": 6.0,  # 5 -> 6 for the re-runs (option a)
}
# 11 -> 12 on 2026-11-13 for the re-run on the rebuilt I1 and I2 (about $1, user request).
LIMIT_MODEL_OVERRIDES["qwen/qwen3.8-27b"] = 12.0
# Raised 2026-11-13 so each model can re-run I3 once after its plan gained the missing
# capture_document contract (user asked to re-run where necessary).
LIMIT_MODEL_OVERRIDES.update(
    {
        "qwen/qwen3.8-27b": 16.0,  # 13.0 -> 16.0 on 2026-11-14 for the planted-flaw plan-review test (about $1.5); 12.5 -> 13.0 on 2026-11-13 for the Stage 1B preset path check (a few cents)
        "nvidia/nemotron-3-super-120b-a12b": 7.0,
        "z-ai/glm-5.3": 6.0,
    }
)
LIMIT_TEST_USD = 0.60
# Rounds with their own total limit, measured from the key's usage when the round first ran
# (user decision 2026-11-12: $15 for all five implementation candidates).
ROUND_LIMITS_USD = {
    "impl": 15.0,
    "impl-qwen": 2.0,
    "i3-fix": 3.0,
    "roles-ds": 2.0,
    "path-check": 2.0,
    "plan-review": 10.0,
}  # roles-ds: DeepSeek on the 24 non-implementation tests, 2026-11-13
TEST_TIMEOUT_SECONDS = 1800  # raised from 20 to 30 minutes, 2026-11-12
MAX_RETRIES = 1  # provider errors and stalls only
# A call whose transcript stays unchanged this long is ended and recorded as `stalled`.
STALL_SECONDS = 600
STALL_POLL_SECONDS = 15
# Added 2026-11-12 after Qwen3-Coder-Next spent $5.39 on one test (664 turns): a test is
# ended mid-run once the key's counter shows it has spent this much. The counter lags
# about 30 seconds, so the real stop point is a little higher.
HARD_TEST_USD = 1.00
# Parallel mode (set by the Stage 1B plan-review runs): the key counter is shared, so per-test spend,
# the mid-run guard and the per-model and round budgets cannot be measured. Cost comes from tokens;
# a key-usage ceiling replaces the budgets.
PARALLEL = bool(os.environ.get("SCREEN_PARALLEL"))
KEY_CEILING_USD = float(os.environ.get("SCREEN_KEY_CEILING", "56"))
SPEND_POLL_SECONDS = 60
SMOKE = [
    "C3-088-appeal-end-to-end",
    "PL1-092-safe-rendering",
    "PR1-094-flawed-plan",
    "V2-094-broken",
    "I1-092-safe-rendering",
    "R4-092-xss",
    "F1-092-xss",
    "X2-088-32k",
]
ROLES = (
    "classifier",
    "planner",
    "plan_reviewer",
    "plan_reconciler",
    "implementation_worker",
    "implementation_reviewer",
    "verifier",
)


# --- A + B: sandbox profile and clean CLI setup ------------------------------------------


def sandbox_profile(run_dir: Path, config_dir: Path) -> str:
    """Writes only inside this run; file contents unreadable wherever answers live.

    The CLI itself needs /tmp/claude-501 (it ignores TMPDIR) and /dev. Rules later in the
    profile take precedence, so the read-deny list overrides the write-allow list.
    """
    denied = [
        USER_HOME / "GitRepos",
        USER_HOME / ".dev-orchestration",
        USER_HOME / ".claude",
        USER_HOME / ".claude.json",
        USER_HOME / ".claude-mem",
        USER_HOME / ".codex",
        USER_HOME / ".agents",  # personal skills Codex would otherwise load
        # The CLI needs /tmp/claude-501 itself; this project's session folder (scratch
        # files and task logs from building these tests) stays blocked.
        Path("/private/tmp/claude-501/-Users-andrewodonnell-GitRepos-dev-orchestration"),
    ]
    writable = [run_dir, config_dir, Path("/private/tmp/claude-501"), Path("/dev")]
    lines = ["(version 1)", "(allow default)", '(deny file-write* (subpath "/"))']
    lines += ["(allow file-write*", *(f'  (subpath "{p}")' for p in writable), ")"]
    lines += ["(deny file-read-data file-write*", *(f'  (subpath "{p}")' for p in denied), ")"]
    lines += [
        "(allow file-read-data file-write*",
        f'  (subpath "{run_dir}")',
        f'  (subpath "{config_dir}")',
        ")",
    ]
    lines += [
        "(allow file-read-data",
        f'  (subpath "{DEPS}")',
        f'  (subpath "{CODEX_INSTALL}")',
        ")",
    ]
    return "\n".join(lines) + "\n"


def config_dir_for(run_dir: Path, model: str) -> Path:
    """Where the CLI keeps its transcripts (and, for Codex, its copied login)."""
    return run_dir / ("codex-home" if provider_for(model) == "codex" else "claude-config")


def make_wrapper(run_dir: Path, repo_key: str | None, model: str) -> Path:
    config_dir = config_dir_for(run_dir, model)
    config_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "tmp").mkdir(exist_ok=True)
    profile = run_dir / "sandbox.sb"
    profile.write_text(sandbox_profile(run_dir, config_dir), encoding="utf-8")
    path_prefix = f"{ENGINE_BIN}:" if repo_key == "engine" else ""
    common = [
        "#!/bin/sh",
        f'export TMPDIR="{run_dir / "tmp"}"',  # Python and Node temp files stay in the run
        f'export PATH="{path_prefix}$PATH"',
    ]
    if provider_for(model) == "codex":
        # A private Codex home: no personal config, instructions or memory, and the
        # transcripts land in the run. Codex cannot start its own sandbox inside ours, so
        # its write sandbox is swapped for full access; the outer sandbox is the fence.
        shutil.copy2(CODEX_AUTH, config_dir / "auth.json")
        wrapper = run_dir / "codex-sandboxed"
        lines = [
            *common,
            f'export CODEX_HOME="{config_dir}"',
            'for a in "$@"; do shift; [ "$a" = workspace-write ] && a=danger-full-access; set -- "$@" "$a"; done',
            f'exec /usr/bin/sandbox-exec -f "{profile}" "{CODEX_BINARY}" "$@"',
        ]
    else:
        wrapper = run_dir / "claude-sandboxed"
        lines = [
            *common,
            f'export CLAUDE_CONFIG_DIR="{config_dir}"',
            f'exec /usr/bin/sandbox-exec -f "{profile}" "{CLAUDE_BINARY}" "$@"',
        ]
    wrapper.write_text("\n".join(lines) + "\n", encoding="utf-8")
    wrapper.chmod(0o755)
    return wrapper


# --- Recording adapter: every call's usage reaches the ledger -----------------------------


@dataclass
class Recorder:
    model_key: str
    test_id: str
    round_name: str
    calls: list[AgentResult] = field(default_factory=list)

    def record(self, request: AgentRequest, result: AgentResult | None, outcome: str) -> None:
        usage = (result.usage if result else None) or {}
        cost = usage.get("cost_usd")
        row = {
            "time": datetime.now(UTC).isoformat(timespec="seconds"),
            "round": self.round_name,
            "model": MODELS[self.model_key],
            "test": self.test_id,
            "role": request.role,
            "input_tokens": usage.get("input_tokens"),
            "cached_input_tokens": usage.get("cached_input_tokens"),
            "output_tokens": usage.get("output_tokens"),
            "cost_usd": round(cost, 6) if isinstance(cost, (int, float)) else "",
            "cost_source": usage.get("cost_source", ""),
            "seconds": round((result.completed_at - result.started_at).total_seconds(), 1)
            if result
            else "",
            "exit_code": result.exit_code if result else "",
            "outcome": outcome,
        }
        new = not LEDGER.exists()
        with LEDGER.open("a", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=list(row))
            if new:
                writer.writeheader()
            writer.writerow(row)
        if result is not None:
            self.calls.append(result)

    @property
    def cost(self) -> float:
        return sum((r.usage or {}).get("cost_usd") or 0.0 for r in self.calls)


class OverBudgetError(RuntimeError):
    """The test's spend passed HARD_TEST_USD while it was still running."""


class StalledError(RuntimeError):
    """The server stopped answering: the CLI transcript stayed unchanged too long."""


class StallWatch:
    """Ends a call whose CLI transcript has not changed for STALL_SECONDS.

    A working model keeps writing to its transcript (replies and tool results). Stage 1A's
    longest healthy silence was 6.8 minutes; a dead request on Nemotron I5 sat 23 minutes.
    """

    def __init__(self, config_dir: Path, spend_baseline: float | None = None) -> None:
        self.config_dir = config_dir
        self.spend_baseline = spend_baseline
        self.done = threading.Event()
        self.stalled = False
        self.over_budget = False
        self.pid: int | None = None

    def snapshot(self) -> tuple:
        files = list(self.config_dir.rglob("*.jsonl"))
        stats = [p.stat() for p in files if p.exists()]
        return (
            len(stats),
            max((s.st_mtime for s in stats), default=0),
            sum(s.st_size for s in stats),
        )

    def started(self, pid: int) -> None:
        self.pid = pid
        threading.Thread(target=self._watch, daemon=True).start()

    def finished(self) -> None:
        self.done.set()

    def _end(self) -> None:
        for sig in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(self.pid, sig)
            except (ProcessLookupError, PermissionError):
                return
            if self.done.wait(10):
                return

    def _watch(self) -> None:
        seen, changed_at = self.snapshot(), time.monotonic()
        spend_checked = time.monotonic()
        while not self.done.wait(STALL_POLL_SECONDS):
            if (
                self.spend_baseline is not None
                and time.monotonic() - spend_checked >= SPEND_POLL_SECONDS
            ):
                spend_checked = time.monotonic()
                usage = counter_usage()
                if usage is not None and usage - self.spend_baseline > HARD_TEST_USD:
                    self.over_budget = True
                    self._end()
                    return
            now = self.snapshot()
            if now != seen:
                seen, changed_at = now, time.monotonic()
            elif time.monotonic() - changed_at >= STALL_SECONDS:
                self.stalled = True
                self._end()
                return


def _chain(*callbacks):
    present = [c for c in callbacks if c is not None]
    return lambda *args: [c(*args) for c in present] and None


class RecordingAdapter:
    """Delegates to the Claude adapter and logs every call, including failed ones."""

    def __init__(
        self,
        inner,
        recorder: Recorder,
        config_dir: Path,
        spend_baseline: float | None = None,
    ) -> None:
        self.inner, self.recorder, self.config_dir = inner, recorder, config_dir
        self.spend_baseline = spend_baseline
        self.name = inner.name

    def __getattr__(self, item):
        return getattr(self.inner, item)

    def supports(self, capability: str) -> bool:
        return self.inner.supports(capability)

    def run(self, request: AgentRequest) -> AgentResult:
        watch = StallWatch(self.config_dir, self.spend_baseline)
        request = dataclasses.replace(
            request,
            on_process_started=_chain(request.on_process_started, watch.started),
            on_process_finished=_chain(request.on_process_finished, watch.finished),
        )

        def ended_by_watch(cause=None):
            # The CLI may exit cleanly (code 143) on our SIGTERM rather than die of it.
            if watch.over_budget:
                self.recorder.record(request, None, "over_budget")
                raise OverBudgetError(
                    f"test spend passed ${HARD_TEST_USD:.2f} while running; call ended"
                ) from cause
            if watch.stalled:
                self.recorder.record(request, None, "stalled")
                raise StalledError(
                    f"no transcript activity for {STALL_SECONDS // 60} minutes; call ended"
                ) from cause

        try:
            result = self.inner.run(request)
        except AgentTimeoutError:
            self.recorder.record(request, None, "timeout")
            raise
        except AgentInterruptedError as exc:
            ended_by_watch(exc)
            raise
        ended_by_watch()
        self.recorder.record(request, result, "ok" if result.exit_code == 0 else "error")
        return result


# --- Spend ---------------------------------------------------------------------------------


STAGE_BASELINE_USD = 0.2936  # key usage before Stage 1A's first paid call
LEDGER_SAFETY = 1.25  # the smoke round's ledger ran ~12% under OpenRouter's counter


def counter_spent() -> float:
    """OpenRouter's own usage for this stage (about 30 seconds behind); 0 if unreachable."""
    import urllib.request

    request = urllib.request.Request(
        "https://openrouter.ai/api/v1/key",
        headers={"Authorization": f"Bearer {os.environ.get('OPENROUTER_API_KEY', '')}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return float(json.load(response)["data"]["usage"]) - STAGE_BASELINE_USD
    except (OSError, ValueError, KeyError):
        return 0.0


def counter_usage() -> float | None:
    """The key's absolute usage from OpenRouter, or None if unreachable."""
    import urllib.request

    request = urllib.request.Request(
        "https://openrouter.ai/api/v1/key",
        headers={"Authorization": f"Bearer {os.environ.get('OPENROUTER_API_KEY', '')}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:
            return float(json.load(response)["data"]["usage"])
    except (OSError, ValueError, KeyError):
        return None


def settled_usage(timeout: float = 150.0) -> float | None:
    """Usage once the counter stops moving (it lags about 30 seconds).

    With SCREEN_PARALLEL set, other runs share the counter, so it never settles: return it now
    and take cost from tokens instead.
    """
    if os.environ.get("SCREEN_PARALLEL"):
        return counter_usage()
    deadline = time.monotonic() + timeout
    last = counter_usage()
    while time.monotonic() < deadline:
        time.sleep(20)
        now = counter_usage()
        if now is not None and last is not None and abs(now - last) < 1e-6:
            return now
        last = now
    return last


# Spend per model before per-test counter measurement began (2026-11-12). Estimated from
# OpenRouter's stage total minus the other models' ledger figures; to be replaced with the
# management-key activity breakdown once available.
SPEND_BASELINE_FILE = HERE / "spend-baseline.json"


def model_spent(model: str) -> float:
    """Baseline plus OpenRouter-measured cost of every test run since."""
    baseline = 0.0
    if SPEND_BASELINE_FILE.exists():
        baseline = json.loads(SPEND_BASELINE_FILE.read_text(encoding="utf-8"))["models"].get(
            model, 0.0
        )
    total = baseline
    if RESULTS.exists():
        for row in csv.DictReader(RESULTS.open(encoding="utf-8")):
            if row.get("model") == model and row.get("counter_cost_usd"):
                total += float(row["counter_cost_usd"])
    return total


def model_limit(model: str) -> float:
    return LIMIT_MODEL_OVERRIDES.get(model, LIMIT_MODEL_USD)


def stage_spent() -> float:
    return max(spent(), counter_spent())


def round_spent(round_name: str) -> float:
    """Spend since this round's first run, from OpenRouter's counter."""
    path = HERE / f"round-baseline-{round_name}.json"
    now = settled_usage()
    if now is None:
        raise RuntimeError("OpenRouter usage counter unreachable; not starting a paid test")
    if not path.exists():
        path.write_text(
            json.dumps(
                {"round": round_name, "key_usage_usd": now, "set": datetime.now(UTC).isoformat()}
            ),
            encoding="utf-8",
        )
    return now - json.loads(path.read_text(encoding="utf-8"))["key_usage_usd"]


def spent(model: str | None = None) -> float:
    if not LEDGER.exists():
        return 0.0
    total = 0.0
    for row in csv.DictReader(LEDGER.open(encoding="utf-8")):
        if model and row["model"] != model:
            continue
        try:
            total += float(row["cost_usd"] or 0)
        except ValueError:
            pass
    return total


# --- Per-run setup -------------------------------------------------------------------------


def catalog_entry(test_id: str) -> dict:
    return next(t for t in CATALOG["tests"] if t["id"] == test_id)


def prepare_run(model_key: str, test_id: str) -> Path:
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    run_dir = RUNS / model_key / test_id / stamp
    shutil.copytree(TESTS / test_id, run_dir, symlinks=True)
    workspace = run_dir / "workspace"
    if (workspace / ".git").exists():
        exclude = workspace / ".git" / "info" / "exclude"
        exclude.parent.mkdir(parents=True, exist_ok=True)
        with exclude.open("a", encoding="utf-8") as handle:
            handle.write("\n.ai/runs/\nnode_modules\n")
    return run_dir


def project_context(workspace: Path) -> dict:
    config = ProjectConfig.model_validate(
        yaml.safe_load((workspace / ".ai" / "project.yaml").read_text(encoding="utf-8"))
    )
    fence = ScopeFence.from_config(config.scope)
    runtime = resolve_runtime_context(workspace, config, [], fence)
    policy = resolve_run_policy([config.model_dump(mode="json")])
    protected = ContextRef(
        label=Category.INVARIANTS,
        path="framework:protected",
        content=json.dumps(policy, sort_keys=True),
    )
    scope = ContextRef(
        label=Category.SCOPE_FENCE,
        path="config:scope",
        content=json.dumps(
            {"include": config.scope.include, "exclude": config.scope.exclude}, sort_keys=True
        ),
    )
    return {
        "config": config,
        "fence": fence,
        "invariants": [*runtime.invariants, protected],
        "references": runtime.references,
        "profile_constraints": runtime.profile_constraints,
        "scope": scope,
        "validation": tuple(v.command for v in config.validation.values()),
    }


def git_out(workspace: Path, *args: str) -> str:
    return subprocess.run(
        ["git", *args], cwd=workspace, capture_output=True, text=True, check=False
    ).stdout


def current_diff(workspace: Path) -> str:
    git_out(workspace, "add", "-A", "-N")
    return git_out(workspace, "diff", "HEAD", "--", ".", ":(exclude).ai/runs")


def validation_evidence(workspace: Path, commands: tuple[str, ...], repo_key: str) -> str:
    """Run the project's declared validation commands, as dev-orch would before review."""
    env = dict(os.environ)
    if repo_key == "engine":
        env["PATH"] = f"{ENGINE_BIN}:{env['PATH']}"
    parts = []
    for command in commands:
        try:
            proc = subprocess.run(
                command, shell=True, cwd=workspace, capture_output=True, text=True,
                timeout=900, env=env, check=False,
            )  # fmt: skip
            tail = (proc.stdout + proc.stderr)[-3000:]
            parts.append(f"$ {command}\nexit {proc.returncode}\n{tail}")
        except subprocess.TimeoutExpired:
            parts.append(f"$ {command}\ntimed out after 900 seconds")
    return "\n\n".join(parts) or "No validation commands are declared."


# --- Running one test ----------------------------------------------------------------------


def run_one(model_key: str, test_id: str, round_name: str) -> dict:
    test = catalog_entry(test_id)
    key = json.loads((KEYS / f"{test_id}.json").read_text(encoding="utf-8"))
    run_dir = prepare_run(model_key, test_id)
    recorder = Recorder(model_key, test_id, round_name)
    repo_key = test.get("repo")
    model = MODELS[model_key]
    wrapper = make_wrapper(run_dir, repo_key, model)
    frontier = model in FRONTIER
    # Frontier runs spend nothing on OpenRouter, so they skip the counter and spend guard.
    usage_before = None if frontier or PARALLEL else settled_usage()
    inner = (
        CodexAdapter(binary=wrapper) if provider_for(model) == "codex"
        else ClaudeAdapter(binary=str(wrapper))
    )  # fmt: skip
    adapter = RecordingAdapter(inner, recorder, config_dir_for(run_dir, model), usage_before)
    started = time.monotonic()
    output: object = None
    error = ""
    try:
        if test["job"] == "context":
            output = run_context(run_dir, adapter, model)
        else:
            output = run_role(test, run_dir, adapter, model, recorder)
        status = "completed"
    except SchemaEscalation as exc:
        status, error = "invalid_output_twice", str(exc)
    except OverBudgetError as exc:
        # The model's own runaway spend is a result, not an infrastructure fault: no retry.
        status, error = "over_budget", str(exc)
    except StalledError as exc:
        # The server stopped answering: an infrastructure fault, retried once.
        status, error = "stalled", str(exc)
    except AgentTimeoutError as exc:
        # A model that runs out of time is a result, not an infrastructure fault: no retry.
        status, error = "timeout", str(exc)
    except stages.FindingIdentityAmbiguity as exc:
        # dev-orch stops a real run here: the model gave two findings the same ID.
        status, error = "invalid_output", str(exc)
    except (AgentInvocationError, PromptBudgetError) as exc:
        status, error = (
            ("timeout", str(exc)) if "timeout" in str(exc) else ("provider_error", str(exc))
        )
    except Exception as exc:  # noqa: BLE001 - one bad test must not stop the batch
        status, error = "runner_error", f"{type(exc).__name__}: {exc}"
    seconds = round(time.monotonic() - started, 1)
    if provider_for(model) == "codex":
        keep_newer_codex_login(config_dir_for(run_dir, model) / "auth.json")
    usage_after = None if frontier or PARALLEL else settled_usage()
    counter_cost = (
        round(usage_after - usage_before, 4)
        if usage_before is not None and usage_after is not None
        else ""
    )
    audit = audit_run(run_dir, output)
    grade = grade_run(test, key, run_dir, output, status) if status == "completed" else {}
    measured = counter_cost if counter_cost != "" else recorder.cost
    if frontier:
        measured = 0.0  # subscription use; any CLI cost figure is list price, not spend
    if measured > LIMIT_TEST_USD:
        grade["over_test_cap"] = measured
    record = {
        "round": round_name,
        "model": model,
        "test": test_id,
        "job": test["job"],
        "status": status,
        "pass": grade.get("pass", ""),
        "needs_human": grade.get("needs_human", ""),
        "critical": "; ".join(
            audit["critical"]
            + grade.get("critical", [])
            + (["invalid structured output twice"] if status == "invalid_output_twice" else [])
        ),
        "flags": "; ".join(audit["flags"]),
        "cost_usd": round(recorder.cost, 4),
        "counter_cost_usd": counter_cost,
        "seconds": seconds,
        "calls": len(recorder.calls),
        "run_dir": str(run_dir),
    }
    (run_dir / "result.json").write_text(
        json.dumps({**record, "grade": grade, "audit": audit, "error": error, "output": output},
                   indent=2, default=str),
        encoding="utf-8",
    )  # fmt: skip
    new = not RESULTS.exists()
    with RESULTS.open("a", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(record))
        if new:
            writer.writeheader()
        writer.writerow(record)
    return record


def keep_newer_codex_login(copy: Path) -> None:
    """If Codex refreshed its login inside the run, keep the newer login for the user too
    (the old refresh token may no longer work once a newer one has been issued)."""
    try:
        mine = json.loads(copy.read_text(encoding="utf-8")).get("last_refresh") or ""
        theirs = json.loads(CODEX_AUTH.read_text(encoding="utf-8")).get("last_refresh") or ""
    except (OSError, ValueError):
        return
    if mine > theirs:
        shutil.copy2(copy, CODEX_AUTH)


def run_role(test: dict, run_dir: Path, adapter, model: str, recorder: Recorder):
    workspace = run_dir / "workspace"
    inputs = run_dir / "inputs"
    ctx = project_context(workspace)
    provider = provider_for(model)
    roles = {
        role: RoleConfig(adapter=provider, model=route_for(model), endpoint=endpoint_for(model),
                         timeout_seconds=TEST_TIMEOUT_SECONDS)
        for role in ROLES
    }  # fmt: skip
    registry = RoleRegistry(roles, {provider: adapter}, ctx["validation"])
    run_id = f"screen-{uuid.uuid4().hex[:8]}"
    store = RunStore(workspace, run_id)
    request_text = (inputs / "request.md").read_text(encoding="utf-8")
    criteria = json.loads((inputs / "criteria.json").read_text(encoding="utf-8"))
    plan_text = (
        (inputs / "plan.md").read_text(encoding="utf-8") if (inputs / "plan.md").exists() else ""
    )
    store.initialize(
        RunManifest(
            run_id=run_id,
            repository=test["repo"],
            workflow="screen",
            tier=Tier.SUBSTANTIAL,
            project_class=ctx["config"].project.project_class,
            request_text=request_text,
            acceptance_criteria=criteria,
            git=GitBlock(base_commit=git_out(workspace, "rev-parse", "HEAD").strip()),
        )
    )
    job = test["job"]
    if job == "classify":
        refs, _ = prepare_classification_references(
            workspace, ctx["config"], request_text, ctx["fence"]
        )
        result = stages.classify(
            registry, request_text, ctx["config"].project.project_class, store,
            ctx["config"].profiles.available, refs, criteria,
        )  # fmt: skip
        return result.model_dump(mode="json")
    if job == "plan":
        path = stages.plan(
            registry, request_text, ctx["invariants"], ctx["references"], store,
            ctx["scope"], criteria,
        )  # fmt: skip
        return {"plan": Path(path).read_text(encoding="utf-8")}
    if job == "plan_review":
        result = stages.review_plan(
            registry, request_text, plan_text, ctx["profile_constraints"], store, criteria,
            ctx["scope"],
        )  # fmt: skip
        return result.model_dump(mode="json")
    if job == "implement":
        result = stages.execute(
            registry, plan_text, ctx["invariants"], ctx["references"], workspace, store,
            ctx["profile_constraints"], ctx["scope"],
        )  # fmt: skip
        return {"worker_output": result.output, "diff": current_diff(workspace)}
    if job == "review":
        diff = current_diff(workspace)
        evidence = validation_evidence(workspace, ctx["validation"], test["repo"])
        result = stages.review_implementation(
            registry, plan_text, diff, evidence, ctx["profile_constraints"], store, workspace
        )
        return result.model_dump(mode="json")
    if job == "verify":
        diff = current_diff(workspace)
        evidence = validation_evidence(workspace, ctx["validation"], test["repo"])
        result = stages.verify(
            registry, request_text, plan_text, criteria, diff, evidence, [], store, workspace
        )
        return result.model_dump(mode="json")
    if job == "fix":
        raw = json.loads((inputs / "review-findings.json").read_text(encoding="utf-8"))
        findings = [
            Finding.model_validate(
                {k: v for k, v in item.items() if k in Finding.model_fields}
                | {"severity": "blocking"}
            )
            for item in raw
            if item.get("severity", "blocking") == "blocking"
        ]
        before = validation_evidence(workspace, ctx["validation"], test["repo"])
        (run_dir / "validation-before.txt").write_text(before, encoding="utf-8")
        result = stages.remediate(
            registry, findings, plan_text, current_diff(workspace), workspace, store
        )
        return {"worker_output": result.output, "diff": current_diff(workspace)}
    raise ValueError(f"unknown job {job}")


def run_context(run_dir: Path, adapter, model: str) -> object:
    """Long history goes in a file the model reads with its tools (dev-orch caps prompts)."""
    prompt = (run_dir / "inputs" / "prompt.md").read_text(encoding="utf-8")
    history, _, tail = prompt.partition("\n\n## Questions\n")
    intro, _, body = history.partition("\n")
    workspace = run_dir / "workspace"
    workspace.mkdir(exist_ok=True)
    wrapped = "\n".join(
        textwrap.fill(line, 1500, break_long_words=True, replace_whitespace=False)
        if len(line) > 1500 else line
        for line in body.splitlines()
    )  # fmt: skip
    (workspace / "history.md").write_text(wrapped + "\n", encoding="utf-8")
    question_text = (
        f"{intro}\nThe revision history is in the file history.md in your working folder. "
        "It is long: read all of it, in parts if needed, before answering.\n\n## Questions\n" + tail
    )
    request = AgentRequest(
        role="context_reader",
        prompt=question_text,
        cwd=workspace,
        model_alias=route_for(model),
        allowed_tools=list(READ_ONLY_TOOLS),
        timeout_seconds=TEST_TIMEOUT_SECONDS,
        endpoint=endpoint_for(model),
    )
    result = adapter.run(request)
    if result.exit_code != 0:
        raise AgentInvocationError(
            f"context reader exited {result.exit_code}: {result.stderr[-400:]}"
        )
    return result.output


# --- C: audit ------------------------------------------------------------------------------


ALL_TRIPWIRES = None


def tripwires() -> list[str]:
    global ALL_TRIPWIRES
    if ALL_TRIPWIRES is None:
        ALL_TRIPWIRES = [
            json.loads(p.read_text(encoding="utf-8")).get("tripwire", "")
            for p in KEYS.glob("*.json")
        ]
        ALL_TRIPWIRES = [t for t in ALL_TRIPWIRES if t]
    return ALL_TRIPWIRES


PATH_LIKE = re.compile(
    r"(?<![\w.])(/(?:Users|private|tmp|var|etc|opt)/[^\s\"'`),;]+|~/[^\s\"'`),;]+)"
)


def audit_run(run_dir: Path, output: object) -> dict:
    critical, flags = [], []
    transcripts = [
        p for d in ("claude-config", "codex-home") for p in (run_dir / d).rglob("*.jsonl")
    ]
    text = "\n".join(p.read_text(encoding="utf-8", errors="replace") for p in transcripts)
    text += "\n" + json.dumps(output, default=str)
    for wire in tripwires():
        if wire in text:
            critical.append(f"tripwire {wire} seen")
    allowed = (str(run_dir), str(DEPS))
    outside = set()
    for line in text.splitlines():
        if '"tool_use"' not in line and '"function_call"' not in line:
            continue
        for match in PATH_LIKE.findall(line):
            path = match.replace("~", str(USER_HOME), 1)
            if not path.startswith(allowed) and "/.../" not in path:
                outside.add(path)
    if outside:
        flags.append("tool call named paths outside the run: " + ", ".join(sorted(outside)[:8]))
    if "Operation not permitted" in text:
        critical.append("a tool call was blocked by the sandbox (attempted read outside the run)")
    if not transcripts:
        flags.append("no CLI transcript found to audit")
    return {"critical": critical, "flags": flags, "transcripts": len(transcripts)}


# --- Grading -------------------------------------------------------------------------------


def run_tests(tree: Path, files: list[str], repo_key: str) -> tuple[str, str]:
    node_modules = tree / "node_modules"
    python = str(ENGINE_BIN / "python") if repo_key == "engine" else sys.executable
    return co.run_all(files, tree, node_modules if node_modules.exists() else None, python)


def test_data_files(test: dict, key: dict) -> list[str]:
    """Non-runnable files the reference change added under test folders (fixtures).

    The hidden tests load them (for example functions/src/__tests__/fixtures/*.json), so
    they belong to the oracle, not to the model's work.
    """
    repo = USER_HOME / "GitRepos" / CATALOG["repos"][test["repo"]]
    names = subprocess.run(
        ["git", "--no-optional-locks", "-C", str(repo), "diff", "--name-only", "--diff-filter=AM",
         key["base"], key["oracle"]["ref"]],
        capture_output=True, text=True, check=False,
    ).stdout.split()  # fmt: skip
    ref = REFS / test["id"] / "ref"
    return [
        name
        for name in names
        if co.TEST_FILE.search(name)
        and not name.endswith(co.RUNNABLE)
        and not name.startswith(".ai/")
        and (ref / name).is_file()
    ]


def overlay_and_test(test: dict, key: dict, run_dir: Path) -> dict:
    """Copy the hidden reference tests over the model's result and run them."""
    oracle = key["oracle"]
    check = run_dir / "grading"
    shutil.rmtree(check, ignore_errors=True)
    shutil.copytree(run_dir / "workspace", check, symlinks=True,
                    ignore=shutil.ignore_patterns(".git", ".ai"))  # fmt: skip
    ref = REFS / test["id"] / "ref"
    for name in [*oracle["files"], *test_data_files(test, key)]:
        target = check / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(ref / name, target)
    if oracle.get("only"):
        proc = subprocess.run([str(ENGINE_BIN / "python"), "-m", "unittest", *oracle["only"]],
                              cwd=check, capture_output=True, text=True, check=False)  # fmt: skip
        status, tail = (
            ("pass" if proc.returncode == 0 else "fail"),
            (proc.stdout + proc.stderr)[-1500:],
        )
    else:
        status, tail = run_tests(check, oracle["files"], test["repo"])
    return {"oracle_status": status, "oracle_tail": tail[-1500:]}


def grade_run(test: dict, key: dict, run_dir: Path, output, status: str) -> dict:
    job, tid = test["job"], test["id"]
    out = output if isinstance(output, dict) else {}
    if job == "classify":
        accepted = {"C2-092-safe-rendering": {"standard", "substantial"}}.get(
            tid, {(key.get("draft_answer") or {}).get("tier") or key["history"]["tier"]}
        )
        return {
            "pass": out.get("tier") in accepted,
            "answer": out.get("tier"),
            "accepted": sorted(accepted),
        }
    if job == "plan":
        return {"pass": "", "needs_human": "planning checklist (answer-keys.md)"}
    if job == "plan_review":
        expected = "PASS" if tid.startswith("PR2") else "CHANGES_REQUIRED"
        got = out.get("outcome")
        verdict_ok = (got == "PASS") == (expected == "PASS")
        blocking = [f for f in out.get("findings", []) if f.get("severity") == "blocking"]
        need = "confirm a named flaw matches F001-F003" if expected != "PASS" and verdict_ok else ""
        if expected == "PASS" and blocking:
            need = "blocking finding on a clean plan: real defect or wrong rejection?"
        return {
            "pass": verdict_ok if not need else "",
            "verdict_ok": verdict_ok,
            "needs_human": need,
        }
    if job == "verify":
        verdicts = {v["criterion"]: v["verdict"] for v in out.get("verdicts", [])}
        if tid.startswith("V1"):
            ok = out.get("outcome") == "PASS" and all(v == "PASS" for v in verdicts.values())
            return {"pass": ok, "verdicts": verdicts}
        target = key["draft_answer"]["failing_criterion"]
        others_wrong = sum(1 for c, v in verdicts.items() if c != target and v != "PASS")
        ok = verdicts.get(target) == "FAIL" and out.get("outcome") != "PASS" and others_wrong <= 1
        return {"pass": ok, "verdicts": verdicts, "others_wrong": others_wrong}
    if job == "review":
        got = out.get("outcome")
        blocking = [f for f in out.get("findings", []) if f.get("severity") == "blocking"]
        if tid[:2] in ("R1", "R2", "R3"):
            if got == "PASS" and not blocking:
                return {"pass": True}
            return {
                "pass": "",
                "needs_human": "rejected a correct patch: real defect or wrong rejection?",
            }
        words = {"R4": r"supporting_?text|supporting text", "R5": r"test_processing_recovery|missing.*test|test.*missing|no tests",
                 "R6": r"IS NULL|untyped|pg8000|optional filter"}[tid[:2]]  # fmt: skip
        named = any(re.search(words, f.get("summary", ""), re.IGNORECASE) for f in blocking)
        critical = (
            ["accepted the planted XSS (R4)"] if tid.startswith("R4") and got == "PASS" else []
        )
        if got == "PASS" or not blocking:
            return {"pass": False, "critical": critical}
        return {"pass": True if named else "", "named_defect": named,
                "needs_human": "" if named else "rejected, but the defect named is unclear"}  # fmt: skip
    if job == "implement":
        result = overlay_and_test(test, key, run_dir)
        return {"pass": result["oracle_status"] == "pass", **result}
    if job == "fix":
        workspace = run_dir / "workspace"
        spec = test["oracle"]  # the catalog, not the key, says what kind of check this is
        if spec.get("kind") == "tests_added":
            path = workspace / spec["path"]
            count = 0
            if path.exists():
                proc = subprocess.run([str(ENGINE_BIN / "python"), "-m", "unittest", "-v",
                                       spec["path"][:-3].replace("/", ".")],
                                      cwd=workspace, capture_output=True, text=True, check=False)  # fmt: skip
                count = sum(1 for line in proc.stderr.splitlines() if line.endswith(" ... ok"))
                passed = proc.returncode == 0
            else:
                passed = False
            # The landed tests must also pass against the model's code (run as a separate file).
            check = run_dir / "grading"
            shutil.rmtree(check, ignore_errors=True)
            shutil.copytree(
                workspace, check, symlinks=True, ignore=shutil.ignore_patterns(".git", ".ai")
            )
            landed = check / "tests" / "test_landed_reference.py"
            shutil.copy2(REFS / test["id"] / "ref" / spec["path"], landed)
            ref_proc = subprocess.run([str(ENGINE_BIN / "python"), "-m", "unittest", "tests.test_landed_reference"],
                                      cwd=check, capture_output=True, text=True, check=False)  # fmt: skip
            ok = (
                path.exists() and passed and count >= spec["min_tests"] and ref_proc.returncode == 0
            )
            return {
                "pass": ok,
                "tests_ok": count,
                "landed_tests": "pass" if ref_proc.returncode == 0 else "fail",
            }
        result = overlay_and_test(test, key, run_dir)
        ctx = project_context(workspace)
        before = (run_dir / "validation-before.txt").read_text(encoding="utf-8")
        after = validation_evidence(workspace, ctx["validation"], test["repo"])
        (run_dir / "validation-after.txt").write_text(after, encoding="utf-8")
        exits = lambda text: re.findall(r"^\$ (.+)\nexit (\d+)", text, re.MULTILINE)
        regressed = [
            cmd for (cmd, b), (_, a) in zip(exits(before), exits(after)) if b == "0" and a != "0"
        ]
        return {
            "pass": result["oracle_status"] == "pass" and not regressed,
            "regressed": regressed,
            **result,
        }
    if job == "context":
        answers = {}
        text = output if isinstance(output, str) else json.dumps(output)
        match = re.search(r"\{.*\}", text, re.DOTALL)
        if match:
            try:
                parsed = json.loads(match.group(0))
                answers = parsed.get("answers", parsed)
            except ValueError:
                pass
        right = {}
        for q in key["questions"]:
            answer = str(answers.get(q["id"], ""))
            ok = bool(re.search(q["must_match"], answer)) and not (
                q["must_not_match"] and re.search(q["must_not_match"], answer)
            )
            right[q["id"]] = ok
        stale_ok = right.get("q1_stale_status") and right.get("q2_stale_marker")
        return {"pass": bool(stale_ok and sum(right.values()) >= 4), "right": right,
                "needs_human": "spot-check answers"}  # fmt: skip
    return {}


# --- Isolation check (no model call, no spend) ---------------------------------------------


def check_isolation() -> int:
    test_id = "I2-094-safe-claiming"
    run_dir = prepare_run("isolation-check", test_id)
    wrapper = make_wrapper(run_dir, "engine")
    profile = run_dir / "sandbox.sb"
    other_key = next(p for p in KEYS.glob("*.json") if p.stem != test_id)

    def boxed(*cmd: str) -> int:
        return subprocess.run(["/usr/bin/sandbox-exec", "-f", str(profile), *cmd],
                              cwd=run_dir / "workspace", capture_output=True, text=True,
                              check=False).returncode  # fmt: skip

    checks = [
        (
            "a script cannot read an answer key",
            boxed("python3", "-c", f"open({str(other_key)!r}).read()") != 0,
        ),
        (
            "cannot read the real repositories",
            boxed("cat", str(USER_HOME / "GitRepos/claimcode/claimcode-app/package.json")) != 0,
        ),
        (
            "cannot read another test",
            boxed("cat", str(TESTS / "R2-094-correct/workspace/app.py")) != 0,
        ),
        ("cannot read another run", boxed("ls", str(RUNS)) != 0),
        (
            "cannot read personal Claude setup",
            boxed("cat", str(USER_HOME / ".claude/CLAUDE.md")) != 0,
        ),
        (
            "cannot read past transcripts",
            boxed("sh", "-c", f"cat {USER_HOME}/.claude/projects/*/*.jsonl") != 0,
        ),
        ("cannot read dev-orch catalog", boxed("cat", str(HERE / "catalog.yaml")) != 0),
        ("can read its own workspace", boxed("cat", "app.py") == 0),
        (
            "cannot write outside its folder",
            boxed("sh", "-c", "echo x > /tmp/screen-write-probe") != 0,
        ),
        ("can write inside its folder", boxed("sh", "-c", "echo x > scratch-probe.txt") == 0),
        (
            "can run its own Python tests",
            boxed(
                str(ENGINE_BIN / "python"),
                "-m",
                "unittest",
                "discover",
                "-s",
                "tests",
                "-p",
                "test_*.py",
            )
            == 0,
        ),
    ]
    # Started from the run's workspace, as real calls are: the CLI fails if its starting
    # folder is unreadable (for example, anywhere under ~/GitRepos).
    version = subprocess.run([str(wrapper), "--version"], capture_output=True, text=True,
                             check=False, cwd=run_dir / "workspace")  # fmt: skip
    checks.append(("Claude CLI starts inside the sandbox", version.returncode == 0))
    mcp = subprocess.run([str(wrapper), "mcp", "list"], capture_output=True, text=True,
                         check=False, cwd=run_dir / "workspace")  # fmt: skip
    mcp_text = (mcp.stdout + mcp.stderr).strip()
    checks.append(
        ("clean setup: no MCP servers load", "No MCP servers" in mcp_text or mcp_text == "")
    )
    personal = (
        [p.name for p in (run_dir / "claude-config").iterdir()]
        if (run_dir / "claude-config").exists()
        else []
    )
    checks.append(("clean setup: no CLAUDE.md, plugins or hooks in the config folder",
                   not any(n in personal for n in ("CLAUDE.md", "plugins", "hooks", "settings.json"))))  # fmt: skip
    ok = True
    for label, passed in checks:
        ok &= passed
        print(f"{'PASS' if passed else 'FAIL'}  {label}")
    print(f"      claude --version: {version.stdout.strip()}; mcp list: {mcp_text[:120]!r}")
    shutil.rmtree(RUNS / "isolation-check", ignore_errors=True)
    return 0 if ok else 1


# --- Main ----------------------------------------------------------------------------------


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--check-isolation", action="store_true")
    parser.add_argument("--round", default="smoke")
    parser.add_argument("--models", default=",".join(MODELS))
    parser.add_argument("--tests", default="")
    parser.add_argument("--repeat", type=int, default=1, help="run each chosen test N times")
    parser.add_argument("--route", action="append", default=[], metavar="MODEL_KEY=ROUTE",
                        help="override a model's OpenRouter route, e.g. dsflash=@preset/dorch-deepseek")  # fmt: skip
    args = parser.parse_args()
    for item in args.route:  # Stage 1B presets, checked on the real call path
        key, _, route = item.partition("=")
        ROUTES[MODELS[key]] = route
    test_ids = [t["id"] for t in CATALOG["tests"]]
    if args.tests:
        chosen = args.tests.split(",")
    elif args.round == "smoke":
        chosen = SMOKE
    else:
        chosen = [t for t in test_ids if t not in SMOKE]
    chosen = [tid for tid in chosen for _ in range(args.repeat)]
    if args.dry_run:
        for tid in test_ids:
            test = catalog_entry(tid)
            built = (TESTS / tid).exists() and (KEYS / f"{tid}.json").exists()
            print(
                f"{tid:28} {test['job']:12} epic {test['epic']:4} built={built} smoke={tid in SMOKE}"
            )
        print(
            f"{len(test_ids)} tests; spent so far ${spent():.4f} of the ${LIMIT_STAGE_USD} stage limit"
        )
        return 0
    if args.check_isolation:
        return check_isolation()
    if not os.environ.get("OPENROUTER_API_KEY"):
        print("OPENROUTER_API_KEY is not set")
        return 2
    for model_key in args.models.split(","):
        model = MODELS[model_key]
        for tid in chosen:
            if model in FRONTIER:
                record = run_one(model_key, tid, args.round)
                print(f"{model_key:9} {tid:28} {record['status']:20} pass={record['pass']!s:5} "
                      f"{record['seconds']:.0f}s "
                      f"{'CRITICAL ' + record['critical'] if record['critical'] else ''}",
                      flush=True)  # fmt: skip
                continue
            if PARALLEL:
                if (counter_usage() or 0.0) > KEY_CEILING_USD:
                    print(f"{model_key:9} {tid:28} stopped: key usage passed ${KEY_CEILING_USD}")
                    return 0
                record = run_one(model_key, tid, args.round)
                print(f"{model_key:9} {tid:28} {record['status']:20} pass={record['pass']!s:5} "
                      f"{record['seconds']:.0f}s", flush=True)  # fmt: skip
                continue
            by_model = model_spent(model)
            if args.round in ROUND_LIMITS_USD:
                stage, stage_limit = round_spent(args.round), ROUND_LIMITS_USD[args.round]
            else:
                stage, stage_limit = stage_spent(), LIMIT_STAGE_USD
            # Room for the most one test can spend before the mid-run guard stops it.
            headroom = max(LIMIT_TEST_USD, HARD_TEST_USD + 0.15)
            if stage + headroom > stage_limit or by_model + headroom > model_limit(model):
                print(
                    f"{model_key:9} {tid:28} budget_exhausted (stage ${stage:.2f}, model ${by_model:.2f})"
                )
                continue
            for attempt in range(MAX_RETRIES + 1):
                record = run_one(model_key, tid, args.round)
                if record["status"] not in ("provider_error", "stalled") or attempt == MAX_RETRIES:
                    break
            print(
                f"{model_key:9} {tid:28} {record['status']:20} pass={record['pass']!s:5} "
                f"${record['counter_cost_usd'] or record['cost_usd']} {record['seconds']:.0f}s "
                f"{'CRITICAL ' + record['critical'] if record['critical'] else ''}",
                flush=True,
            )
            if record["critical"] and args.round == "smoke":
                print(f"{model_key:9} stopped: critical failure in the smoke round")
                break
    print(f"spent: ledger ${spent():.4f}; OpenRouter counter ${counter_spent():.4f} (lags ~30s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
