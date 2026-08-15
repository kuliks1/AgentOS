from pathlib import Path

import httpx
import pytest

from agentos_next.coding import (
    CodingRequest,
    FakeCodingProvider,
    OpenHandsRemoteProvider,
    WorkspaceBoundaryError,
)


async def test_fake_coder_is_deterministic_and_workspace_bound(tmp_path: Path) -> None:
    provider = FakeCodingProvider()
    result = await provider.execute(
        CodingRequest(
            objective="change file",
            workspace_path=tmp_path,
            changes={"src/example.py": "VALUE = 1\n"},
        )
    )
    assert result.changed_files == ("src/example.py",)
    assert (tmp_path / "src/example.py").read_text(encoding="utf-8") == "VALUE = 1\n"

    with pytest.raises(WorkspaceBoundaryError, match="workspace_boundary_denied"):
        await provider.execute(
            CodingRequest(
                objective="escape",
                workspace_path=tmp_path,
                changes={"../escaped.py": "bad"},
            )
        )


async def test_openhands_adapter_sends_only_narrow_contract(tmp_path: Path) -> None:
    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/conversations"
        return httpx.Response(
            200,
            json={
                "status": "COMPLETED",
                "changed_files": ["fix.py"],
                "conversation_id": "conversation-1",
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        provider = OpenHandsRemoteProvider(
            "http://openhands.local", "sha256:" + "a" * 64, client
        )
        result = await provider.execute(
            CodingRequest(objective="fix", workspace_path=tmp_path)
        )
    assert result.changed_files == ("fix.py",)
    assert result.provider_metadata["conversation_id"] == "conversation-1"
