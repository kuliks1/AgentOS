from __future__ import annotations

from dataclasses import dataclass
from functools import reduce
from typing import Iterable, FrozenSet


@dataclass(frozen=True)
class PermissionSet:
    source: str
    scopes: FrozenSet[str]


def effective_permissions(permission_sets: Iterable[PermissionSet]) -> FrozenSet[str]:
    """Return least-privilege intersection. Empty input is fail-closed."""
    sets = [p.scopes for p in permission_sets]
    if not sets:
        return frozenset()
    return reduce(frozenset.intersection, sets)


if __name__ == "__main__":
    result = effective_permissions([
        PermissionSet("user", frozenset({"repo.read", "repo.write"})),
        PermissionSet("tenant", frozenset({"repo.read", "repo.write"})),
        PermissionSet("agent", frozenset({"repo.read"})),
    ])
    assert result == frozenset({"repo.read"})
    print(sorted(result))
