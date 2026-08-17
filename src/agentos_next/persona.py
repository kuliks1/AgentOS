import hashlib
import json
from enum import StrEnum
from uuid import UUID, uuid4

from pydantic import Field, model_validator

from agentos_next.contracts import StrictModel


class BlockKind(StrEnum):
    ANSWER_CORE = "ANSWER_CORE"
    FACT = "FACT"
    ACTION = "ACTION"
    CODE = "CODE"
    RISK = "RISK"
    APPROVAL = "APPROVAL"
    EXPLANATION = "EXPLANATION"
    TRANSITION = "TRANSITION"
    NEXT_STEP = "NEXT_STEP"


class SituationRisk(StrEnum):
    NORMAL = "NORMAL"
    PRODUCTION_INCIDENT = "PRODUCTION_INCIDENT"
    DATA_LOSS = "DATA_LOSS"
    SECURITY = "SECURITY"
    PERMISSION = "PERMISSION"
    PRIVACY = "PRIVACY"
    LEGAL = "LEGAL"
    MEDICAL = "MEDICAL"
    FINANCIAL = "FINANCIAL"
    DESTRUCTIVE = "DESTRUCTIVE"
    AUTHENTICATION = "AUTHENTICATION"
    PAYMENT = "PAYMENT"
    DEPLOYMENT_FAILURE = "DEPLOYMENT_FAILURE"


LOCKED_KINDS = frozenset(
    {
        BlockKind.ANSWER_CORE,
        BlockKind.FACT,
        BlockKind.ACTION,
        BlockKind.CODE,
        BlockKind.RISK,
        BlockKind.APPROVAL,
    }
)
SERIOUS_RISKS = frozenset(item for item in SituationRisk if item is not SituationRisk.NORMAL)


class PersonaProfile(StrictModel):
    warmth: int = Field(ge=0, le=100)
    directness: int = Field(ge=0, le=100)
    wit: int = Field(ge=0, le=100)
    formality: int = Field(ge=0, le=100)
    brevity: int = Field(ge=0, le=100)
    optimism: int = Field(ge=0, le=100)
    technical_depth: int = Field(ge=0, le=100)
    emoji_limit: int = Field(default=0, ge=0, le=3)
    sarcasm: int = Field(default=0, ge=0, le=100)


class PersonalityPack(StrictModel):
    pack_id: str = Field(min_length=1, max_length=128)
    version: str = Field(min_length=1, max_length=64)
    profile: PersonaProfile
    max_humor_budget: int = Field(default=1, ge=0, le=3)
    forbidden_terms: frozenset[str] = frozenset()
    pack_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class ResponseBlock(StrictModel):
    block_id: str = Field(min_length=1, max_length=128)
    kind: BlockKind
    content: str = Field(min_length=1, max_length=30000)
    locked: bool
    evidence_artifact_ids: tuple[UUID, ...] = ()
    content_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def required_lock(self) -> "ResponseBlock":
        if self.kind in LOCKED_KINDS and not self.locked:
            raise ValueError("response_block_must_be_locked")
        return self


class ResponsePlan(StrictModel):
    plan_id: UUID = Field(default_factory=uuid4)
    blocks: tuple[ResponseBlock, ...] = Field(min_length=1)
    risks: frozenset[SituationRisk]
    humor_budget: int = Field(ge=0, le=3)
    serious_mode: bool
    reason_codes: tuple[str, ...]
    plan_hash: str = Field(pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def serious_mode_is_authoritative(self) -> "ResponsePlan":
        if self.risks & SERIOUS_RISKS and (not self.serious_mode or self.humor_budget != 0):
            raise ValueError("serious_mode_required")
        return self


class RenderedResponse(StrictModel):
    plan_id: UUID
    pack_id: str
    pack_version: str
    blocks: tuple[ResponseBlock, ...]
    humor_used: int = Field(ge=0, le=3)
    integrity_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


def _hash(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def build_personality_pack(
    pack_id: str,
    version: str,
    profile: PersonaProfile,
    *,
    max_humor_budget: int = 1,
    forbidden_terms: frozenset[str] = frozenset(),
) -> PersonalityPack:
    payload = {
        "pack_id": pack_id,
        "version": version,
        "profile": profile.model_dump(mode="json"),
        "max_humor_budget": max_humor_budget,
        "forbidden_terms": sorted(forbidden_terms),
    }
    return PersonalityPack(
        pack_id=pack_id,
        version=version,
        profile=profile,
        max_humor_budget=max_humor_budget,
        forbidden_terms=forbidden_terms,
        pack_hash=_hash(payload),
    )


def make_block(
    block_id: str,
    kind: BlockKind,
    content: str,
    *,
    locked: bool | None = None,
    evidence_artifact_ids: tuple[UUID, ...] = (),
) -> ResponseBlock:
    resolved_lock = kind in LOCKED_KINDS if locked is None else locked
    return ResponseBlock(
        block_id=block_id,
        kind=kind,
        content=content,
        locked=resolved_lock,
        evidence_artifact_ids=evidence_artifact_ids,
        content_hash=_hash(
            {"content": content, "evidence": [str(i) for i in evidence_artifact_ids]}
        ),
    )


def compose_response_plan(
    blocks: tuple[ResponseBlock, ...],
    risks: frozenset[SituationRisk],
    *,
    requested_humor_budget: int,
    pack: PersonalityPack,
) -> ResponsePlan:
    serious = bool(risks & SERIOUS_RISKS)
    budget = 0 if serious else min(requested_humor_budget, pack.max_humor_budget)
    reasons = ("SERIOUS_MODE_FORCED",) if serious else ("PERSONA_POLICY_APPLIED",)
    payload = {
        "blocks": [item.model_dump(mode="json") for item in blocks],
        "risks": sorted(risks),
        "humor_budget": budget,
        "serious_mode": serious,
        "pack_hash": pack.pack_hash,
    }
    return ResponsePlan(
        blocks=blocks,
        risks=risks,
        humor_budget=budget,
        serious_mode=serious,
        reason_codes=reasons,
        plan_hash=_hash(payload),
    )


def render_response(
    plan: ResponsePlan,
    pack: PersonalityPack,
    transformations: dict[str, str],
    *,
    humor_used: int = 0,
) -> RenderedResponse:
    if humor_used > plan.humor_budget:
        raise ValueError("persona_humor_budget_exceeded")
    known = {block.block_id for block in plan.blocks}
    if not set(transformations).issubset(known):
        raise ValueError("persona_unknown_block")
    rendered = []
    for block in plan.blocks:
        replacement = transformations.get(block.block_id)
        if replacement is not None and block.locked and replacement != block.content:
            raise ValueError("persona_locked_block_modified")
        content = replacement if replacement is not None else block.content
        if any(term.casefold() in content.casefold() for term in pack.forbidden_terms):
            raise ValueError("persona_forbidden_term")
        rendered.append(
            make_block(
                block.block_id,
                block.kind,
                content,
                locked=block.locked,
                evidence_artifact_ids=block.evidence_artifact_ids,
            )
        )
    for before, after in zip(plan.blocks, rendered, strict=True):
        if before.locked and before.content_hash != after.content_hash:
            raise ValueError("persona_locked_block_integrity_failed")
    payload = {
        "plan_hash": plan.plan_hash,
        "pack_hash": pack.pack_hash,
        "blocks": [item.model_dump(mode="json") for item in rendered],
        "humor_used": humor_used,
    }
    return RenderedResponse(
        plan_id=plan.plan_id,
        pack_id=pack.pack_id,
        pack_version=pack.version,
        blocks=tuple(rendered),
        humor_used=humor_used,
        integrity_hash=_hash(payload),
    )
