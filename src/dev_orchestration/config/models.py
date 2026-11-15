"""Typed configuration. Invalid config must fail before any agent runs."""

from pathlib import PurePosixPath
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from dev_orchestration.domain.enums import ProjectClass, Tier

DENIED_COMMAND_TOKENS = frozenset({"deploy", "wrangler", "publish", "push", "merge", "release"})


class DeniedCommandError(ValueError):
    """A configured command matched the non-overridable deny-list."""


def denied_tokens(command: str) -> set[str]:
    """Return the deny-list tokens present in `command`.

    Searches for each deny-list token as a substring in the lowercased command.
    This catches commands like `npm run predeploy`, `npm run redeploy`, etc.
    Fails closed by design: a false positive costs one renamed script, a false
    negative deploys production silently. The deny-list is not overridable.
    """
    lowered = command.lower()
    found = set()
    for token in DENIED_COMMAND_TOKENS:
        if token in lowered:
            found.add(token)
    return found


class ValidationCommand(BaseModel):
    command: str
    required_for: list[Tier] = Field(default_factory=list)
    timeout_seconds: int = 1800

    model_config = {"frozen": True}

    @field_validator("command")
    @classmethod
    def reject_denied_commands(cls, value: str) -> str:
        found = denied_tokens(value)
        if found:
            raise DeniedCommandError(
                f"command {value!r} contains prohibited token(s) "
                f"{sorted(found)}; the deny-list is not overridable. "
                f"validation commands may not deploy, publish, or write to a remote"
            )
        return value


class Scope(BaseModel):
    include: list[str] = Field(default_factory=lambda: ["**"])
    exclude: list[str] = Field(default_factory=list)


class ProjectMeta(BaseModel):
    name: str
    project_class: ProjectClass = Field(alias="class")

    model_config = {"populate_by_name": True}


class Profiles(BaseModel):
    available: list[str] = Field(default_factory=list)
    definitions: dict[str, "ProfileConfig"] = Field(default_factory=dict)


class ProfileConfig(BaseModel):
    minimum_tier: Tier | None = None
    controls: dict[str, object] = Field(default_factory=dict)
    context_refs: list[str] = Field(default_factory=list)


class GitPolicy(BaseModel):
    branch_prefix: str = "ai/"
    autonomous_local_commits: bool = True
    autonomous_push: bool = False


class ContextPolicy(BaseModel):
    persistent: list[str] = Field(default_factory=lambda: ["AGENTS.md", ".ai/context.md"])
    on_demand: dict[str, str] = Field(default_factory=dict)
    include_prior_artifacts: Literal["relevant_only", "none"] = "relevant_only"
    conflict_policy: Literal["fail_closed", "escalate"] = "fail_closed"
    persistent_budget_bytes: int = 8192
    dependency_discovery: bool = False


class ApprovalPolicy(BaseModel):
    """Human approval gates for tiers that may change consequential systems."""

    substantial: bool = False
    high_risk: bool = True


class ProjectConfig(BaseModel):
    schema_version: str = "1.0"
    project: ProjectMeta
    profiles: Profiles = Field(default_factory=Profiles)
    scope: Scope = Field(default_factory=Scope)
    validation: dict[str, ValidationCommand] = Field(default_factory=dict)
    validation_links: list[str] = Field(default_factory=lambda: [".venv"])
    required_validation_links: list[str] = Field(default_factory=list)
    validation_files: list[str] = Field(default_factory=list)
    git: GitPolicy = Field(default_factory=GitPolicy)
    context: ContextPolicy = Field(default_factory=ContextPolicy)
    approval: ApprovalPolicy = Field(default_factory=ApprovalPolicy)
    roles: dict[str, "RoleConfig"] = Field(default_factory=dict)
    protected: dict[str, object] = Field(default_factory=dict)

    @model_validator(mode="after")
    def required_links_are_linked(self):
        missing = set(self.required_validation_links) - set(self.validation_links)
        if missing:
            raise ValueError(
                "required_validation_links must also appear in validation_links: "
                + ", ".join(sorted(missing))
            )
        files = self.validation_files
        if len(files) != len(set(files)):
            raise ValueError("validation_files must not contain duplicates")
        links = [PurePosixPath(value) for value in self.validation_links]
        reserved = {".ai", ".git", ".venv", ".worktrees", ".superpowers"}
        for value in files:
            path = PurePosixPath(value)
            if (
                not value
                or "\\" in value
                or path.is_absolute()
                or path.as_posix() != value
                or not path.parts
                or any(part in {"", ".", ".."} for part in path.parts)
                or path.parts[0] in reserved
            ):
                raise ValueError(f"validation file path is unsafe: {value!r}")
            if any(path == link or path in link.parents or link in path.parents for link in links):
                raise ValueError(f"validation file {value!r} overlaps a validation_links path")
        return self


class EndpointConfig(BaseModel):
    """Where a role's model requests go instead of the provider's own service.

    The file names the environment variable that holds the key and never the
    key itself.
    """

    base_url: str
    api_key_env: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]*$")
    # Largest reply the Claude CLI may ask for. Set it at or below the serving host's
    # output limit: a request above it makes OpenRouter route to a different host.
    max_output_tokens: int | None = Field(default=None, gt=0)

    model_config = {"frozen": True}

    @field_validator("base_url")
    @classmethod
    def require_secure_url(cls, value: str) -> str:
        local = value.startswith(("http://localhost", "http://127.0.0.1"))
        if not (value.startswith("https://") or local):
            raise ValueError("endpoint base_url must be https:// (or http://localhost)")
        return value.rstrip("/")


class RoleConfig(BaseModel):
    # `deepseek` is shorthand for the claude adapter pointed at OpenRouter with the
    # global `deepseek_model`; the registry expands it.
    adapter: str
    model: str | None = None
    reasoning: str | None = None
    timeout_seconds: int | None = Field(default=None, gt=0)
    endpoint: EndpointConfig | None = None

    @model_validator(mode="after")
    def endpoint_needs_claude_and_a_model(self) -> "RoleConfig":
        if self.endpoint is None:
            return self
        if self.adapter != "claude":
            raise ValueError("a role endpoint is only supported on the claude adapter")
        if not self.model:
            raise ValueError("a role endpoint requires an explicit model")
        return self


class GlobalConfig(BaseModel):
    schema_version: str = "1.0"
    worktree_root: str = "~/.dev-orchestration/worktrees"
    codex_binary: str | None = None
    # The OpenRouter model (or preset) behind `adapter: deepseek` roles. The preset pins
    # routing to zero-retention providers; it is defined in the OpenRouter console.
    deepseek_model: str = "@preset/dorch-deepseek"
    roles: dict[str, RoleConfig] = Field(default_factory=dict)
