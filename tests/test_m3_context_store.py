from uuid import uuid4

import pytest

from agentos_next.context_engine import compile_context
from agentos_next.context_store import ContextCacheKey, TenantContextCache, TenantContextIndex
from agentos_next.m3_contracts import ContextBudget, Sensitivity
from tests.test_m3_context_memory import candidate


def test_index_filters_scope_before_returning_candidates(context) -> None:
    index = TenantContextIndex()
    index.upsert(candidate("repo://allowed"), context)
    with pytest.raises(PermissionError, match="context_index_boundary_denied"):
        index.upsert(candidate("repo://foreign", tenant="tenant-b"), context)
    index.upsert(candidate("repo://restricted", sensitivity=Sensitivity.RESTRICTED), context)
    assert [item.ref for item in index.search(context)] == ["repo://allowed"]


def test_cache_key_is_policy_scope_sensitive_and_revocation_invalidates(context) -> None:
    manifest = compile_context(
        (candidate("memory://one"),),
        context,
        task_id=uuid4(),
        run_id=uuid4(),
        state_revision=1,
        agent_instance="coder",
        model_policy_version="model/v1",
        context_policy_version=context.policy_version,
        budget=ContextBudget(input_tokens=1000),
    )
    key = ContextCacheKey(
        tenant_id=context.tenant_id,
        project_id=context.project_id,
        policy_version=context.policy_version,
        sensitivity=Sensitivity.INTERNAL,
        state_hash="state-1",
        agent_instance="coder",
    )
    cache = TenantContextCache()
    cache.put(key, manifest)
    assert cache.get(key) == manifest
    assert cache.get(ContextCacheKey(**{**key.__dict__, "policy_version": "new-policy"})) is None
    assert (
        cache.invalidate_refs(context.tenant_id, context.project_id, frozenset({"memory://one"}))
        == 1
    )
    assert cache.get(key) is None
