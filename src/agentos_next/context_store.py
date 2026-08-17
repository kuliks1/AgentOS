from dataclasses import dataclass

from agentos_next.context_engine import SENSITIVITY_ORDER
from agentos_next.contracts import TenantSecurityContext
from agentos_next.m3_contracts import ContextCandidate, ContextManifest, Sensitivity


@dataclass(frozen=True)
class ContextCacheKey:
    tenant_id: str
    project_id: str
    policy_version: str
    sensitivity: Sensitivity
    state_hash: str
    agent_instance: str


class TenantContextCache:
    def __init__(self) -> None:
        self._values: dict[ContextCacheKey, ContextManifest] = {}

    def put(self, key: ContextCacheKey, manifest: ContextManifest) -> None:
        self._values[key] = manifest

    def get(self, key: ContextCacheKey) -> ContextManifest | None:
        return self._values.get(key)

    def invalidate_refs(self, tenant_id: str, project_id: str, refs: frozenset[str]) -> int:
        doomed = [
            key
            for key, manifest in self._values.items()
            if key.tenant_id == tenant_id
            and key.project_id == project_id
            and any(item.ref in refs for item in manifest.items)
        ]
        for key in doomed:
            del self._values[key]
        return len(doomed)


class TenantContextIndex:
    """Security-scoped candidate index; semantic reranking happens only after search."""

    def __init__(self) -> None:
        self._candidates: dict[tuple[str, str], dict[str, ContextCandidate]] = {}

    def upsert(self, candidate: ContextCandidate, context: TenantSecurityContext) -> None:
        if (candidate.tenant_id, candidate.project_id) != (context.tenant_id, context.project_id):
            raise PermissionError("context_index_boundary_denied")
        if candidate.policy_version != context.policy_version:
            raise PermissionError("context_index_policy_mismatch")
        key = (context.tenant_id, context.project_id)
        self._candidates.setdefault(key, {})[candidate.ref] = candidate

    def search(self, context: TenantSecurityContext) -> tuple[ContextCandidate, ...]:
        maximum = Sensitivity(context.data_policy.max_classification)
        scoped = self._candidates.get((context.tenant_id, context.project_id), {}).values()
        return tuple(
            sorted(
                (
                    item
                    for item in scoped
                    if item.policy_version == context.policy_version
                    and SENSITIVITY_ORDER[item.sensitivity] <= SENSITIVITY_ORDER[maximum]
                    and set(item.required_permissions).issubset(context.scopes)
                ),
                key=lambda item: item.ref,
            )
        )
