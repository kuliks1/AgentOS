import sys
from pathlib import Path

from agentos_next.verification import VerificationCheck, VerificationRunner


async def test_verification_report_requires_all_checks(tmp_path: Path) -> None:
    runner = VerificationRunner(tmp_path)
    report = await runner.run(
        tmp_path,
        (
            VerificationCheck("pass", (sys.executable, "-c", "print('ok')")),
            VerificationCheck("fail", (sys.executable, "-c", "raise SystemExit(2)")),
        ),
        timeout_seconds=5,
    )
    assert report.passed is False
    assert [check.exit_code for check in report.checks] == [0, 2]
