import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import asyncpg
import pytest

from agentos_next.actions import (
    ActionEnvelope,
    ApprovalGrant,
    ApprovalStore,
    EffectGuard,
    GuardPipeline,
)
from agentos_next.coding import CodingRequest, FakeCodingProvider
from agentos_next.db import SessionFactory, engine
from agentos_next.durable import persist_approval
from agentos_next.m1_contracts import EffectClass
from agentos_next.publisher import GitPublisher
from agentos_next.verification import VerificationCheck, VerificationRunner

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(os.getenv("AGENTOS_RUN_INTEGRATION") != "1", reason="integration disabled"),
]


async def git(git_executable: str, cwd: Path, *args: str) -> str:
    import asyncio

    process = await asyncio.create_subprocess_exec(
        git_executable,
        *args,
        cwd=cwd,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    stdout, stderr = await process.communicate()
    assert process.returncode == 0, stderr.decode(errors="replace")
    return stdout.decode(errors="replace").strip()


@pytest.mark.asyncio
async def test_issue_to_patch_checks_approval_and_idempotent_publish(
    tmp_path: Path, context, monkeypatch
) -> None:
    git_executable = os.getenv("AGENTOS_GIT_EXECUTABLE", "git")
    remote = tmp_path / "remote.git"
    workspace = tmp_path / "workspace"
    remote.mkdir()
    workspace.mkdir()
    await git(git_executable, remote, "init", "--bare")
    await git(git_executable, workspace, "init")
    await git(git_executable, workspace, "config", "user.email", "agentos@example.invalid")
    await git(git_executable, workspace, "config", "user.name", "AgentOS Test")

    coding = await FakeCodingProvider().execute(
        CodingRequest(
            objective="Issue: add a tested Python function",
            workspace_path=workspace,
            changes={
                "solution.py": "def add(a: int, b: int) -> int:\n    return a + b\n",
                "test_solution.py": (
                    "from solution import add\n\n"
                    "def test_add():\n"
                    "    assert add(2, 3) == 5\n"
                ),
            },
        )
    )
    assert coding.status == "COMPLETED"
    report = await VerificationRunner(tmp_path).run(
        workspace,
        (VerificationCheck("tests", (os.sys.executable, "-m", "pytest", "-q")),),
        timeout_seconds=30,
    )
    assert report.passed
    await git(git_executable, workspace, "add", ".")
    await git(git_executable, workspace, "commit", "-m", "fix issue")
    commit_id = await git(git_executable, workspace, "rev-parse", "HEAD")

    action = ActionEnvelope(
        tenant_id=context.tenant_id,
        project_id=context.project_id,
        run_id=uuid4(),
        capability_id="git.publish",
        effect_class=EffectClass.R4_IRREVERSIBLE,
        target="refs/heads/fix/issue-1",
        parameters={"commit": commit_id},
        idempotency_key="issue-1-publish",
    )
    grant = ApprovalGrant(
        tenant_id=action.tenant_id,
        project_id=action.project_id,
        action_hash=action.canonical_hash(),
        approved_by="reviewer",
        expires_at=datetime.now(UTC) + timedelta(minutes=5),
    )
    approvals = ApprovalStore()
    approvals.issue(grant)
    async with SessionFactory(info={"security_context": context}) as session:
        await persist_approval(session, context, grant)
    publisher = GitPublisher(
        GuardPipeline((EffectGuard(frozenset({EffectClass.R4_IRREVERSIBLE})),)),
        approvals,
        git_executable=git_executable,
        security_context=context,
    )
    original_complete = publisher._complete_durable

    async def crash_before_effect_completion(action_arg, result_arg) -> None:
        raise RuntimeError("injected_crash_after_git_push")

    monkeypatch.setattr(publisher, "_complete_durable", crash_before_effect_completion)
    with pytest.raises(RuntimeError, match="injected_crash_after_git_push"):
        await publisher.publish(
            action, grant.approval_id, workspace, str(remote), "fix/issue-1"
        )
    restarted = GitPublisher(
        GuardPipeline((EffectGuard(frozenset({EffectClass.R4_IRREVERSIBLE})),)),
        ApprovalStore(),
        git_executable=git_executable,
        security_context=context,
    )
    monkeypatch.setattr(restarted, "_complete_durable", original_complete)
    recovered = await restarted.publish(
        action, grant.approval_id, workspace, str(remote), "fix/issue-1"
    )
    replayed = await restarted.publish(
        action, grant.approval_id, workspace, str(remote), "fix/issue-1"
    )
    assert recovered == replayed
    assert await git(git_executable, remote, "rev-parse", "refs/heads/fix/issue-1") == commit_id
    admin = await asyncpg.connect("postgresql://agentos:agentos@localhost:5432/agentos")
    try:
        await admin.execute("DELETE FROM approval_grants WHERE approval_id = $1", grant.approval_id)
        await admin.execute(
            "DELETE FROM effect_records WHERE idempotency_key = $1", action.idempotency_key
        )
    finally:
        await admin.close()
    await engine.dispose()
