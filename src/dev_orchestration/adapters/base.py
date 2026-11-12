"""Provider-neutral agent interface.

Workflow code invokes roles through this protocol and never sees provider
command syntax. Adding a provider means adding an adapter, nothing else.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, runtime_checkable

from dev_orchestration.context.assembler import PROMPT_BUDGET_BYTES, PromptBudgetError
from dev_orchestration.context.packet import ContextPacket

if TYPE_CHECKING:
    from dev_orchestration.adapters.usage import UsageObservation
    from dev_orchestration.config.models import EndpointConfig


@dataclass(frozen=True)
class AgentRequest:
    role: str
    prompt: str
    cwd: Path
    model_alias: str | None = None
    reasoning: str | None = None
    allowed_tools: list[str] | None = None
    expected_schema: Path | None = None
    timeout_seconds: int | None = None
    context: ContextPacket | None = None
    on_process_started: Callable[[int], None] | None = None
    on_process_finished: Callable[[], None] | None = None
    # A role that may edit its worktree. Adapters that need an explicit grant
    # (the Claude CLI in headless mode) use this plus the project's declared
    # validation commands, and nothing broader.
    write_access: bool = False
    validation_commands: tuple[str, ...] = ()
    endpoint: EndpointConfig | None = None


class EndpointKeyMissingError(RuntimeError):
    """A role routes to a custom endpoint but its key variable is unset or empty."""

    def __init__(self, role: str, variable: str) -> None:
        super().__init__(
            f"role {role!r} routes to a custom endpoint but environment variable "
            f"{variable!r} is not set; refusing to fall back to the provider's own service"
        )
        self.role = role
        self.variable = variable


class AgentTimeoutError(RuntimeError):
    """A provider stage exceeded its configured time budget."""

    def __init__(self, role: str, timeout_seconds: int, provider: str) -> None:
        super().__init__(
            f"role {role!r} exceeded its {timeout_seconds}-second timeout "
            f"while running provider {provider!r}"
        )
        self.role = role
        self.timeout_seconds = timeout_seconds
        self.provider = provider


class AgentInterruptedError(RuntimeError):
    """The provider process was terminated by an operating-system signal."""

    def __init__(self, role: str, provider: str, signal_number: int) -> None:
        super().__init__(f"role {role!r} provider {provider!r} exited on signal {signal_number}")
        self.role = role
        self.provider = provider
        self.signal_number = signal_number


@dataclass(frozen=True)
class AgentResult:
    provider: str
    model: str | None
    exit_code: int
    output: dict | str
    started_at: datetime
    completed_at: datetime
    usage: dict | None = None
    stderr: str = ""
    diagnostic: dict | None = None


def agent_result_record(result: AgentResult) -> dict:
    """Return the durable, provider-neutral representation of one result."""
    return {
        "provider": result.provider,
        "model": result.model,
        "exit_code": result.exit_code,
        "output": result.output,
        "stderr": result.stderr,
        "started_at": result.started_at.isoformat(),
        "completed_at": result.completed_at.isoformat(),
        "usage": result.usage,
        "diagnostic": result.diagnostic,
    }


def provider_failure_reason(role: str, result: AgentResult, *, attempt: int | None = None) -> str:
    """Describe a failed provider call, retaining the provider's diagnosis."""
    retry = f" on attempt {attempt}" if attempt is not None else ""
    stderr = result.stderr.strip() or "(no stderr)"
    return (
        f"{role} provider {result.provider!r} exited with {result.exit_code}{retry}; "
        f"stderr: {stderr}"
    )


@dataclass(frozen=True)
class AdapterStatus:
    name: str
    available: bool
    version: str | None = None
    path: str | None = None
    detail: str = ""
    capabilities: dict[str, bool] = field(default_factory=dict)


def compose_prompt(request: AgentRequest) -> str:
    """Frame the task with its provenance-labelled context."""
    rendered = request.context.render() if request.context is not None else ""
    prompt = request.prompt if not rendered else f"{rendered}\n---\n\n{request.prompt}"
    if len(prompt.encode("utf-8")) > PROMPT_BUDGET_BYTES:
        raise PromptBudgetError(
            f"final provider prompt is {len(prompt.encode('utf-8'))} bytes, over the "
            f"{PROMPT_BUDGET_BYTES}-byte budget"
        )
    return prompt


@runtime_checkable
class AgentAdapter(Protocol):
    def healthcheck(self) -> AdapterStatus: ...
    def run(self, request: AgentRequest) -> AgentResult: ...
    def supports(self, capability: str) -> bool: ...
    def observe_usage(self) -> UsageObservation: ...


class FakeAdapter:
    """Test double. Integration tests drive the engine through this.

    It records requests and returns canned output, so it can never write to a
    workspace; declaring `read_only_review` is therefore accurate, not a
    courtesy. `capabilities` is overridable so a test can build a double that
    *lacks* a capability and assert the caller fails closed.
    """

    def __init__(
        self,
        responses: list[dict | str] | None = None,
        capabilities: set[str] | None = None,
    ) -> None:
        self._responses = list(responses or [{}])
        self.requests: list[AgentRequest] = []
        self._capabilities = (
            {"exec", "read_only_review"} if capabilities is None else set(capabilities)
        )

    def healthcheck(self) -> AdapterStatus:
        return AdapterStatus(name="fake", available=True, version="0", detail="test double")

    def run(self, request: AgentRequest) -> AgentResult:
        self.requests.append(request)
        payload = self._responses.pop(0) if self._responses else {}
        now = datetime.now(UTC)
        return AgentResult(
            provider="fake",
            model=request.model_alias,
            exit_code=0,
            output=payload,
            started_at=now,
            completed_at=now,
        )

    def supports(self, capability: str) -> bool:
        return capability in self._capabilities

    def observe_usage(self) -> UsageObservation:
        from dev_orchestration.adapters.usage import UsageObservation

        return UsageObservation(provider="fake")
