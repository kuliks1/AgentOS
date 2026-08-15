import asyncio
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class VerificationCheck:
    name: str
    command: tuple[str, ...]


@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool
    exit_code: int
    stdout: str
    stderr: str


@dataclass(frozen=True)
class VerificationReport:
    passed: bool
    checks: tuple[CheckResult, ...]


class VerificationRunner:
    def __init__(self, allowed_workspace_root: Path) -> None:
        self._allowed_root = allowed_workspace_root.resolve(strict=True)

    async def run(
        self,
        workspace: Path,
        checks: tuple[VerificationCheck, ...],
        timeout_seconds: int,
    ) -> VerificationReport:
        root = await asyncio.to_thread(workspace.resolve, strict=True)
        if not root.is_relative_to(self._allowed_root):
            raise PermissionError("workspace_boundary_denied")
        results: list[CheckResult] = []
        for check in checks:
            if not check.command:
                raise ValueError("verification_command_required")
            process = await asyncio.create_subprocess_exec(
                *check.command,
                cwd=root,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            try:
                stdout, stderr = await asyncio.wait_for(
                    process.communicate(), timeout=timeout_seconds
                )
            except TimeoutError:
                process.kill()
                await process.wait()
                results.append(CheckResult(check.name, False, -1, "", "verification_timeout"))
                continue
            results.append(
                CheckResult(
                    name=check.name,
                    passed=process.returncode == 0,
                    exit_code=process.returncode or 0,
                    stdout=stdout.decode(errors="replace"),
                    stderr=stderr.decode(errors="replace"),
                )
            )
        return VerificationReport(
            passed=bool(results) and all(result.passed for result in results),
            checks=tuple(results),
        )
