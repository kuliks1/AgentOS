import asyncio
from dataclasses import dataclass
from pathlib import Path

from agentos_next.m1_contracts import WorkspaceLimits


class SandboxExecutionError(RuntimeError):
    pass


@dataclass(frozen=True)
class SandboxResult:
    exit_code: int
    stdout: str
    stderr: str


class DockerSandbox:
    def __init__(self, image: str, allowed_workspace_root: Path) -> None:
        if "@sha256:" not in image:
            raise ValueError("sandbox_image_must_be_digest_pinned")
        self._image = image
        self._allowed_root = allowed_workspace_root.resolve(strict=True)

    async def run(
        self,
        workspace: Path,
        command: tuple[str, ...],
        limits: WorkspaceLimits,
        *,
        entrypoint: str | None = None,
    ) -> SandboxResult:
        root = await asyncio.to_thread(workspace.resolve, strict=True)
        if not root.is_relative_to(self._allowed_root):
            raise PermissionError("workspace_boundary_denied")
        args = [
            "docker",
            "run",
            "--rm",
            "--network",
            "none",
            "--read-only",
            "--cap-drop",
            "ALL",
            "--security-opt",
            "no-new-privileges",
            "--user",
            "65532:65532",
            "--cpus",
            str(limits.cpu_cores),
            "--memory",
            f"{limits.memory_mb}m",
            "--pids-limit",
            str(limits.pids),
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=64m",
            "--mount",
            f"type=bind,src={root},dst=/workspace",
            "--workdir",
            "/workspace",
        ]
        if entrypoint is not None:
            args.extend(("--entrypoint", entrypoint))
        args.append(self._image)
        args.extend(command)
        process = await asyncio.create_subprocess_exec(
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            stdout, stderr = await asyncio.wait_for(
                process.communicate(), timeout=limits.timeout_seconds
            )
        except TimeoutError:
            process.kill()
            await process.wait()
            raise SandboxExecutionError("sandbox_timeout") from None
        return SandboxResult(
            exit_code=process.returncode or 0,
            stdout=stdout.decode(errors="replace"),
            stderr=stderr.decode(errors="replace"),
        )
