"""End-to-end orchestration for sync_lab_results command (D6, D8, R1-R5)."""

from collections.abc import Callable
from uuid import UUID

from django.conf import settings
from django.db import Error as DjangoDbError

from apps.labresults.contracts import (
    BootstrapOutcome,
    IncrementalOutcome,
    LabAuthenticationError,
    LabConfigurationError,
    LabCursorSigningUnavailableError,
    LabSyncError,
    SelectedPatientContext,
)
from apps.labresults.models import LaboratorySyncState
from apps.labresults.services.actors import (
    TechnicalIdentityConflict,
    ensure_laboratory_integration,
    get_laboratory_integration,
)
from apps.labresults.services.bootstrap import bootstrap_patient_context
from apps.labresults.services.checkpoints import load_sync_state
from apps.labresults.services.client import (
    HgproxyLaboratoryClient,
    build_client_config_from_settings,
)
from apps.labresults.services.incremental import sync_patient_context_incremental
from apps.labresults.services.locking import IntegrationAdvisoryLock, LabLockLostError
from apps.labresults.services.preview import preview_patient_context
from apps.labresults.services.reporting import (
    PatientDiagnostic,
    SyncRunReport,
    log_sync_report,
    logger,
)
from apps.labresults.services.selection import select_inpatient_contexts


def _bootstrap_reason(
    outcome: BootstrapOutcome, context: SelectedPatientContext, *, dry_run: bool
) -> str:
    if outcome.status == "pending_coverage":
        if dry_run:
            return outcome.reason_code or "pending_coverage"
        state = load_sync_state(context)
        if state is not None and state.last_source_data_state == "uninitialized":
            return "never_collected"
        return "pending_coverage"
    return outcome.reason_code or outcome.status


def _record_bootstrap_outcome(
    report: SyncRunReport,
    outcome: BootstrapOutcome,
    context: SelectedPatientContext,
    *,
    dry_run: bool,
) -> None:
    report.queried += 1
    reason = _bootstrap_reason(outcome, context, dry_run=dry_run)
    report.reasons[reason] += 1
    report.created_releases += outcome.created_releases
    report.updated_releases += outcome.updated_releases
    report.created_items += outcome.created_items
    report.updated_items += outcome.updated_items
    if outcome.status == "failed":
        report.failed += 1
    elif outcome.status not in ("imported", "updated"):
        report.skipped += 1
    report.patient_diagnostics.append(
        PatientDiagnostic(
            patient_id=context.patient_id, status=outcome.status, reason_code=reason
        )
    )


def _record_incremental_outcome(
    report: SyncRunReport,
    outcome: IncrementalOutcome,
    context: SelectedPatientContext,
) -> None:
    if outcome.status != "not_ready":
        report.queried += 1
    reason = outcome.reason_code or outcome.status
    report.reasons[reason] += 1
    report.created_releases += outcome.created_releases
    report.updated_releases += outcome.updated_releases
    report.created_items += outcome.created_items
    report.updated_items += outcome.updated_items
    if outcome.status == "failed":
        report.failed += 1
    elif outcome.status != "updated":
        report.skipped += 1
    report.patient_diagnostics.append(
        PatientDiagnostic(
            patient_id=context.patient_id, status=outcome.status, reason_code=reason
        )
    )


def _run_context(
    client: HgproxyLaboratoryClient,
    context: SelectedPatientContext,
    *,
    dry_run: bool,
    report: SyncRunReport,
) -> None:
    state = load_sync_state(context)
    if dry_run:
        outcome = preview_patient_context(client, context, state=state)
        if isinstance(outcome, BootstrapOutcome):
            _record_bootstrap_outcome(report, outcome, context, dry_run=True)
        else:
            _record_incremental_outcome(report, outcome, context)
        return

    if state is None or state.phase == LaboratorySyncState.Phase.BOOTSTRAP:
        boot = bootstrap_patient_context(client, context)
        _record_bootstrap_outcome(report, boot, context, dry_run=False)
        return

    inc = sync_patient_context_incremental(client, context)
    _record_incremental_outcome(report, inc, context)


def _abort(report: SyncRunReport, reason_code: str) -> SyncRunReport:
    report.status = "aborted"
    report.abort_reason = reason_code
    report.failed += 1
    report.reasons[reason_code] += 1
    return report


def _execute_locked(
    *,
    lock: IntegrationAdvisoryLock,
    dry_run: bool,
    patient_id: UUID | None,
    client_factory: Callable[[], HgproxyLaboratoryClient] | None,
    report: SyncRunReport,
) -> SyncRunReport:
    lock.assert_held()
    client = (
        client_factory()
        if client_factory is not None
        else HgproxyLaboratoryClient(build_client_config_from_settings())
    )
    if dry_run:
        get_laboratory_integration()
    else:
        ensure_laboratory_integration()

    selection = select_inpatient_contexts(patient_id=patient_id)
    report.selected = len(selection.selected)
    for issue in selection.issues:
        report.failed += 1
        report.reasons[issue.reason_code] += 1
        report.patient_diagnostics.append(
            PatientDiagnostic(
                patient_id=issue.patient_id,
                status="failed",
                reason_code=issue.reason_code,
            )
        )
    if patient_id is not None and not selection.selected and not selection.issues:
        report.skipped += 1
        report.reasons["not_inpatient"] += 1
        report.patient_diagnostics.append(
            PatientDiagnostic(
                patient_id=patient_id, status="skipped", reason_code="not_inpatient"
            )
        )

    for context in selection.selected:
        lock.assert_held()
        _run_context(client, context, dry_run=dry_run, report=report)

    report.status = "completed_with_errors" if report.failed > 0 else "completed"
    return report


def _early_exit_report(status: str, reason: str, *, dry_run: bool) -> SyncRunReport:
    report = SyncRunReport(status=status, dry_run=dry_run)
    report.reasons[reason] += 1
    log_sync_report(report)
    return report


_LOCKED_ABORT_ERRORS = (
    LabSyncError,
    LabLockLostError,
    TechnicalIdentityConflict,
    DjangoDbError,
    OSError,
    ValueError,
    TypeError,
)


def _handle_locked_exception(report: SyncRunReport, exc: Exception) -> SyncRunReport:
    if isinstance(exc, (LabAuthenticationError, LabCursorSigningUnavailableError)):
        report.queried += 1
        return _abort(report, exc.code)
    if isinstance(exc, (LabConfigurationError, LabLockLostError, LabSyncError)):
        return _abort(report, exc.code)
    if isinstance(exc, TechnicalIdentityConflict):
        return _abort(report, "technical_identity_conflict")
    logger.warning(
        "sync_lab_results aborted: unexpected_error type=%s", type(exc).__name__
    )
    return _abort(report, "unexpected_error")


def _run_with_lock(
    lock: IntegrationAdvisoryLock,
    dry_run: bool,
    patient_id: UUID | None,
    client_factory: Callable[[], HgproxyLaboratoryClient] | None,
) -> SyncRunReport:
    report = SyncRunReport(status="running", dry_run=dry_run)
    try:
        return _execute_locked(
            lock=lock,
            dry_run=dry_run,
            patient_id=patient_id,
            client_factory=client_factory,
            report=report,
        )
    except _LOCKED_ABORT_ERRORS as exc:
        return _handle_locked_exception(report, exc)
    finally:
        lock.release()


def run_laboratory_sync(
    *,
    dry_run: bool = False,
    patient_id: UUID | None = None,
    client_factory: Callable[[], HgproxyLaboratoryClient] | None = None,
    lock_factory: Callable[[], IntegrationAdvisoryLock] | None = None,
) -> SyncRunReport:
    """Coordinate settings gate, PG advisory lock, selection, sync, and logging."""
    if not bool(getattr(settings, "LAB_RESULTS_SYNC_ENABLED", False)):
        return _early_exit_report("disabled", "sync_disabled", dry_run=dry_run)
    lock = lock_factory() if lock_factory is not None else IntegrationAdvisoryLock()
    if not lock.acquire():
        return _early_exit_report("already_running", "already_running", dry_run=dry_run)
    report = _run_with_lock(lock, dry_run, patient_id, client_factory)
    log_sync_report(report)
    return report
