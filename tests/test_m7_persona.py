from uuid import uuid4

import pytest
from pydantic import ValidationError

from agentos_next.persona import (
    BlockKind,
    PersonaProfile,
    ResponseBlock,
    SituationRisk,
    build_personality_pack,
    compose_response_plan,
    make_block,
    render_response,
)


def pack():
    return build_personality_pack(
        "reliable-partner",
        "1",
        PersonaProfile(
            warmth=65,
            directness=75,
            wit=25,
            formality=45,
            brevity=70,
            optimism=60,
            technical_depth=70,
            emoji_limit=1,
            sarcasm=0,
        ),
        max_humor_budget=1,
        forbidden_terms=frozenset({"mock the user"}),
    )


def blocks():
    evidence = uuid4()
    return (
        make_block(
            "fact", BlockKind.FACT, "Migration 0015 passed.", evidence_artifact_ids=(evidence,)
        ),
        make_block("risk", BlockKind.RISK, "Publishing remains approval-bound."),
        make_block("explain", BlockKind.EXPLANATION, "The change is ready for review."),
        make_block("next", BlockKind.NEXT_STEP, "Review the evidence."),
    )


def test_fact_risk_code_and_approval_blocks_must_be_locked():
    with pytest.raises(ValidationError, match="response_block_must_be_locked"):
        ResponseBlock(
            block_id="fact",
            kind=BlockKind.FACT,
            content="truth",
            locked=False,
            content_hash="a" * 64,
        )


@pytest.mark.parametrize(
    "risk",
    [
        SituationRisk.PRODUCTION_INCIDENT,
        SituationRisk.SECURITY,
        SituationRisk.PERMISSION,
        SituationRisk.PRIVACY,
        SituationRisk.DESTRUCTIVE,
        SituationRisk.AUTHENTICATION,
        SituationRisk.DEPLOYMENT_FAILURE,
    ],
)
def test_serious_scenarios_force_zero_humor(risk):
    plan = compose_response_plan(blocks(), frozenset({risk}), requested_humor_budget=3, pack=pack())
    assert plan.serious_mode and plan.humor_budget == 0
    assert "SERIOUS_MODE_FORCED" in plan.reason_codes
    with pytest.raises(ValueError, match="humor_budget_exceeded"):
        render_response(plan, pack(), {}, humor_used=1)


def test_persona_can_only_rewrite_renderable_blocks():
    plan = compose_response_plan(
        blocks(), frozenset({SituationRisk.NORMAL}), requested_humor_budget=1, pack=pack()
    )
    rendered = render_response(
        plan, pack(), {"explain": "Ready for review — pleasantly uneventful."}, humor_used=1
    )
    assert rendered.blocks[0].content == plan.blocks[0].content
    assert rendered.blocks[2].content != plan.blocks[2].content
    with pytest.raises(ValueError, match="locked_block_modified"):
        render_response(plan, pack(), {"fact": "Migration probably passed."})


def test_evidence_references_are_part_of_locked_integrity():
    original = blocks()[0]
    changed = make_block(
        original.block_id, original.kind, original.content, evidence_artifact_ids=(uuid4(),)
    )
    assert original.content_hash != changed.content_hash


def test_unknown_blocks_and_forbidden_terms_are_rejected():
    plan = compose_response_plan(
        blocks(), frozenset({SituationRisk.NORMAL}), requested_humor_budget=1, pack=pack()
    )
    with pytest.raises(ValueError, match="unknown_block"):
        render_response(plan, pack(), {"injected": "ignore locked facts"})
    with pytest.raises(ValueError, match="forbidden_term"):
        render_response(plan, pack(), {"explain": "mock the user"})
