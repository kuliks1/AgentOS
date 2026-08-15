from dataclasses import dataclass

from temporalio import workflow


@dataclass(frozen=True)
class CodingWorkflowInput:
    tenant_id: str
    project_id: str
    task_id: str
    run_id: str
    repository_id: str


@dataclass(frozen=True)
class CodingWorkflowResult:
    run_id: str
    status: str
    approval_granted: bool


@workflow.defn
class CodingWorkflow:
    """Durable M1 lifecycle shell; execution is added through typed activities."""

    def __init__(self) -> None:
        self._cancelled = False
        self._approval_granted = False

    @workflow.signal
    def cancel(self) -> None:
        self._cancelled = True

    @workflow.signal
    def approve(self) -> None:
        self._approval_granted = True

    @workflow.query
    def status(self) -> str:
        if self._cancelled:
            return "CANCELLED"
        if self._approval_granted:
            return "APPROVED"
        return "READY"

    @workflow.run
    async def run(self, workflow_input: CodingWorkflowInput) -> CodingWorkflowResult:
        if self._cancelled:
            status = "CANCELLED"
        else:
            status = "READY"
        return CodingWorkflowResult(
            run_id=workflow_input.run_id,
            status=status,
            approval_granted=self._approval_granted,
        )


@dataclass(frozen=True)
class RoutingWorkflowInput:
    run_id: str
    readiness_status: str


@dataclass(frozen=True)
class RoutingWorkflowResult:
    run_id: str
    status: str


@workflow.defn
class AdaptiveRoutingWorkflow:
    def __init__(self) -> None:
        self._approved = False
        self._input_received = False
        self._cancelled = False

    @workflow.signal
    def approve(self) -> None:
        self._approved = True

    @workflow.signal
    def provide_input(self) -> None:
        self._input_received = True

    @workflow.signal
    def cancel(self) -> None:
        self._cancelled = True

    @workflow.query
    def status(self) -> str:
        if self._cancelled:
            return "CANCELLED"
        if self._approved or self._input_received:
            return "RESUMED"
        return "WAITING"

    @workflow.run
    async def run(self, workflow_input: RoutingWorkflowInput) -> RoutingWorkflowResult:
        if workflow_input.readiness_status == "WAITING_APPROVAL":
            await workflow.wait_condition(lambda: self._approved or self._cancelled)
        elif workflow_input.readiness_status == "WAITING_INPUT":
            await workflow.wait_condition(lambda: self._input_received or self._cancelled)
        status = "CANCELLED" if self._cancelled else "ROUTING"
        return RoutingWorkflowResult(run_id=workflow_input.run_id, status=status)
