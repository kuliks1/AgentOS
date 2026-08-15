from dataclasses import dataclass

import httpx

from agentos_next.config import Settings
from agentos_next.contracts import (
    AuthorizationDecision,
    AuthorizationRequest,
    TenantSecurityContext,
)


@dataclass(frozen=True)
class OpaPolicyClient:
    settings: Settings

    async def authorize(
        self, context: TenantSecurityContext, request: AuthorizationRequest
    ) -> AuthorizationDecision:
        if context.policy_version != self.settings.policy_version:
            return AuthorizationDecision(
                allowed=False,
                reason_code="policy_version_mismatch",
                policy_version=self.settings.policy_version,
            )
        payload = {
            "input": {
                "context": context.model_dump(mode="json"),
                "request": request.model_dump(mode="json"),
            }
        }
        try:
            async with httpx.AsyncClient(
                base_url=str(self.settings.opa_url), timeout=2.0
            ) as client:
                response = await client.post("/v1/data/agentos/authz/decision", json=payload)
                response.raise_for_status()
                result = response.json().get("result")
                if not isinstance(result, dict) or "allowed" not in result:
                    raise ValueError("malformed policy response")
                return AuthorizationDecision(
                    allowed=bool(result["allowed"]),
                    reason_code=str(result.get("reason_code", "policy_decision")),
                    policy_version=self.settings.policy_version,
                    constraints=result.get("constraints", {}),
                )
        except (httpx.HTTPError, ValueError, TypeError):
            if self.settings.opa_fail_open:
                return AuthorizationDecision(
                    allowed=True,
                    reason_code="pdp_unavailable_development_override",
                    policy_version=self.settings.policy_version,
                )
            return AuthorizationDecision(
                allowed=False,
                reason_code="pdp_unavailable",
                policy_version=self.settings.policy_version,
            )
