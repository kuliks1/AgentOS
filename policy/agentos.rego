package agentos.authz

default decision := {"allowed": false, "reason_code": "default_deny"}

decision := {"allowed": true, "reason_code": "scope_allowed", "constraints": {}} if {
    input.request.resource.tenant_id == input.context.tenant_id
    input.request.resource.project_id == input.context.project_id
    input.request.action in input.context.scopes
}

decision := {"allowed": false, "reason_code": "resource_boundary_denied"} if {
    input.request.resource.tenant_id != input.context.tenant_id
}

decision := {"allowed": false, "reason_code": "resource_boundary_denied"} if {
    input.request.resource.project_id != input.context.project_id
}
