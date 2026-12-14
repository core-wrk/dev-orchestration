"""Logical roles resolve to a provider adapter plus a model alias here.

Nowhere else in the codebase should a model name appear.
"""

import os
from collections.abc import Mapping
from enum import StrEnum
from pathlib import Path

from dev_orchestration.adapters.antigravity import AntigravityAdapter
from dev_orchestration.adapters.base import AgentAdapter, AgentRequest
from dev_orchestration.adapters.claude import READ_ONLY_TOOLS, ClaudeAdapter
from dev_orchestration.adapters.codex import CodexAdapter, discover_codex
from dev_orchestration.config.models import EndpointConfig, GlobalConfig, ProjectConfig, RoleConfig

# Only the implementation worker may edit the worktree. Both adapters must
# enforce this boundary for every other role, regardless of its prompt.
READ_ONLY_ROLES = frozenset(
    {
        "classifier",
        "planner",
        "plan_reviewer",
        "plan_reconciler",
        "implementation_reviewer",
        "verifier",
    }
)

DEFAULT_ROLES: dict[str, RoleConfig] = {
    # The 600s timeout is a second, cheap line of defense on top of the
    # allowedTools restriction: classification in particular should never
    # need anywhere near that long.
    "classifier": RoleConfig(adapter="codex", model="luna", reasoning="high", timeout_seconds=600),
    "planner": RoleConfig(adapter="claude", model="claude-opus-5-5", reasoning="medium"),
    "plan_reviewer": RoleConfig(adapter="codex", model="sol", reasoning="high"),
    "plan_reconciler": RoleConfig(adapter="claude", model="claude-sonnet-5-5", reasoning="high"),
    "implementation_worker": RoleConfig(
        adapter="codex", model="luna", reasoning="high", timeout_seconds=1800
    ),
    "implementation_reviewer": RoleConfig(
        adapter="claude", model="claude-opus-5-5", reasoning="high"
    ),
    "verifier": RoleConfig(adapter="codex", model="luna", reasoning="high"),
}


class UnknownRoleError(KeyError):
    """A role was requested that has no configured binding."""


class ReadOnlyRoleUnsupportedError(RuntimeError):
    """A read-only role is bound to an adapter that cannot honour the restriction."""


class RoleRegistry:
    def __init__(
        self,
        roles: dict[str, RoleConfig],
        adapters: dict[str, AgentAdapter],
        validation_commands: tuple[str, ...] = (),
        path: str | None = None,
        vendor: str | None = None,
    ) -> None:
        self.validation_commands = validation_commands
        self.roles = roles
        self.adapters = adapters
        # The --path and --vendor that built this registry; None when built directly (tests).
        self.path = path
        self.vendor = vendor

    def binding_for(self, role: str) -> RoleConfig:
        try:
            return self.roles[role]
        except KeyError as exc:
            raise UnknownRoleError(f"no binding configured for role {role!r}") from exc

    def adapter_for(self, role: str) -> AgentAdapter:
        binding = self.binding_for(role)
        try:
            return self.adapters[binding.adapter]
        except KeyError as exc:
            raise UnknownRoleError(
                f"role {role!r} needs adapter {binding.adapter!r}, which is not registered"
            ) from exc

    def build_request(self, role: str, prompt: str, cwd: Path, **kwargs: object) -> AgentRequest:
        """Build a request for `role`, failing closed on an unhonourable restriction.

        `allowed_tools` is a request-level *request*; whether it reaches the
        provider command is entirely up to the bound adapter. An adapter that
        ignores it (codex builds its argv from a fixed sandbox mode) would
        drop the restriction silently, and neither a registry test asserting
        on the request nor an adapter test asserting on the argv can see it.
        So the join is checked here: a read-only role may only be bound to an
        adapter that declares `read_only_review`.
        """
        binding = self.binding_for(role)
        allowed = None
        if role in READ_ONLY_ROLES or role == "dependency_analyst":
            adapter = self.adapter_for(role)
            if not adapter.supports("read_only_review"):
                raise ReadOnlyRoleUnsupportedError(
                    f"role {role!r} is read-only but is bound to adapter "
                    f"{binding.adapter!r}, which does not support read_only_review. "
                    "Bind the role to an adapter that does, or drop it from "
                    "READ_ONLY_ROLES -- dev-orch will not issue a request whose "
                    "restriction cannot be enforced."
                )
            allowed = list(READ_ONLY_TOOLS)
        else:
            kwargs.setdefault("write_access", True)
            kwargs.setdefault("validation_commands", self.validation_commands)
        kwargs.setdefault("endpoint", binding.endpoint)
        kwargs.setdefault("timeout_seconds", binding.timeout_seconds)
        return AgentRequest(
            role=role,
            prompt=prompt,
            cwd=cwd,
            model_alias=binding.model,
            reasoning=binding.reasoning,
            allowed_tools=allowed,
            **kwargs,
        )


class RunPath(StrEnum):
    """Where a run's model work goes. Every command that runs models names one."""

    SUBSCRIPTION = "subscription"
    DEEPSEEK = "deepseek"
    CUSTOM = "custom"


class RunPathError(ValueError):
    """The role assignments do not fit the chosen --path."""


class SubscriptionAllowanceError(RunPathError):
    """A command would spend a subscription plan without the caller's opt-in."""


class Vendor(StrEnum):
    """Which subscriptions a --path subscription run uses."""

    MIX = "mix"
    CLAUDE = "claude"
    CODEX = "codex"
    ANTIGRAVITY = "antigravity"


def _one_vendor(adapter: str, models: dict[str, str], reasoning: str | None) -> dict:
    """Every role on one adapter: `models` maps role -> model. Timeouts match the defaults."""
    return {
        role: RoleConfig(
            adapter=adapter,
            model=models[role],
            reasoning=reasoning,
            timeout_seconds=DEFAULT_ROLES[role].timeout_seconds,
        )
        for role in DEFAULT_ROLES
    }


_PLAN_AND_REVIEW = {"planner", "plan_reviewer", "implementation_reviewer"}
VENDOR_ROLES: dict[Vendor, dict[str, RoleConfig]] = {
    Vendor.MIX: DEFAULT_ROLES,
    Vendor.CLAUDE: _one_vendor(
        "claude",
        {
            r: "claude-opus-5-5" if r in _PLAN_AND_REVIEW else "claude-sonnet-5-5"
            for r in DEFAULT_ROLES
        },
        "high",
    ),
    Vendor.CODEX: _one_vendor(
        "codex", {r: "sol" if r in _PLAN_AND_REVIEW else "luna" for r in DEFAULT_ROLES}, "high"
    ),
    # Effort is part of the model name; only the classifier runs low effort.
    Vendor.ANTIGRAVITY: _one_vendor(
        "antigravity",
        {
            "classifier": "gemini-4-hydrogen-low",
            "planner": "gemini-4-neon-high",
            "plan_reviewer": "gemini-4-carbon-high",
            "plan_reconciler": "gemini-4-hydrogen-high",
            "implementation_worker": "gemini-4-neon-high",
            "implementation_reviewer": "gemini-4-carbon-high",
            "verifier": "gemini-4-hydrogen-high",
        },
        None,
    ),
}


OPENROUTER = EndpointConfig(base_url="https://openrouter.ai/api", api_key_env="OPENROUTER_API_KEY")
# Measured in Stage 1B: hosted DeepSeek needs the worker's long timeout in every role.
DEEPSEEK_TIMEOUT_SECONDS = 1800


def _expand(binding: RoleConfig, deepseek_model: str) -> RoleConfig:
    if binding.adapter != "deepseek":
        return binding
    return RoleConfig(
        adapter="claude",
        model=binding.model or deepseek_model,
        reasoning=binding.reasoning,
        timeout_seconds=binding.timeout_seconds or DEEPSEEK_TIMEOUT_SECONDS,
        endpoint=OPENROUTER,
    )


def is_hosted(binding: RoleConfig) -> bool:
    """True when the role's requests go to a hosted API rather than a subscription."""
    return binding.endpoint is not None


def subscription_roles(path: RunPath | str, roles: Mapping[str, RoleConfig]) -> list[str]:
    """The roles that would run on a subscription plan for this --path, sorted.

    --path deepseek puts every role on a hosted endpoint, so it never needs an
    opt-in. Everything else needs one for each role whose binding is not hosted:
    all of them under --path subscription, and the unhosted remainder under
    --path custom.
    """
    if RunPath(path) is RunPath.DEEPSEEK:
        return []
    return sorted(role for role, binding in roles.items() if not is_hosted(binding))


def provider_label(binding: RoleConfig) -> str:
    if is_hosted(binding):
        host = binding.endpoint.base_url.split("//", 1)[-1].split("/", 1)[0]
        return f"DeepSeek via {host} ({binding.model})"
    return f"{binding.adapter.capitalize()} subscription ({binding.model})"


def _check_path(
    path: RunPath, roles: dict[str, RoleConfig], environ: Mapping[str, str], vendor: Vendor
) -> None:
    hosted = sorted(role for role, binding in roles.items() if is_hosted(binding))
    where = "~/.dev-orchestration/config.yaml or .ai/project.yaml"
    if vendor is not Vendor.MIX:
        if path is not RunPath.SUBSCRIPTION:
            raise RunPathError(f"--vendor {vendor.value} needs --path subscription")
        others = sorted(
            role
            for role, binding in roles.items()
            if binding.adapter != vendor.value and not is_hosted(binding)
        )
        if others:
            raise RunPathError(
                f"--vendor {vendor.value}, but role {others[0]!r} is assigned to "
                f"{provider_label(roles[others[0]])} in {where}. "
                "Use --vendor mix, or remove that assignment."
            )
    if path is RunPath.SUBSCRIPTION and hosted:
        raise RunPathError(
            f"--path subscription, but role {hosted[0]!r} is assigned to DeepSeek in {where}. "
            "Use --path custom to mix, or remove that assignment."
        )
    if path is RunPath.DEEPSEEK:
        others = sorted(set(roles) - set(hosted))
        if others:
            raise RunPathError(
                f"--path deepseek, but role {others[0]!r} is assigned to "
                f"{provider_label(roles[others[0]])} in {where}. "
                "Use --path custom to mix, or remove that assignment."
            )
    if path is RunPath.CUSTOM and not hosted:
        raise RunPathError(
            f"--path custom, but no role is assigned to DeepSeek in {where}. "
            "Add `adapter: deepseek` to at least one role, or use --path subscription."
        )
    for role in hosted:
        key = roles[role].endpoint.api_key_env
        if not environ.get(key, "").strip():
            raise RunPathError(f"role {role!r} runs on DeepSeek but {key} is not set")


def default_registry(
    project_config: ProjectConfig | None = None,
    global_config: GlobalConfig | None = None,
    *,
    path: RunPath | str,
    vendor: Vendor | str | None = None,
    environ: Mapping[str, str] | None = None,
) -> RoleRegistry:
    """Bind roles with path/vendor < global < project precedence, then check them."""
    path = RunPath(path)
    vendor = Vendor(vendor or Vendor.MIX)
    global_config = global_config or GlobalConfig()
    if path is RunPath.DEEPSEEK:
        roles = {role: RoleConfig(adapter="deepseek") for role in DEFAULT_ROLES}
    elif path is RunPath.SUBSCRIPTION:
        roles = dict(VENDOR_ROLES[vendor])
    else:
        roles = dict(DEFAULT_ROLES)
    roles.update(global_config.roles)
    if project_config is not None:
        roles.update(project_config.roles)
    roles = {
        role: _expand(binding, global_config.deepseek_model) for role, binding in roles.items()
    }
    # Dependency analysis inherits the independently configured verifier binding
    # unless a repository explicitly supplies its own role binding.
    if project_config is not None and project_config.context.dependency_discovery:
        roles.setdefault("dependency_analyst", roles["verifier"])
    _check_path(path, roles, os.environ if environ is None else environ, vendor)
    codex_override = None
    if global_config.codex_binary:
        codex_override = Path(global_config.codex_binary).expanduser()
    adapters: dict[str, AgentAdapter] = {
        "codex": CodexAdapter(binary=discover_codex(codex_override)),
        "claude": ClaudeAdapter(),
        "antigravity": AntigravityAdapter(),
    }
    commands = (
        tuple(item.command for item in project_config.validation.values())
        if project_config is not None
        else ()
    )
    return RoleRegistry(
        roles=roles,
        adapters=adapters,
        validation_commands=commands,
        path=path.value,
        vendor=vendor.value,
    )
