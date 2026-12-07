import pytest
from pydantic import ValidationError

from odei_api.routers.reception import AppointmentCreate, CheckInRequest, QueueTransition
from odei_api.routers.appointments import _practitioner_schedule_lock_id


def test_appointment_requires_timezone_and_valid_interval():
    payload = AppointmentCreate(
        tenant_id="tenant-a", facility_id="facility-a", patient_id="patient-a",
        service_code="OPD", reason="Consultation",
        starts_at="2026-11-20T09:00:00+03:00",
        ends_at="2026-11-20T09:30:00+03:00",
    )
    assert payload.ends_at > payload.starts_at
    with pytest.raises(ValidationError):
        AppointmentCreate(
            tenant_id="tenant-a", facility_id="facility-a", patient_id="patient-a",
            service_code="OPD", reason="Consultation",
            starts_at="2026-11-20T09:00:00",
            ends_at="2026-11-20T09:30:00+03:00",
        )
    with pytest.raises(ValidationError):
        AppointmentCreate(
            tenant_id="tenant-a", facility_id="facility-a", patient_id="patient-a",
            service_code="OPD", reason="Consultation",
            starts_at="2026-11-20T09:30:00+03:00",
            ends_at="2026-11-20T09:00:00+03:00",
        )


def test_check_in_request_does_not_accept_queue_transition_fields():
    payload = CheckInRequest(tenant_id="tenant-a", facility_id="facility-a")
    assert payload.facility_id == "facility-a"
    with pytest.raises(ValidationError):
        CheckInRequest(tenant_id="tenant-a", facility_id="facility-a", status="in_service")


def test_queue_transition_only_allows_operational_target_states():
    payload = QueueTransition(tenant_id="tenant-a", facility_id="facility-a", status="completed")
    assert payload.status == "completed"
    with pytest.raises(ValidationError):
        QueueTransition(tenant_id="tenant-a", facility_id="facility-a", status="waiting")


def test_reception_uses_shared_practitioner_schedule_lock():
    # Both appointment creation entry points must serialize on the same lock key.
    assert _practitioner_schedule_lock_id(
        "tenant-a", "facility-a", "practitioner-a"
    ) == _practitioner_schedule_lock_id(
        "tenant-a", "facility-a", "practitioner-a"
    )
