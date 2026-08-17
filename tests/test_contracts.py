import pytest
from pydantic import ValidationError

from agentos_next.contracts import ReplaceRange, SurfaceMode, SurfaceOperation


def test_contracts_reject_unknown_fields():
    with pytest.raises(ValidationError):
        SurfaceOperation(mode=SurfaceMode.APPEND, surprise=True)


def test_replace_requires_explicit_range():
    with pytest.raises(ValidationError, match="replace operation requires replace_range"):
        SurfaceOperation(mode=SurfaceMode.REPLACE)


def test_replace_range_must_be_ordered():
    with pytest.raises(ValidationError, match="replace range end precedes start"):
        ReplaceRange(start_seq=3, end_seq=2)
