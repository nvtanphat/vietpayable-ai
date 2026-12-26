"""Explicit invoice workflow and approval state machine."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum


class InvoiceWorkflowState(StrEnum):
    UPLOADED = "uploaded"
    QUEUED = "queued"
    PROCESSING = "processing"
    NEEDS_REVIEW = "needs_review"
    READY_FOR_APPROVAL = "ready_for_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    DRAFT_CREATED = "draft_created"
    FAILED = "failed"
    CANCELLED = "cancelled"


ALLOWED_TRANSITIONS: dict[InvoiceWorkflowState, set[InvoiceWorkflowState]] = {
    InvoiceWorkflowState.UPLOADED: {InvoiceWorkflowState.QUEUED, InvoiceWorkflowState.CANCELLED},
    InvoiceWorkflowState.QUEUED: {InvoiceWorkflowState.PROCESSING, InvoiceWorkflowState.CANCELLED},
    InvoiceWorkflowState.PROCESSING: {
        InvoiceWorkflowState.NEEDS_REVIEW,
        InvoiceWorkflowState.READY_FOR_APPROVAL,
        InvoiceWorkflowState.FAILED,
    },
    InvoiceWorkflowState.NEEDS_REVIEW: {
        InvoiceWorkflowState.READY_FOR_APPROVAL,
        InvoiceWorkflowState.APPROVED,
        InvoiceWorkflowState.REJECTED,
        InvoiceWorkflowState.CANCELLED,
    },
    InvoiceWorkflowState.READY_FOR_APPROVAL: {
        InvoiceWorkflowState.APPROVED,
        InvoiceWorkflowState.REJECTED,
        InvoiceWorkflowState.NEEDS_REVIEW,
        InvoiceWorkflowState.CANCELLED,
    },
    InvoiceWorkflowState.APPROVED: {
        InvoiceWorkflowState.DRAFT_CREATED,
        InvoiceWorkflowState.NEEDS_REVIEW,  # invalidated on stale ERP state
        InvoiceWorkflowState.REJECTED,
        InvoiceWorkflowState.CANCELLED,
    },
    InvoiceWorkflowState.FAILED: {InvoiceWorkflowState.QUEUED, InvoiceWorkflowState.CANCELLED},
    InvoiceWorkflowState.REJECTED: {InvoiceWorkflowState.NEEDS_REVIEW, InvoiceWorkflowState.QUEUED},
    InvoiceWorkflowState.DRAFT_CREATED: set(),
    InvoiceWorkflowState.CANCELLED: set(),
}


class InvalidStateTransitionError(ValueError):
    """Raised when an illegal workflow transition or stale lock is attempted."""


@dataclass(frozen=True)
class ApprovalRecord:
    invoice_id: str
    state: InvoiceWorkflowState
    version: int
    erp_snapshot_sha256: str


def transition_state(
    current: InvoiceWorkflowState,
    target: InvoiceWorkflowState,
    expected_version: int,
    actual_version: int,
) -> tuple[InvoiceWorkflowState, int]:
    """Validate optimistic lock version and legal state transition."""
    if expected_version != actual_version:
        raise InvalidStateTransitionError(
            f"Optimistic lock mismatch: expected v{expected_version}, got v{actual_version}"
        )
    if target not in ALLOWED_TRANSITIONS[current]:
        raise InvalidStateTransitionError(f"Illegal transition: {current.value} -> {target.value}")
    return target, actual_version + 1


def invalidate_if_erp_changed(record: ApprovalRecord, current_erp_sha256: str) -> ApprovalRecord:
    """Force re-approval when ERP PO/GR state changed after approval."""
    if record.state == InvoiceWorkflowState.APPROVED and record.erp_snapshot_sha256 != current_erp_sha256:
        return ApprovalRecord(
            invoice_id=record.invoice_id,
            state=InvoiceWorkflowState.NEEDS_REVIEW,
            version=record.version + 1,
            erp_snapshot_sha256=current_erp_sha256,
        )
    return record
