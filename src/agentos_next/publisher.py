import asyncio
import re
from dataclasses import dataclass
from pathlib import Path
from uuid import UUID

from agentos_next.actions import ActionEnvelope, ApprovalStore, GuardPipeline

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
    ) -> None:
        self._guards = guard_pipeline
        self._approvals = approval_store
        self._git = git_executable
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
        self._approvals.consume(approval_id, action)
        commit_id = (await self._git_output(root, "rev-parse", "HEAD")).strip()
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
        self._effects[action.idempotency_key] = result
        return result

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
