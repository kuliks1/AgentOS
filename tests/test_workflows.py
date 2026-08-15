from agentos_next.workflows import CodingWorkflow, CodingWorkflowInput


async def test_coding_workflow_has_deterministic_initial_result() -> None:
    coding = CodingWorkflow()
    result = await coding.run(
        CodingWorkflowInput(
            tenant_id="tenant-a",
            project_id="project-a",
            task_id="task",
            run_id="run",
            repository_id="repo",
        )
    )
    assert result.status == "READY"
    assert result.approval_granted is False


async def test_coding_workflow_signals_are_monotonic() -> None:
    coding = CodingWorkflow()
    coding.approve()
    assert coding.status() == "APPROVED"
    coding.cancel()
    assert coding.status() == "CANCELLED"
