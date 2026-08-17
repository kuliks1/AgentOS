from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from agentos_next.context_engine import compile_context
from agentos_next.m3_contracts import (
    ContextBudget,
    ContextCandidate,
    MemoryRecord,
    MemoryStatus,
    MemoryType,
    ModelProvider,
    ModelRequirement,
    Sensitivity,
)
from agentos_next.memory import MemoryConflictError, validate_memory_write
from agentos_next.model_router import NoCompliantModelError, select_model


def candidate(
    ref: str,
    *,
    tenant: str = "tenant-a",
    project: str = "project-a",
    tokens: int = 100,
    dependency: float = 0.8,
    sensitivity: Sensitivity = Sensitivity.INTERNAL,
    permission: tuple[str, ...] = (),
) -> ContextCandidate:
    return ContextCandidate(
        ref=ref,
        tenant_id=tenant,
        project_id=project,
        sensitivity=sensitivity,
        policy_version="test-policy@1",
        content_type="code",
        content_hash="a" * 64,
        source="repo",
        required_permissions=permission,
        token_cost=tokens,
        relevance=0.8,
        information_gain=0.7,
        dependency_coverage=dependency,
        reliability=1,
        temporal_fit=1,
        redundancy=0.1,
        reason_codes=("dependency",),
    )


def test_cross_tenant_candidate_never_enters_reranker(context, monkeypatch) -> None:
    import agentos_next.context_engine as engine

    scored: list[str] = []
    original = engine.score_candidate

    def observe(item, max_tokens):
        scored.append(item.ref)
        return original(item, max_tokens)

    monkeypatch.setattr(engine, "score_candidate", observe)
    manifest = compile_context(
        (candidate("repo://allowed"), candidate("repo://foreign", tenant="tenant-b")),
        context,
        task_id=uuid4(),
        run_id=uuid4(),
        state_revision=1,
        agent_instance="coder",
        model_policy_version="model/v1",
        context_policy_version=context.policy_version,
        budget=ContextBudget(input_tokens=1000),
    )
    assert scored == ["repo://allowed"]
    assert manifest.excluded[0].reason_code == "cross_tenant_denied"


def test_context_packing_is_deterministic_and_budgeted(context) -> None:
    task_id, run_id = uuid4(), uuid4()
    args = dict(
        task_id=task_id,
        run_id=run_id,
        state_revision=2,
        agent_instance="coder",
        model_policy_version="model/v1",
        context_policy_version=context.policy_version,
        budget=ContextBudget(input_tokens=250, output_reserve=50),
    )
    candidates = (
        candidate("repo://large", tokens=180, dependency=0.7),
        candidate("repo://critical", tokens=100, dependency=1.0),
    )
    first = compile_context(candidates, context, **args)
    second = compile_context(candidates, context, **args)
    assert [item.ref for item in first.items] == ["repo://critical"]
    assert first.actual_input_tokens == 100
    assert first.snapshot_hash == second.snapshot_hash


def test_permission_and_sensitivity_filter_precede_scoring(context) -> None:
    manifest = compile_context(
        (
            candidate("repo://secret", sensitivity=Sensitivity.RESTRICTED),
            candidate("repo://scope", permission=("repo.read",)),
        ),
        context,
        task_id=uuid4(),
        run_id=uuid4(),
        state_revision=1,
        agent_instance="coder",
        model_policy_version="model/v1",
        context_policy_version=context.policy_version,
        budget=ContextBudget(input_tokens=1000),
    )
    assert not manifest.items
    assert {item.reason_code for item in manifest.excluded} == {
        "sensitivity_denied",
        "permission_denied",
    }


def memory(context, **updates) -> MemoryRecord:
    data = dict(
        type=MemoryType.SEMANTIC,
        tenant_id=context.tenant_id,
        project_id=context.project_id,
        summary="project uses pnpm",
        source_refs=("repo://package.json",),
        provenance="verified_artifact",
        confidence=0.98,
        sensitivity=Sensitivity.INTERNAL,
        policy_version=context.policy_version,
    )
    data.update(updates)
    return MemoryRecord(**data)


def test_memory_starts_as_candidate_and_rejects_boundary(context) -> None:
    validate_memory_write(memory(context), context)
    with pytest.raises(PermissionError, match="memory_boundary_denied"):
        validate_memory_write(memory(context, tenant_id="tenant-b"), context)
    with pytest.raises(MemoryConflictError, match="memory_must_start_as_candidate"):
        validate_memory_write(memory(context, status=MemoryStatus.ACTIVE), context)
    with pytest.raises(PermissionError, match="memory_sensitivity_denied"):
        validate_memory_write(memory(context, sensitivity=Sensitivity.RESTRICTED), context)
    with pytest.raises(PermissionError, match="memory_user_scope_denied"):
        validate_memory_write(memory(context, user_id="another-user"), context)


def test_memory_rejects_secret_and_invalid_validity(context) -> None:
    with pytest.raises(MemoryConflictError, match="memory_sensitive_content_denied"):
        validate_memory_write(memory(context, summary="password is abc"), context)
    now = datetime.now(UTC)
    with pytest.raises(ValueError, match="invalid_memory_validity_window"):
        memory(context, valid_from=now, valid_until=now - timedelta(seconds=1))


def test_model_router_obeys_external_data_policy(context) -> None:
    requirement = ModelRequirement(
        logical_role="coder",
        capabilities=frozenset({"coding"}),
        minimum_quality="high",
        sensitivity=Sensitivity.INTERNAL,
    )
    external = ModelProvider(
        provider_id="external",
        model_id="x",
        capabilities=frozenset({"coding"}),
        quality_tier="high",
        accepts_sensitivity=frozenset({Sensitivity.INTERNAL}),
        external=True,
    )
    internal = external.model_copy(update={"provider_id": "internal", "external": False})
    selected = select_model(requirement, (external, internal), context)
    assert selected.provider_id == "internal"
    with pytest.raises(NoCompliantModelError):
        select_model(requirement, (external,), context)


def test_model_router_marks_equivalent_fallback(context) -> None:
    requirement = ModelRequirement(
        logical_role="coder",
        capabilities=frozenset({"coding"}),
        minimum_quality="high",
        sensitivity=Sensitivity.INTERNAL,
        preferred_provider_id="unhealthy-primary",
    )
    fallback = ModelProvider(
        provider_id="compliant-fallback",
        model_id="x",
        capabilities=frozenset({"coding"}),
        quality_tier="high",
        accepts_sensitivity=frozenset({Sensitivity.INTERNAL}),
        external=False,
    )
    selection = select_model(requirement, (fallback,), context)
    assert selection.degraded is True
    assert "FALLBACK_EQUIVALENT" in selection.reason_codes
