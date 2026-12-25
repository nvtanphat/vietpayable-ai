"""Unit tests for approval state machine, optimistic locking, and stale ERP invalidation."""

import pytest

from domain.approval import (
    ApprovalRecord,
    InvalidStateTransitionError,
    InvoiceWorkflowState,
    invalidate_if_erp_changed,
    transition_state,
)


def test_valid_transition_increments_version() -> None:
    state, ver = transition_state(
        InvoiceWorkflowState.READY_FOR_APPROVAL,
        InvoiceWorkflowState.APPROVED,
        expected_version=2,
        actual_version=2,
    )
    assert state == InvoiceWorkflowState.APPROVED
    assert ver == 3


def test_optimistic_lock_mismatch_rejected() -> None:
    with pytest.raises(InvalidStateTransitionError):
        transition_state(
            InvoiceWorkflowState.READY_FOR_APPROVAL,
            InvoiceWorkflowState.APPROVED,
            expected_version=1,
            actual_version=2,
        )


def test_illegal_jump_to_draft_without_approval_rejected() -> None:
    with pytest.raises(InvalidStateTransitionError):
        transition_state(
            InvoiceWorkflowState.NEEDS_REVIEW,
            InvoiceWorkflowState.DRAFT_CREATED,
            expected_version=1,
            actual_version=1,
        )


def test_stale_erp_state_invalidates_approval() -> None:
    rec = ApprovalRecord("INV-1", InvoiceWorkflowState.APPROVED, version=3, erp_snapshot_sha256="old")
    updated = invalidate_if_erp_changed(rec, "new")
    assert updated.state == InvoiceWorkflowState.NEEDS_REVIEW
    assert updated.version == 4
