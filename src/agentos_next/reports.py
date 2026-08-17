import hashlib
import json
from uuid import UUID

from agentos_next.report_contracts import CreateReportRequest, EvidenceReport


def build_report(
    run_id: UUID,
    request: CreateReportRequest,
    *,
    owner: str,
    policy_version: str,
) -> EvidenceReport:
    payload = {
        "run_id": str(run_id),
        "verification_plan_id": str(request.verification_plan_id),
        "title": request.title,
        "summary": request.summary,
        "claims": [claim.model_dump(mode="json") for claim in request.claims],
        "owner": owner,
        "policy_version": policy_version,
    }
    digest = hashlib.sha256(
        json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()
    return EvidenceReport(
        run_id=run_id,
        verification_plan_id=request.verification_plan_id,
        title=request.title,
        summary=request.summary,
        claims=request.claims,
        owner=owner,
        policy_version=policy_version,
        report_hash=digest,
    )
