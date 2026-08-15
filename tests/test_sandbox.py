from pathlib import Path

import pytest

from agentos_next.m1_contracts import WorkspaceLimits
from agentos_next.sandbox import DockerSandbox


def test_sandbox_requires_digest_and_workspace_boundary(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="sandbox_image_must_be_digest_pinned"):
        DockerSandbox("python:3.12", tmp_path)

    sandbox = DockerSandbox("python@sha256:" + "a" * 64, tmp_path)
    outside = tmp_path.parent
    limits = WorkspaceLimits(
        cpu_cores=1,
        memory_mb=256,
        pids=32,
        disk_mb=512,
        timeout_seconds=5,
    )
    with pytest.raises(PermissionError, match="workspace_boundary_denied"):
        import asyncio

        asyncio.run(sandbox.run(outside, ("true",), limits))
