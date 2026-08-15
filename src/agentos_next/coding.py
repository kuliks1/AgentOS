from pathlib import Path
from typing import Any, Protocol

import httpx
from pydantic import Field

from agentos_next.contracts import StrictModel


class CodingRequest(StrictModel):
    objective: str = Field(min_length=1)
    workspace_path: Path
    changes: dict[str, str] = {}


class CodingResult(StrictModel):
    status: str
    changed_files: tuple[str, ...] = ()
    provider_metadata: dict[str, Any] = {}


class CodingProvider(Protocol):
    async def execute(self, request: CodingRequest) -> CodingResult: ...


class WorkspaceBoundaryError(PermissionError):
    pass


class FakeCodingProvider:
    """Deterministic provider used for offline tests and replay."""

    async def execute(self, request: CodingRequest) -> CodingResult:
        root = request.workspace_path.resolve(strict=True)
        changed: list[str] = []
        for relative, content in sorted(request.changes.items()):
            target = (root / relative).resolve()
            if not target.is_relative_to(root) or target == root:
                raise WorkspaceBoundaryError("workspace_boundary_denied")
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
            changed.append(target.relative_to(root).as_posix())
        return CodingResult(
            status="COMPLETED",
            changed_files=tuple(changed),
            provider_metadata={"provider": "fake", "deterministic": True},
        )


class OpenHandsRemoteProvider:
    """Narrow adapter for a pinned OpenHands Remote Agent Server deployment."""

    def __init__(self, base_url: str, image_digest: str, client: httpx.AsyncClient) -> None:
        if not image_digest.startswith("sha256:"):
            raise ValueError("openhands_image_must_be_digest_pinned")
        self._base_url = base_url.rstrip("/")
        self._image_digest = image_digest
        self._client = client

    async def execute(self, request: CodingRequest) -> CodingResult:
        response = await self._client.post(
            f"{self._base_url}/api/conversations",
            json={
                "task": request.objective,
                "workspace": str(request.workspace_path),
                "runtime_image": self._image_digest,
            },
        )
        response.raise_for_status()
        payload = response.json()
        return CodingResult(
            status=str(payload["status"]),
            changed_files=tuple(payload.get("changed_files", ())),
            provider_metadata={
                "provider": "openhands-remote",
                "conversation_id": payload.get("conversation_id"),
                "image_digest": self._image_digest,
            },
        )
