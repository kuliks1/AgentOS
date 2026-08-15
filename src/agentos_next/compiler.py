from typing import Literal

from agentos_next.contracts import TaskContract
from agentos_next.m2_contracts import CompiledTask


def compile_task(
    contract: TaskContract,
    *,
    required_capabilities: tuple[str, ...] = (),
    required_permissions: tuple[str, ...] = (),
    risk: Literal["low", "medium", "high", "critical"] = "low",
    verification_requirements: tuple[str, ...] = (),
) -> CompiledTask:
    normalized_capabilities = tuple(sorted(set(required_capabilities)))
    normalized_permissions = tuple(sorted(set(required_permissions)))
    normalized_verification = tuple(sorted(set(verification_requirements)))
    return CompiledTask(
        task_id=contract.task_id,
        objective=contract.objective.strip(),
        constraints=contract.constraints,
        acceptance_criteria=contract.acceptance_criteria,
        required_capabilities=normalized_capabilities,
        required_permissions=normalized_permissions,
        risk=risk,
        verification_requirements=normalized_verification,
    )
