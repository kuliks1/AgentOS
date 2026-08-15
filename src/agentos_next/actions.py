import hashlib
import json
from datetime import UTC, datetime
from typing import Any, Literal, Protocol
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from agentos_next.contracts import StrictModel
from agentos_next.m1_contracts import EffectClass


class ActionEnvelope(StrictModel):
    schema_version: Literal[1] = 1
    action_id: UUID = Field(default_factory=uuid4)
    tenant_id: str
    project_id: str
    run_id: UUID
    capability_id: str
    effect_class: EffectClass
    target: str
    parameters: dict[str, Any]
    artifact_hashes: tuple[str, ...] = ()
    idempotency_key: str = Field(min_length=1)

    def canonical_hash(self) -> str:
        canonical = json.dumps(
            self.model_dump(mode="json", exclude={"action_id"}),
            sort_keys=True,
            separators=(",", ":"),
            ensure_ascii=False,
        ).encode()
        return hashlib.sha256(canonical).hexdigest()


class ApprovalGrant(StrictModel):
    schema_version: Literal[1] = 1
    approval_id: UUID = Field(default_factory=uuid4)
    tenant_id: str
    project_id: str
    action_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    approved_by: str
    issued_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    expires_at: datetime
    one_shot: Literal[True] = True

    @model_validator(mode="after")
    def expiry_after_issue(self) -> "ApprovalGrant":
        if self.expires_at <= self.issued_at:
            raise ValueError("approval expiry must be after issuance")
        return self


class GuardDecision(StrictModel):
    allowed: bool
    reason_code: str
    guard: str


class ActionGuard(Protocol):
    def evaluate(self, action: ActionEnvelope) -> GuardDecision: ...


class EffectGuard:
    def __init__(self, allowed_effects: frozenset[EffectClass]) -> None:
        self._allowed_effects = allowed_effects

    def evaluate(self, action: ActionEnvelope) -> GuardDecision:
        allowed = action.effect_class in self._allowed_effects
        return GuardDecision(
            allowed=allowed,
            reason_code="effect_allowed" if allowed else "effect_denied",
            guard="effect",
        )


class GuardPipeline:
    def __init__(self, guards: tuple[ActionGuard, ...]) -> None:
        self._guards = guards

    def evaluate(self, action: ActionEnvelope) -> tuple[GuardDecision, ...]:
        decisions = tuple(guard.evaluate(action) for guard in self._guards)
        if any(not decision.allowed for decision in decisions):
            return decisions
        return decisions

    def require_allowed(self, action: ActionEnvelope) -> tuple[GuardDecision, ...]:
        decisions = self.evaluate(action)
        denial = next((decision for decision in decisions if not decision.allowed), None)
        if denial is not None:
            raise PermissionError(denial.reason_code)
        return decisions


class ApprovalStore:
    def __init__(self) -> None:
        self._grants: dict[UUID, ApprovalGrant] = {}
        self._consumed: set[UUID] = set()

    def issue(self, grant: ApprovalGrant) -> None:
        self._grants[grant.approval_id] = grant

    def consume(self, approval_id: UUID, action: ActionEnvelope) -> ApprovalGrant:
        grant = self._grants.get(approval_id)
        if grant is None:
            raise PermissionError("approval_not_found")
        if approval_id in self._consumed:
            raise PermissionError("approval_already_consumed")
        if grant.expires_at <= datetime.now(UTC):
            raise PermissionError("approval_expired")
        if grant.tenant_id != action.tenant_id or grant.project_id != action.project_id:
            raise PermissionError("approval_boundary_denied")
        if grant.action_hash != action.canonical_hash():
            raise PermissionError("approval_action_hash_mismatch")
        self._consumed.add(approval_id)
        return grant
