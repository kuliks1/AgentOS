import asyncio
import re
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from agentos_next.actions import ActionEnvelope, ApprovalStore, GuardPipeline
from agentos_next.contracts import TenantSecurityContext
from agentos_next.db import SessionFactory
from agentos_next.durable import DurableConflictError, authorize_effect, complete_effect

BRANCH_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,254}$")


class PublishConflictError(RuntimeError):
    pass


@dataclass(frozen=True)
class PublishResult:
    action_hash: str
    remote: str
    branch: str
    commit_id: str


class GitPublisher:
    def __init__(
        self,
        guard_pipeline: GuardPipeline,
        approval_store: ApprovalStore,
        *,
        git_executable: str = "git",
        security_context: TenantSecurityContext | None = None,
    ) -> None:
        self._guards = guard_pipeline
        self._approvals = approval_store
        self._git = git_executable
        self._context = security_context
        self._effects: dict[str, PublishResult] = {}

    async def publish(
        self,
        action: ActionEnvelope,
        approval_id: UUID,
        workspace: Path,
        remote: str,
        branch: str,
    ) -> PublishResult:
        action_hash = action.canonical_hash()
        existing = self._effects.get(action.idempotency_key)
        if existing is not None:
            if existing.action_hash != action_hash:
                raise PublishConflictError("idempotency_key_action_mismatch")
            return existing
        if not BRANCH_PATTERN.fullmatch(branch) or ".." in branch or branch.endswith("/"):
            raise ValueError("invalid_branch")
        root = await asyncio.to_thread(workspace.resolve, strict=True)
        self._guards.require_allowed(action)
        commit_id = (await self._git_output(root, "rev-parse", "HEAD")).strip()
        if self._context is not None:
            if (action.tenant_id, action.project_id) != (
                self._context.tenant_id,
                self._context.project_id,
            ):
                raise PermissionError("publisher_boundary_denied")
            try:
                async with SessionFactory(info={"security_context": self._context}) as session:
                    outcome = await authorize_effect(session, self._context, approval_id, action)
                if outcome is not None:
                    return PublishResult(**outcome)
            except DurableConflictError as exc:
                if str(exc) != "effect_reconciliation_required":
                    raise PublishConflictError(str(exc)) from exc
                remote_commit = await self._remote_commit(root, remote, branch)
                if remote_commit == commit_id:
                    result = PublishResult(action_hash, remote, branch, commit_id)
                    await self._complete_durable(action, result)
                    return result
        else:
            self._approvals.consume(approval_id, action)
        process = await asyncio.create_subprocess_exec(
            self._git,
            "push",
            remote,
            f"HEAD:refs/heads/{branch}",
            cwd=root,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await process.communicate()
        if process.returncode != 0:
            raise RuntimeError(
                "git_publish_failed:" + (stderr or stdout).decode(errors="replace").strip()
            )
        result = PublishResult(action_hash, remote, branch, commit_id)
        if self._context is not None:
            await self._complete_durable(action, result)
        else:
            self._effects[action.idempotency_key] = result
        return result

    async def _complete_durable(self, action: ActionEnvelope, result: PublishResult) -> None:
        assert self._context is not None
        async with SessionFactory(info={"security_context": self._context}) as session:
            await complete_effect(
                session,
                self._context,
                action.idempotency_key,
                {
                    "action_hash": result.action_hash,
                    "remote": result.remote,
                    "branch": result.branch,
                    "commit_id": result.commit_id,
                },
            )

    async def _remote_commit(self, root: Path, remote: str, branch: str) -> str | None:
        output = await self._git_output(root, "ls-remote", remote, f"refs/heads/{branch}")
        return output.split()[0] if output.strip() else None

    async def _git_output(self, root: Path, *args: str) -> str:
        process = await asyncio.create_subprocess_exec(
            self._git,
            *args,
            cwd=root,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await process.communicate()
        if process.returncode != 0:
            raise RuntimeError("git_command_failed:" + stderr.decode(errors="replace").strip())
        return stdout.decode(errors="replace")
