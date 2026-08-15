from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping


def canonical_json(value: Mapping[str, Any]) -> bytes:
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def action_hash(action: Mapping[str, Any]) -> str:
    return "sha256:" + hashlib.sha256(canonical_json(action)).hexdigest()


def approval_matches(action: Mapping[str, Any], approved_hash: str) -> bool:
    return hashlib.compare_digest(action_hash(action), approved_hash)


if __name__ == "__main__":
    action = {"tool": "git", "action": "push", "resource": "repo/a", "parameters": {"branch": "feature"}}
    approved = action_hash(action)
    assert approval_matches(action, approved)
    changed = {**action, "parameters": {"branch": "main"}}
    assert not approval_matches(changed, approved)
    print(approved)
