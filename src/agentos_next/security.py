from datetime import UTC, datetime
from typing import Any

import jwt

from agentos_next.config import Settings
from agentos_next.contracts import Actor, DataPolicy, ExecutionPolicy, TenantSecurityContext


class AuthenticationError(PermissionError):
    pass


def context_from_jwt(
    token: str, settings: Settings, *, request_id: str, trace_id: str
) -> TenantSecurityContext:
    try:
        header = jwt.get_unverified_header(token)
        claims: dict[str, Any] = jwt.decode(
            token,
            settings.jwt_signing_key,
            algorithms=[settings.jwt_algorithm],
            issuer=settings.jwt_issuer,
            audience=settings.jwt_audience,
            options={
                "require": ["exp", "iat", "nbf", "iss", "aud", "sub", "tenant_id", "project_id"]
            },
        )
        issued_at = datetime.fromtimestamp(claims["iat"], UTC)
        not_before = datetime.fromtimestamp(claims["nbf"], UTC)
        expires_at = datetime.fromtimestamp(claims["exp"], UTC)
        return TenantSecurityContext(
            tenant_id=claims["tenant_id"],
            organization_id=claims.get("organization_id"),
            project_id=claims["project_id"],
            actor=Actor(
                type=claims.get("actor_type", "user"),
                id=claims["sub"],
                roles=tuple(claims.get("roles", ())),
            ),
            policy_version=claims.get("policy_version", settings.policy_version),
            scopes=tuple(claims.get("scopes", ())),
            data_policy=DataPolicy(**claims.get("data_policy", {"max_classification": "internal"})),
            execution_policy=ExecutionPolicy(**claims.get("execution_policy", {})),
            request_id=request_id,
            trace_id=trace_id,
            issuer=claims["iss"],
            audience=settings.jwt_audience,
            issued_at=issued_at,
            not_before=not_before,
            expires_at=expires_at,
            key_id=header.get("kid"),
        )
    except (jwt.PyJWTError, KeyError, TypeError, ValueError) as exc:
        raise AuthenticationError("invalid_identity_token") from exc


def enforce_resource_boundary(
    context: TenantSecurityContext, tenant_id: str, project_id: str
) -> None:
    context.assert_active()
    if context.tenant_id != tenant_id or context.project_id != project_id:
        raise PermissionError("resource_boundary_denied")
