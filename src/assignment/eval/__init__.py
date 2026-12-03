"""Instructor-side patch evaluation helpers."""

from assignment.eval.harness import (
    EvaluationSpec,
    Report,
    TestStatus,
    evaluate,
    parse_pytest_report,
)
from assignment.task import Task

__all__ = [
    "EvaluationSpec",
    "Report",
    "Task",
    "TestStatus",
    "evaluate",
    "parse_pytest_report",
]
