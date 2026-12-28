from collections import Counter
from typing import Any

from django.contrib import messages
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib.auth.mixins import (
    LoginRequiredMixin,
    PermissionRequiredMixin,
    UserPassesTestMixin,
)
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.db.models import (
    Case,
    DurationField,
    ExpressionWrapper,
    F,
    IntegerField,
    Q,
    When,
)
from django.db.models.functions import ExtractDay
from django.http import HttpRequest, HttpResponseRedirect, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse, reverse_lazy
from django.utils import timezone
from django.utils.decorators import method_decorator
from django.views import View
from django.views.decorators.http import require_http_methods
from django.views.generic import (
    CreateView,
    DeleteView,
    DetailView,
    ListView,
    TemplateView,
    UpdateView,
)

from apps.accounts.services import tag_preferences

# from apps.hospitals.models import Hospital  # Removed for single-hospital refactor
from apps.core.permissions.utils import (
    can_access_patient,
    can_add_patient_tag,
    can_cancel_discharge,
    can_change_patient_personal_data,
    can_edit_admission_data,
    can_edit_discharge_data,
    can_manage_patient_tags,
    can_remove_patient_tag,
    can_view_patient_tags,
)

from .forms import (
    # Status change forms
    AdmitPatientForm,
    AllowedTagForm,
    DeclareDeathForm,
    DischargePatientForm,
    # Edit forms
    EditAdmissionForm,
    EditDischargeForm,
    EmergencyAdmissionForm,
    InternalTransferForm,
    PatientAdmissionForm,
    PatientDischargeForm,
    PatientForm,
    PatientProfileForm,
    PatientRecordNumberForm,
    QuickAdmissionForm,
    QuickDischargeForm,
    QuickRecordNumberUpdateForm,
    SetOutpatientForm,
    WardForm,
)
from .models import (
    AllowedTag,
    Patient,
    PatientAdmission,
    PatientRecordNumber,
    Tag,
    Ward,
)
from .services import (
    tag_assignments,
    tag_catalogue,
    tag_filters,
    tag_policy,
    tag_projection,
    ward_tag_overlay,
)
from .services.patient_identity import RECORD_NUMBER_DELETE_MESSAGE
from .services.tag_assignments import TagAssignmentRejected, TagNotAssociated
from .validators import TEMPORARY_RECORD_PREFIX


def _tag_filter_context(
    request: HttpRequest,
    preference: tag_preferences.TagPreferenceState,
    *,
    page_url: str,
) -> dict[str, Any]:
    """Return the tag-filter context shared by the patient list and the map.

    One selection/default contract serves both surfaces (S7/S8/S9): the same
    resolved state, requester-visible option list, badge-removal links,
    clear/reapply queries and explicit-save destination. Automatic defaults
    stay out of the canonical query so refresh and result links recompute them
    from the retained preference, while manual state keeps round-tripping
    explicitly.
    """
    selection = preference.selection
    query = request.GET
    available_tags = tag_projection.filter_tag_options(request.user)
    reapply_query = tag_filters.effective_query(
        query, tag_filters.TagFilterSelection()
    ).urlencode()
    return {
        "tag_selection": selection,
        "tag_filter_is_manual": selection.is_manual,
        "tag_filter_mode": selection.mode,
        "tag_filter_mode_label": selection.mode_label,
        "tag_filter_state_label": selection.state_label,
        "selected_tag_ids": selection.tag_ids,
        "available_tags": available_tags,
        # Selected identities outside the option list (visible historical rows
        # reached through the explicit lookup) still need a native option so a
        # no-JavaScript resubmit preserves them.
        "available_tag_ids": [tag.tag_id for tag in available_tags],
        "selected_tags": [
            {
                "badge": tag_projection.tag_badge(tag),
                "remove_querystring": tag_filters.remove_tag_query(
                    query, selection, tag.pk
                ),
            }
            for tag in selection.tags
        ],
        "tag_filter_error": preference.error,
        "filter_querystring": tag_filters.encoded_query(query, selection),
        "clear_tags_querystring": tag_filters.manual_empty_query(query, selection),
        "reapply_tags_querystring": reapply_query,
        "tag_preference_next": (
            f"{page_url}?{reapply_query}" if reapply_query else page_url
        ),
        "tag_preference_specialty": preference.specialty,
        "tag_preference_has_saved": preference.has_saved_preference,
        "tag_preference_warning": preference.warning,
        "tag_preference_mode": selection.mode,
        "tag_preference_tags": selection.tag_ids,
    }


class PatientListView(LoginRequiredMixin, PermissionRequiredMixin, ListView):
    """Enhanced patient list view with record number search"""

    model = Patient
    template_name = "patients/patient_list.html"
    context_object_name = "patients"
    paginate_by = 20
    permission_required = "patients.view_patient"

    def get_queryset(self):
        from apps.core.permissions.utils import get_user_accessible_patients

        # Use simplified permission-based filtering (no hospital context)
        queryset = get_user_accessible_patients(self.request.user)
        if queryset is None:
            queryset = super().get_queryset().none()

        # Add optimized select_related and prefetch_related
        queryset = queryset.select_related("created_by")

        # Search functionality
        search_query = self.request.GET.get("q", "").strip()
        if search_query:
            queryset = queryset.filter(
                Q(name__unaccent__icontains=search_query)
                | Q(healthcard_number__icontains=search_query)
                | Q(id_number__icontains=search_query)
                | Q(fiscal_number__icontains=search_query)
                | Q(current_record_number__icontains=search_query)
                | Q(record_numbers__record_number__icontains=search_query)
            ).distinct()

        # Status filter
        status_filter = self.request.GET.get("status")
        if status_filter:
            try:
                status_value = int(status_filter)
                queryset = queryset.filter(status=status_value)
            except (ValueError, TypeError):
                pass

        # Admission status filter
        admission_filter = self.request.GET.get("admission")
        if admission_filter == "admitted":
            queryset = queryset.exclude(current_admission_id__isnull=True)
        elif admission_filter == "not_admitted":
            queryset = queryset.filter(current_admission_id__isnull=True)

        # Explicit manual state wins over the retained specialty preference,
        # which wins over the principal-tag fallback (design D6). Automatic
        # defaults are recomputed on every request and never stored on GET.
        self.tag_preference = tag_preferences.resolve_request_state(
            self.request.user, self.request.GET
        )
        if self.tag_preference.error:
            queryset = queryset.none()
        else:
            queryset = tag_filters.apply_tag_selection(
                queryset, self.tag_preference.selection
            )

        # Apply priority ordering: inpatients first, then outpatients, both alphabetically
        from apps.core.permissions.constants import (
            DISCHARGED,
            EMERGENCY,
            INPATIENT,
            OUTPATIENT,
            TRANSFERRED,
        )

        queryset = queryset.annotate(
            priority=Case(
                When(
                    status__in=[INPATIENT, EMERGENCY, TRANSFERRED], then=1
                ),  # Inpatients first
                When(status__in=[OUTPATIENT, DISCHARGED], then=2),  # Outpatients second
                default=3,
                output_field=IntegerField(),
            )
        ).order_by("priority", "name")

        return queryset

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["search_query"] = self.request.GET.get("q", "")
        context["status_filter"] = self.request.GET.get("status", "")
        context["admission_filter"] = self.request.GET.get("admission", "")
        context["status_choices"] = Patient.Status.choices
        context["wards"] = Ward.objects.filter(is_active=True).order_by("name")

        # Tag filter context (explicit manual state vs initial entry).
        context.update(
            _tag_filter_context(
                self.request,
                self.tag_preference,
                page_url=reverse("patients:patient_list"),
            )
        )
        context["search_remove_querystring"] = tag_filters.query_without(
            self.request.GET, context["tag_selection"], "q"
        )
        context["status_remove_querystring"] = tag_filters.query_without(
            self.request.GET, context["tag_selection"], "status"
        )
        context["admission_remove_querystring"] = tag_filters.query_without(
            self.request.GET, context["tag_selection"], "admission"
        )
        tag_projection.attach_patient_tag_badges(
            context["patients"], actor=self.request.user
        )

        return context


class TemporaryRecordListView(LoginRequiredMixin, UserPassesTestMixin, ListView):
    """Staff-only dashboard of patients pending a definitive record number.

    Management view (design D7): gated by ``is_staff`` instead of a clinical
    permission object. Lists non-deleted patients whose current record number
    still carries the temporary prefix, oldest first, with the pending age
    (whole days since creation) and an aggregate count by creator derived
    from the same queryset.
    """

    model = Patient
    template_name = "patients/temporary_record_list.html"
    context_object_name = "patients"

    def test_func(self) -> bool:
        return self.request.user.is_staff

    def get_queryset(self):
        pending_duration = ExpressionWrapper(
            timezone.now() - F("created_at"),
            output_field=DurationField(),
        )
        return (
            Patient.objects.filter(
                is_deleted=False,
                current_record_number__istartswith=TEMPORARY_RECORD_PREFIX,
            )
            .select_related("created_by")
            .annotate(pending_days=ExtractDay(pending_duration))
            .order_by("created_at")
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        counts = Counter(
            self.object_list.values_list("created_by__username", flat=True)
        )
        context["aggregate_by_creator"] = counts.most_common()
        return context


class PatientDetailView(LoginRequiredMixin, PermissionRequiredMixin, DetailView):
    """Enhanced patient detail view with record tracking"""

    model = Patient
    template_name = "patients/patient_detail.html"
    context_object_name = "patient"
    permission_required = "patients.view_patient"

    def get_object(self):
        # Show deleted patients to admins only
        if self.request.user.is_superuser:
            return get_object_or_404(Patient.all_objects, pk=self.kwargs["pk"])
        else:
            return get_object_or_404(Patient, pk=self.kwargs["pk"])

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        patient = self.get_object()

        # Check permission
        if not can_access_patient(self.request.user, patient):
            raise PermissionDenied("You don't have permission to view this patient.")

        # Add recent events (last 3)
        from apps.events.models import Event
        from apps.events.services import tag_audit_presentation

        recent_events = list(
            Event.objects.filter(patient=patient)
            .select_subclasses()
            .select_related("created_by")
            .order_by("-created_at")[:3]
        )
        tag_audit_presentation.attach_tag_audit_presentations(
            recent_events, viewer=self.request.user
        )
        context["recent_events"] = recent_events

        # Add events count
        context["total_events_count"] = Event.objects.filter(patient=patient).count()

        # Add permission context
        context["can_edit_patient"] = can_change_patient_personal_data(
            self.request.user, patient
        )
        context["can_manage_tags"] = can_manage_patient_tags(self.request.user, patient)
        context["can_view_tags"] = can_view_patient_tags(self.request.user, patient)
        context["patient_tags"] = tag_projection.patient_tag_badges(
            self.request.user, patient
        )

        # Add record number history
        context["record_numbers"] = patient.record_numbers.all().order_by(
            "-effective_date"
        )
        context["current_record"] = patient.record_numbers.filter(
            is_current=True
        ).first()

        # Add admission history
        context["admissions"] = patient.admissions.all().order_by("-admission_datetime")
        context["current_admission"] = patient.get_current_admission()

        # Add wards for status change modals
        context["wards"] = Ward.objects.filter(is_active=True).order_by("name")

        # Add statistics
        context["admission_stats"] = {
            "total_admissions": patient.total_admissions_count,
            "total_days": patient.total_inpatient_days,
            "average_stay": (
                patient.total_inpatient_days / patient.total_admissions_count
                if patient.total_admissions_count > 0
                else 0
            ),
            "is_currently_admitted": patient.is_currently_admitted(),
        }

        return context


class PatientCreateView(LoginRequiredMixin, PermissionRequiredMixin, CreateView):
    model = Patient
    form_class = PatientForm
    template_name = "patients/patient_create.html"
    permission_required = "patients.add_patient"

    def get_form_kwargs(self):
        """Pass form kwargs without hospital record data"""
        kwargs = super().get_form_kwargs()
        # No hospital record data processing needed
        return kwargs

    def get_context_data(self, **kwargs):
        """Add simple context without hospital record forms"""
        context = super().get_context_data(**kwargs)
        context["title"] = "Criar Novo Paciente"
        return context

    def get_success_url(self):
        return reverse_lazy("patients:patient_detail", kwargs={"pk": self.object.pk})

    def form_valid(self, form):
        form.instance.created_by = self.request.user
        form.instance.updated_by = self.request.user
        # Store user for record number audit
        form.current_user = self.request.user

        try:
            response = super().form_valid(form)
        except ValidationError as exc:
            form.add_error(None, str(exc))
            return self.form_invalid(form)

        # Add simple success message
        messages.success(
            self.request, f"Patient {form.instance.name} created successfully."
        )

        return response


class PatientUpdateView(LoginRequiredMixin, PermissionRequiredMixin, UpdateView):
    model = Patient
    form_class = PatientProfileForm
    template_name = "patients/patient_update.html"
    permission_required = "patients.change_patient"

    def get_form_kwargs(self):
        """Pass form kwargs without hospital record data"""
        kwargs = super().get_form_kwargs()
        # Remove initial_record_number for update form
        if "initial" in kwargs:
            kwargs["initial"] = kwargs["initial"].copy()
            kwargs["initial"].pop("initial_record_number", None)
        return kwargs

    def get_context_data(self, **kwargs):
        """Add simple context without hospital record forms"""
        context = super().get_context_data(**kwargs)
        context["title"] = f"Editar Paciente: {self.object.name}"
        return context

    def get_success_url(self):
        return reverse_lazy("patients:patient_detail", kwargs={"pk": self.object.pk})

    def form_valid(self, form):
        form.instance.updated_by = self.request.user

        messages.success(
            self.request, f"Patient {form.instance.name} updated successfully."
        )

        response = super().form_valid(form)
        return response


class PatientDeleteView(LoginRequiredMixin, View):
    """Soft delete patient (administrator only).

    Deletion through the clinical route is restricted to Django admin
    (superuser), matching ``PatientRestoreView``. The check lives inside
    ``post()`` so the route stays POST-only: ``GET`` keeps returning 405 and
    authenticated non-superusers get 403 instead of a login redirect.
    """

    def post(self, request, pk):
        if not request.user.is_superuser:
            raise PermissionDenied(
                "Patient deletion requires administrator privileges."
            )

        patient = get_object_or_404(Patient, pk=pk)

        # Require deletion reason
        reason = request.POST.get("deletion_reason", "").strip()
        if not reason:
            messages.error(request, "Deletion reason is required.")
            return redirect("patients:patient_detail", pk=pk)

        # Soft delete
        patient.delete(deleted_by=request.user, reason=reason)

        messages.success(
            request,
            f"Patient {patient.name} has been marked as deleted. "
            "This action can be reversed by an administrator.",
        )

        return redirect("patients:patient_list")


class PatientRestoreView(LoginRequiredMixin, View):
    """Restore soft-deleted patient (admin only)."""

    @method_decorator(user_passes_test(lambda u: u.is_superuser))
    def post(self, request, pk):
        patient = get_object_or_404(Patient.all_objects.filter(is_deleted=True), pk=pk)

        patient.restore(restored_by=request.user)

        messages.success(request, f"Patient {patient.name} has been restored.")

        return redirect("patients:patient_detail", pk=pk)


# AllowedTag views
class CataloguePermissionRequiredMixin(PermissionRequiredMixin):
    """Require both the Django permission and administrator authority."""

    def has_permission(self) -> bool:
        if not super().has_permission():
            return False
        return tag_policy.is_catalogue_administrator(self.request.user)


class AllowedTagListView(LoginRequiredMixin, ListView):
    model = AllowedTag
    template_name = "patients/tag_list.html"
    context_object_name = "tags"
    paginate_by = 20


class AllowedTagCreateView(
    LoginRequiredMixin, CataloguePermissionRequiredMixin, CreateView
):
    model = AllowedTag
    form_class = AllowedTagForm
    template_name = "patients/tag_form.html"
    success_url = reverse_lazy("patients:tag_list")
    permission_required = "patients.add_allowedtag"

    def form_valid(self, form):
        form.instance.created_by = self.request.user
        form.instance.updated_by = self.request.user
        messages.success(self.request, "Tag created successfully.")
        return super().form_valid(form)


class AllowedTagUpdateView(
    LoginRequiredMixin, CataloguePermissionRequiredMixin, UpdateView
):
    model = AllowedTag
    form_class = AllowedTagForm
    template_name = "patients/tag_form.html"
    success_url = reverse_lazy("patients:tag_list")
    permission_required = "patients.change_allowedtag"

    def form_valid(self, form):
        form.instance.updated_by = self.request.user
        messages.success(self.request, "Tag updated successfully.")
        return super().form_valid(form)


class AllowedTagDeleteView(
    LoginRequiredMixin, CataloguePermissionRequiredMixin, DeleteView
):
    model = AllowedTag
    template_name = "patients/tag_confirm_delete.html"
    success_url = reverse_lazy("patients:tag_list")
    permission_required = "patients.delete_allowedtag"

    def delete(self, request, *args, **kwargs):
        tag = self.get_object()
        tag_catalogue.archive_tag(actor=request.user, tag=tag)
        messages.success(
            request,
            f'Tag "{tag.name}" foi arquivada e pode ser restaurada por um '
            "administrador (permanecerá inativa).",
        )
        return HttpResponseRedirect(self.get_success_url())


# Record Tracking Views

from django.core.paginator import Paginator
from django.views import View


class PatientRecordNumberCreateView(
    LoginRequiredMixin, PermissionRequiredMixin, CreateView
):
    """Create new patient record number"""

    model = PatientRecordNumber
    form_class = PatientRecordNumberForm
    template_name = "patients/record_number_form.html"
    permission_required = "patients.add_patientrecordnumber"

    def dispatch(self, request, *args, **kwargs):
        self.patient = get_object_or_404(Patient, pk=kwargs["patient_id"])
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["patient"] = self.patient
        kwargs["user"] = self.request.user
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["patient"] = self.patient
        return context

    def form_valid(self, form):
        try:
            # Use the patient model method for proper record number update
            record_number = form.cleaned_data["record_number"]
            reason = form.cleaned_data.get("change_reason", "")
            effective_date = form.cleaned_data.get("effective_date", timezone.now())

            self.patient.update_current_record_number(
                record_number=record_number,
                user=self.request.user,
                reason=reason,
                effective_date=effective_date,
            )

            messages.success(
                self.request,
                f"Número de prontuário atualizado para {record_number} com sucesso.",
            )
            return redirect("patients:patient_detail", pk=self.patient.pk)

        except ValidationError as e:
            form.add_error(None, str(e))
            return self.form_invalid(form)


class PatientRecordNumberUpdateView(
    LoginRequiredMixin, PermissionRequiredMixin, UpdateView
):
    """Update existing patient record number"""

    model = PatientRecordNumber
    form_class = PatientRecordNumberForm
    template_name = "patients/record_number_form.html"
    permission_required = "patients.change_patientrecordnumber"

    def dispatch(self, request, *args, **kwargs):
        record = self.get_object()
        if record.invalidated_at is not None:
            raise PermissionDenied("Atribuição invalidada é somente-leitura.")
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["patient"] = self.object.patient
        kwargs["user"] = self.request.user
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["patient"] = self.object.patient
        return context

    def get_success_url(self):
        messages.success(self.request, "Número de prontuário atualizado com sucesso.")
        return reverse("patients:patient_detail", kwargs={"pk": self.object.patient.pk})


class PatientRecordNumberDeleteView(
    LoginRequiredMixin, PermissionRequiredMixin, DeleteView
):
    """Delete patient record number"""

    model = PatientRecordNumber
    template_name = "patients/record_number_confirm_delete.html"
    permission_required = "patients.delete_patientrecordnumber"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["patient"] = self.object.patient
        return context

    def post(self, request, *args, **kwargs):
        """Reject deletion: persisted assignments are immutable history."""
        record = self.get_object()
        messages.error(request, RECORD_NUMBER_DELETE_MESSAGE)
        return redirect("patients:patient_detail", pk=record.patient.pk)


class QuickRecordNumberUpdateView(LoginRequiredMixin, PermissionRequiredMixin, View):
    """Quick record number update via AJAX/form submission"""

    permission_required = "patients.add_patientrecordnumber"

    def post(self, request, patient_id):
        patient = get_object_or_404(Patient, pk=patient_id)
        form = QuickRecordNumberUpdateForm(request.POST)

        if form.is_valid():
            try:
                record_number = form.cleaned_data["record_number"]
                reason = form.cleaned_data.get("change_reason", "Atualização rápida")

                patient.update_current_record_number(
                    record_number=record_number, user=request.user, reason=reason
                )

                messages.success(
                    request, f"Prontuário atualizado para {record_number}."
                )

            except ValidationError as e:
                messages.error(request, f"Erro ao atualizar prontuário: {e!s}")
        else:
            details = " ".join(
                str(message)
                for field_errors in form.errors.values()
                for message in field_errors
            )
            messages.error(
                request,
                f"Dados inválidos para atualização do prontuário. {details}".strip(),
            )

        return redirect("patients:patient_detail", pk=patient_id)


class PatientAdmissionCreateView(
    LoginRequiredMixin, PermissionRequiredMixin, CreateView
):
    """Create new patient admission"""

    model = PatientAdmission
    form_class = PatientAdmissionForm
    template_name = "patients/admission_form.html"
    permission_required = "patients.add_patientadmission"

    def dispatch(self, request, *args, **kwargs):
        self.patient = get_object_or_404(Patient, pk=kwargs["patient_id"])
        return super().dispatch(request, *args, **kwargs)

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["patient"] = self.patient
        kwargs["user"] = self.request.user
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["patient"] = self.patient
        return context

    def form_valid(self, form):
        try:
            # Use the patient model method for proper admission
            self.patient.admit_patient(
                admission_datetime=form.cleaned_data["admission_datetime"],
                admission_type=form.cleaned_data["admission_type"],
                user=self.request.user,
                ward=form.cleaned_data.get("ward"),
                initial_bed=form.cleaned_data.get("initial_bed", ""),
                admission_diagnosis=form.cleaned_data.get("admission_diagnosis", ""),
            )

            messages.success(
                self.request, "Paciente internado com sucesso. Admissão registrada."
            )
            return redirect("patients:patient_detail", pk=self.patient.pk)

        except ValidationError as e:
            form.add_error(None, str(e))
            return self.form_invalid(form)


class PatientAdmissionUpdateView(
    LoginRequiredMixin, PermissionRequiredMixin, UpdateView
):
    """Update existing patient admission"""

    model = PatientAdmission
    form_class = PatientAdmissionForm
    template_name = "patients/admission_form.html"
    permission_required = "patients.change_patientadmission"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["patient"] = self.object.patient
        kwargs["user"] = self.request.user
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["patient"] = self.object.patient
        return context

    def get_success_url(self):
        messages.success(self.request, "Internação atualizada com sucesso.")
        return reverse("patients:patient_detail", kwargs={"pk": self.object.patient.pk})


class PatientDischargeView(LoginRequiredMixin, PermissionRequiredMixin, UpdateView):
    """Discharge patient by updating admission record"""

    model = PatientAdmission
    form_class = PatientDischargeForm
    template_name = "patients/discharge_form.html"
    permission_required = "patients.change_patientadmission"

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        kwargs["user"] = self.request.user
        return kwargs

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["patient"] = self.object.patient
        context["admission"] = self.object
        return context

    def form_valid(self, form):
        try:
            # Use the patient model method for proper discharge
            discharge_datetime = form.cleaned_data["discharge_datetime"]
            discharge_type = form.cleaned_data["discharge_type"]

            self.object.patient.discharge_patient(
                discharge_datetime=discharge_datetime,
                discharge_type=discharge_type,
                user=self.request.user,
                final_bed=form.cleaned_data.get("final_bed", ""),
                discharge_diagnosis=form.cleaned_data.get("discharge_diagnosis", ""),
            )

            messages.success(
                self.request,
                f"Paciente recebeu alta com sucesso. Tipo: {form.cleaned_data['discharge_type']}",
            )
            return redirect("patients:patient_detail", pk=self.object.patient.pk)

        except ValidationError as e:
            form.add_error(None, str(e))
            return self.form_invalid(form)


class QuickAdmissionView(LoginRequiredMixin, PermissionRequiredMixin, View):
    """Quick admission via form submission"""

    permission_required = "patients.add_patientadmission"

    def post(self, request, patient_id):
        patient = get_object_or_404(Patient, pk=patient_id)
        form = QuickAdmissionForm(request.POST)

        if form.is_valid():
            try:
                admission = patient.admit_patient(
                    admission_datetime=timezone.now(),
                    admission_type=form.cleaned_data["admission_type"],
                    user=request.user,
                    initial_bed=form.cleaned_data.get("initial_bed", ""),
                    admission_diagnosis=form.cleaned_data.get(
                        "admission_diagnosis", ""
                    ),
                )

                messages.success(
                    request,
                    f"Paciente internado rapidamente. Tipo: {admission.get_admission_type_display()}",
                )

            except ValidationError as e:
                messages.error(request, f"Erro na internação: {e!s}")
        else:
            messages.error(request, "Dados inválidos para internação.")

        return redirect("patients:patient_detail", pk=patient_id)


class QuickDischargeView(LoginRequiredMixin, PermissionRequiredMixin, View):
    """Quick discharge via form submission"""

    permission_required = "patients.change_patientadmission"

    def post(self, request, admission_id):
        import logging

        logger = logging.getLogger(__name__)

        logger.info(
            f"QuickDischargeView: Starting discharge for admission {admission_id}"
        )
        logger.info(f"QuickDischargeView: POST data: {request.POST}")

        admission = get_object_or_404(PatientAdmission, pk=admission_id)
        logger.info(
            f"QuickDischargeView: Found admission for patient {admission.patient.name}"
        )

        form = QuickDischargeForm(request.POST)
        logger.info(f"QuickDischargeView: Form is_valid: {form.is_valid()}")

        if form.is_valid():
            logger.info(f"QuickDischargeView: Form cleaned_data: {form.cleaned_data}")
            try:
                logger.info("QuickDischargeView: Calling discharge_patient method")
                admission.patient.discharge_patient(
                    discharge_datetime=timezone.now(),
                    discharge_type=form.cleaned_data["discharge_type"],
                    user=request.user,
                    discharge_diagnosis=form.cleaned_data.get(
                        "discharge_diagnosis", ""
                    ),
                )
                logger.info(
                    "QuickDischargeView: discharge_patient completed successfully"
                )

                messages.success(
                    request,
                    f"Alta rápida registrada. Tipo: {form.cleaned_data['discharge_type']}",
                )

            except ValidationError as e:
                logger.error(
                    f"QuickDischargeView: ValidationError in discharge_patient: {e!s}"
                )
                messages.error(request, f"Erro na alta: {e!s}")
            except Exception as e:
                logger.error(
                    f"QuickDischargeView: Unexpected error in discharge_patient: {e!s}"
                )
                messages.error(request, f"Erro inesperado: {e!s}")
        else:
            logger.error(
                f"QuickDischargeView: Form validation failed. Errors: {form.errors}"
            )
            messages.error(request, "Dados inválidos para alta.")

        logger.info(
            f"QuickDischargeView: Redirecting to patient_detail for patient {admission.patient.pk}"
        )
        return redirect("patients:patient_detail", pk=admission.patient.pk)


# API Views


class PatientRecordNumbersAPIView(LoginRequiredMixin, View):
    """API view for patient record numbers"""

    def get(self, request, patient_id):
        patient = get_object_or_404(Patient, pk=patient_id)

        # Check permissions
        if not request.user.has_perm("patients.view_patientrecordnumber"):
            return JsonResponse({"error": "Permission denied"}, status=403)

        records = patient.record_numbers.all().order_by("-effective_date")

        data = {
            "patient_id": str(patient.pk),
            "patient_name": patient.name,
            "current_record_number": patient.current_record_number,
            "gender": patient.gender,
            "gender_display": patient.get_gender_display(),
            "records": [],
        }

        for record in records:
            data["records"].append(
                {
                    "id": str(record.pk),
                    "record_number": record.record_number,
                    "is_current": record.is_current,
                    "previous_record_number": record.previous_record_number,
                    "change_reason": record.change_reason,
                    "effective_date": record.effective_date.isoformat(),
                    "created_at": record.created_at.isoformat(),
                    "created_by": record.created_by.get_full_name()
                    or record.created_by.username,
                }
            )

        return JsonResponse(data)


def _serialize_admission_discharge(admission):
    """Serialize discharge fields for admission API payloads."""
    return {
        "discharge_datetime": admission.discharge_datetime.isoformat(),
        "discharge_type": admission.discharge_type,
        "discharge_type_display": admission.get_discharge_type_display(),
        "final_bed": admission.final_bed,
        "discharge_diagnosis": admission.discharge_diagnosis,
        "discharged_by": (
            admission.discharged_by.get_full_name() or admission.discharged_by.username
        )
        if admission.discharged_by
        else None,
        "stay_duration_days": admission.stay_duration_days,
        "stay_duration_hours": admission.stay_duration_hours,
    }


class PatientAdmissionsAPIView(LoginRequiredMixin, View):
    """API view for patient admissions"""

    def get(self, request, patient_id):
        patient = get_object_or_404(Patient, pk=patient_id)

        # Check permissions
        if not request.user.has_perm("patients.view_patientadmission"):
            return JsonResponse({"error": "Permission denied"}, status=403)

        admissions = patient.admissions.select_related(
            "created_by", "discharged_by"
        ).order_by("-admission_datetime")

        data = {
            "patient_id": str(patient.pk),
            "patient_name": patient.name,
            "gender": patient.gender,
            "gender_display": patient.get_gender_display(),
            "is_currently_admitted": patient.is_currently_admitted(),
            "current_admission_id": str(patient.current_admission_id)
            if patient.current_admission_id
            else None,
            "total_admissions": patient.total_admissions_count,
            "total_inpatient_days": patient.total_inpatient_days,
            "admissions": [],
        }

        for admission in admissions:
            admission_data = {
                "id": str(admission.pk),
                "admission_datetime": admission.admission_datetime.isoformat(),
                "admission_type": admission.admission_type,
                "admission_type_display": admission.get_admission_type_display(),
                "initial_bed": admission.initial_bed,
                "admission_diagnosis": admission.admission_diagnosis,
                "is_active": admission.is_active,
                "created_by": admission.created_by.get_full_name()
                or admission.created_by.username,
            }

            if admission.discharge_datetime:
                admission_data.update(_serialize_admission_discharge(admission))
            else:
                # Calculate current duration for active admission
                current_duration = admission.calculate_current_duration()
                if current_duration:
                    admission_data["current_duration"] = current_duration

            data["admissions"].append(admission_data)

        return JsonResponse(data)


class RecordNumberLookupAPIView(LoginRequiredMixin, View):
    """API view for looking up patients by record number"""

    def get(self, request, record_number):
        if not request.user.has_perm("patients.view_patient"):
            return JsonResponse({"error": "Permission denied"}, status=403)
        from apps.patients.services.record_identity.expressions import (
            record_identity_key_expression,
        )
        from apps.patients.services.record_identity.normalization import (
            KIND_VOIDED,
            parse_record_number,
        )

        parsed = parse_record_number(record_number)
        if parsed.kind == KIND_VOIDED:
            return JsonResponse({"found": False})
        identity = parsed.identity_key
        rows = list(
            PatientRecordNumber.objects.annotate(
                identity=record_identity_key_expression()
            )
            .filter(identity=identity, invalidated_at__isnull=True)
            .select_related("patient")
            .order_by("-is_current", "effective_date")
        )
        patient_ids = {row.patient_id for row in rows}
        if not rows:
            return JsonResponse({"found": False})
        if len(patient_ids) > 1:
            return JsonResponse(
                {"found": False, "error": "record_collision"}, status=409
            )
        chosen = rows[0]
        patient = chosen.patient
        if chosen.is_current:
            data = {
                "found": True,
                "patient": {
                    "id": str(patient.pk),
                    "name": patient.name,
                    "current_record_number": patient.current_record_number,
                    "gender": patient.gender,
                    "gender_display": patient.get_gender_display(),
                    "status": patient.get_status_display(),
                    "is_currently_admitted": patient.is_currently_admitted(),
                    "bed": patient.bed,
                },
            }
        else:
            data = {
                "found": True,
                "is_historical": True,
                "patient": {
                    "id": str(patient.pk),
                    "name": patient.name,
                    "current_record_number": patient.current_record_number,
                    "historical_record_number": record_number,
                    "gender": patient.gender,
                    "gender_display": patient.get_gender_display(),
                    "status": patient.get_status_display(),
                },
            }
        return JsonResponse(data)


class AdmissionDetailAPIView(LoginRequiredMixin, View):
    """API view for admission details"""

    def get(self, request, admission_id):
        admission = get_object_or_404(
            PatientAdmission.objects.select_related("patient", "discharged_by"),
            pk=admission_id,
        )

        # Check permissions
        if not request.user.has_perm("patients.view_patientadmission"):
            return JsonResponse({"error": "Permission denied"}, status=403)

        data = {
            "id": str(admission.pk),
            "patient": {
                "id": str(admission.patient.pk),
                "name": admission.patient.name,
            },
            "admission_datetime": admission.admission_datetime.isoformat(),
            "admission_type": admission.admission_type,
            "admission_type_display": admission.get_admission_type_display(),
            "initial_bed": admission.initial_bed,
            "admission_diagnosis": admission.admission_diagnosis,
            "is_active": admission.is_active,
        }

        if admission.discharge_datetime:
            data.update(_serialize_admission_discharge(admission))
        else:
            current_duration = admission.calculate_current_duration()
            if current_duration:
                data["current_duration"] = current_duration

        return JsonResponse(data)


class PatientSearchAPIView(LoginRequiredMixin, View):
    """Enhanced patient search API with record number support"""

    def get(self, request):
        # Check permissions
        if not request.user.has_perm("patients.view_patient"):
            return JsonResponse({"error": "Permission denied"}, status=403)

        query = request.GET.get("q", "").strip()
        page = int(request.GET.get("page", 1))
        per_page = int(request.GET.get("per_page", 20))

        if not query:
            return JsonResponse({"results": [], "total": 0, "page": page})

        # Search in multiple fields including record numbers
        patients = (
            Patient.objects.filter(
                Q(name__unaccent__icontains=query)
                | Q(healthcard_number__icontains=query)
                | Q(id_number__icontains=query)
                | Q(fiscal_number__icontains=query)
                | Q(current_record_number__icontains=query)
                | Q(record_numbers__record_number__icontains=query)
            )
            .distinct()
            .order_by("name")
        )

        # Pagination
        paginator = Paginator(patients, per_page)
        page_obj = paginator.get_page(page)

        results = []
        for patient in page_obj:
            results.append(
                {
                    "id": str(patient.pk),
                    "name": patient.name,
                    "current_record_number": patient.current_record_number,
                    "gender": patient.gender,
                    "gender_display": patient.get_gender_display(),
                    "status": patient.get_status_display(),
                    "is_currently_admitted": patient.is_currently_admitted(),
                    "bed": patient.bed,
                    "healthcard_number": patient.healthcard_number,
                    "phone": patient.phone,
                }
            )

        data = {
            "results": results,
            "total": paginator.count,
            "page": page,
            "total_pages": paginator.num_pages,
            "has_next": page_obj.has_next(),
            "has_previous": page_obj.has_previous(),
        }

        return JsonResponse(data)


# Ward Management Views


class WardListView(LoginRequiredMixin, ListView):
    """View for listing all wards"""

    model = Ward
    template_name = "patients/ward_list.html"
    context_object_name = "wards"
    paginate_by = 20

    def get_queryset(self):
        return Ward.objects.filter(is_active=True).order_by("name")


class WardDetailView(LoginRequiredMixin, DetailView):
    """View for ward details with current patients"""

    model = Ward
    template_name = "patients/ward_detail.html"
    context_object_name = "ward"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        ward = self.get_object()
        current_patients = list(
            ward.patients.filter(
                status__in=[Patient.Status.INPATIENT, Patient.Status.EMERGENCY]
            ).order_by("name")
        )
        tag_projection.attach_patient_tag_badges(
            current_patients, actor=self.request.user
        )
        context["current_patients"] = current_patients
        context["recent_admissions"] = ward.admissions.filter(is_active=True).order_by(
            "-admission_datetime"
        )[:10]
        return context


class WardCreateView(LoginRequiredMixin, CreateView):
    """View for creating new wards"""

    model = Ward
    form_class = WardForm
    template_name = "patients/ward_form.html"
    success_url = reverse_lazy("patients:ward_list")

    def form_valid(self, form):
        form.instance.created_by = self.request.user
        form.instance.updated_by = self.request.user
        return super().form_valid(form)


class WardUpdateView(LoginRequiredMixin, UpdateView):
    """View for updating existing wards"""

    model = Ward
    form_class = WardForm
    template_name = "patients/ward_form.html"
    success_url = reverse_lazy("patients:ward_list")

    def form_valid(self, form):
        form.instance.updated_by = self.request.user
        return super().form_valid(form)


# Status Change Views


class PatientStatusChangeView(LoginRequiredMixin, View):
    """Base view for patient status changes"""

    def get_patient(self, pk):
        """Get patient and check permissions"""
        patient = get_object_or_404(Patient, pk=pk)
        if not can_access_patient(self.request.user, patient):
            raise PermissionDenied(
                "Você não tem permissão para alterar o status deste paciente"
            )
        return patient

    def post(self, request, pk):
        patient = self.get_patient(pk)
        return self.handle_status_change(request, patient)

    def handle_status_change(self, request, patient):
        """Override in subclasses"""
        raise NotImplementedError

    def _close_admission_or_set_status(
        self,
        request,
        patient,
        *,
        target_status,
        discharge_datetime,
        discharge_type,
        reason="",
    ):
        """Close active admission or update status and clear inpatient fields."""
        with transaction.atomic():
            if current_admission := patient.get_current_admission():
                patient.discharge_patient(
                    discharge_datetime=discharge_datetime,
                    discharge_type=discharge_type,
                    user=request.user,
                    final_bed=(
                        patient.bed
                        or current_admission.final_bed
                        or current_admission.initial_bed
                    ),
                    discharge_diagnosis=reason,
                )
            else:
                patient.status = target_status
                patient.bed = ""
                patient.ward = None
                patient.current_admission_id = None
                patient.updated_by = request.user
                patient.save()


class AdmitPatientView(PatientStatusChangeView):
    """Change patient status to inpatient"""

    def handle_status_change(self, request, patient):
        form = AdmitPatientForm(request.POST)

        if form.is_valid():
            try:
                # Create admission record using patient.admit_patient method
                patient.admit_patient(
                    admission_datetime=form.cleaned_data["admission_datetime"],
                    admission_type=form.cleaned_data["admission_type"],
                    user=request.user,
                    ward=form.cleaned_data["ward"],
                    initial_bed=form.cleaned_data.get("bed", ""),
                    admission_diagnosis=form.cleaned_data.get("reason", ""),
                )

                # Update patient bed from form
                patient.bed = form.cleaned_data.get("bed", "")
                patient.updated_by = request.user
                patient.save()

                messages.success(
                    request, f"Paciente {patient.name} foi internado com sucesso."
                )
            except ValidationError as e:
                messages.error(request, f"Erro na internação: {e!s}")
        else:
            messages.error(request, "Dados inválidos para internação.")

        return redirect("patients:patient_detail", pk=patient.pk)


class DischargePatientView(PatientStatusChangeView):
    """Change patient status to discharged"""

    def handle_status_change(self, request, patient):
        form = DischargePatientForm(request.POST)

        if form.is_valid():
            try:
                # Discharge patient using patient.discharge_patient method
                patient.discharge_patient(
                    discharge_datetime=form.cleaned_data["discharge_datetime"],
                    discharge_type=form.cleaned_data["discharge_type"],
                    user=request.user,
                    final_bed=patient.bed,  # Use current bed as final bed
                    discharge_diagnosis=form.cleaned_data.get("discharge_reason", ""),
                )

                # Update patient fields
                patient.bed = ""
                patient.updated_by = request.user
                patient.save()

                messages.success(
                    request, f"Paciente {patient.name} recebeu alta com sucesso."
                )
            except ValidationError as e:
                messages.error(request, f"Erro na alta: {e!s}")
        else:
            messages.error(request, "Dados inválidos para alta.")

        return redirect("patients:patient_detail", pk=patient.pk)


class EmergencyAdmissionView(PatientStatusChangeView):
    """Change patient status to emergency"""

    def handle_status_change(self, request, patient):
        form = EmergencyAdmissionForm(request.POST)

        if form.is_valid():
            try:
                # Update patient status for emergency
                patient.status = Patient.Status.EMERGENCY
                if form.cleaned_data.get("ward"):
                    patient.ward = form.cleaned_data["ward"]
                patient.bed = form.cleaned_data.get("bed", "")
                patient.updated_by = request.user
                patient.save()

                messages.success(
                    request, f"Paciente {patient.name} foi admitido em emergência."
                )
            except ValidationError as e:
                messages.error(request, f"Erro na admissão de emergência: {e!s}")
        else:
            messages.error(request, "Dados inválidos para admissão de emergência.")

        return redirect("patients:patient_detail", pk=patient.pk)


class TransferPatientView(PatientStatusChangeView):
    """Handle internal ward/bed transfers"""

    def handle_status_change(self, request, patient):
        form = InternalTransferForm(request.POST)

        if form.is_valid():
            try:
                # Store old location for event description
                old_ward = patient.ward.name if patient.ward else "Sem ala definida"
                old_bed = patient.bed or "Sem leito"
                old_location = f"{old_ward} - {old_bed}"

                new_ward = form.cleaned_data["ward"]
                new_bed = (form.cleaned_data.get("bed") or "").strip()
                new_bed_display = new_bed or "Sem leito"
                new_location = f"{new_ward.name} - {new_bed_display}"

                # Update patient location (keep status as INPATIENT)
                patient.ward = new_ward
                patient.bed = new_bed
                patient.updated_by = request.user
                patient.save()

                # Update current admission if exists
                current_admission = patient.get_current_admission()
                if current_admission:
                    current_admission.ward = new_ward
                    current_admission.final_bed = new_bed
                    current_admission.updated_by = request.user
                    current_admission.save()

                # Create timeline event
                from apps.events.models import Event

                Event.objects.create(
                    patient=patient,
                    event_type=Event.TRANSFER_EVENT,
                    description=f"Transferência interna: {old_location} → {new_location}\nMotivo: {form.cleaned_data['transfer_reason']}",
                    event_datetime=timezone.now(),
                    created_by=request.user,
                    updated_by=request.user,
                )

                messages.success(
                    request,
                    f"Paciente {patient.name} foi transferido para {new_ward.abbreviation} - {new_bed_display}.",
                )
            except ValidationError as e:
                messages.error(request, f"Erro na transferência: {e!s}")
        else:
            messages.error(request, "Dados inválidos para transferência.")

        return redirect("patients:patient_detail", pk=patient.pk)


class DeclareDeathView(PatientStatusChangeView):
    """Change patient status to deceased"""

    def handle_status_change(self, request, patient):
        from apps.core.permissions.utils import can_change_patient_status

        # Check if user can declare death (doctors/residents only)
        if not can_change_patient_status(
            request.user, patient, Patient.Status.DECEASED
        ):
            messages.error(request, "Você não tem permissão para declarar óbito.")
            return redirect("patients:patient_detail", pk=patient.pk)

        form = DeclareDeathForm(request.POST)

        if form.is_valid():
            try:
                self._close_admission_or_set_status(
                    request,
                    patient,
                    target_status=Patient.Status.DECEASED,
                    discharge_datetime=form.cleaned_data["death_time"],
                    discharge_type=PatientAdmission.DischargeType.DEATH,
                    reason=form.cleaned_data.get("reason", ""),
                )

                messages.success(request, f"Óbito de {patient.name} foi declarado.")
            except ValidationError as e:
                messages.error(request, f"Erro na declaração de óbito: {e!s}")
        else:
            messages.error(request, "Dados inválidos para declaração de óbito.")

        return redirect("patients:patient_detail", pk=patient.pk)


class SetOutpatientView(PatientStatusChangeView):
    """Change patient status to outpatient"""

    def handle_status_change(self, request, patient):
        form = SetOutpatientForm(request.POST)

        if form.is_valid():
            try:
                self._close_admission_or_set_status(
                    request,
                    patient,
                    target_status=Patient.Status.OUTPATIENT,
                    discharge_datetime=timezone.now(),
                    discharge_type=PatientAdmission.DischargeType.ADMINISTRATIVE,
                    reason=form.cleaned_data.get("reason", ""),
                )

                messages.success(
                    request,
                    f"Paciente {patient.name} foi definido para acompanhamento ambulatorial.",
                )
            except ValidationError as e:
                messages.error(request, f"Erro na alteração para ambulatorial: {e!s}")
        else:
            messages.error(request, "Dados inválidos para status ambulatorial.")

        return redirect("patients:patient_detail", pk=patient.pk)


# Tag Management Views


def _patient_tags_payload(actor: Any, patient: Patient) -> list[dict[str, object]]:
    """Serialize the caller's requester-visible associations for the tag views.

    Hidden associations are dropped before serialization: the AJAX responses
    must not become a way to read another team's restricted metadata.
    """
    return [
        {
            "id": str(badge.association_id),
            "name": badge.name,
            "color": badge.color,
            "allowed_tag_id": badge.tag_id,
            "state": badge.state,
            "state_label": badge.state_label,
        }
        for badge in tag_projection.patient_tag_badges(actor, patient)
    ]


class PatientTagAddView(LoginRequiredMixin, PermissionRequiredMixin, View):
    """Add tag to patient via AJAX"""

    permission_required = "patients.change_patient"

    def post(self, request, patient_id):
        patient = get_object_or_404(Patient, pk=patient_id)

        # Enhanced permission check using new utility functions
        if not can_manage_patient_tags(request.user, patient):
            return JsonResponse(
                {"error": "Você não tem permissão para gerenciar tags deste paciente"},
                status=403,
            )

        tag_id = request.POST.get("tag_id")
        if not tag_id:
            return JsonResponse({"error": "ID da tag é obrigatório"}, status=400)

        # AllowedTag.pk is an integer; a non-integer body value is a
        # malformed request, not a missing resource.
        try:
            tag_pk = int(tag_id)
        except (TypeError, ValueError):
            return JsonResponse({"error": "ID da tag inválido"}, status=400)

        # Resolved outside the broad except so a nonexistent AllowedTag id
        # yields the domain 404 instead of a swallowed Http404 (500).
        allowed_tag = get_object_or_404(AllowedTag, pk=tag_pk)

        # Enhanced permission check for adding specific tag
        if not can_add_patient_tag(request.user, patient, allowed_tag):
            return JsonResponse(
                {"error": "Não é possível adicionar esta tag ao paciente"},
                status=400,
            )

        # Get notes from request
        notes = request.POST.get("notes", "")

        try:
            tag_assignments.assign_tag(
                actor=request.user,
                patient=patient,
                tag=allowed_tag,
                notes=notes,
            )

            return JsonResponse(
                {
                    "success": True,
                    "message": f'Tag "{allowed_tag.name}" adicionada com sucesso',
                    "tags": _patient_tags_payload(request.user, patient),
                }
            )

        except (TagAssignmentRejected, PermissionDenied):
            # Duplicate, lifecycle or authority race: nothing was written.
            return JsonResponse(
                {"error": "Não é possível adicionar esta tag ao paciente"},
                status=400,
            )

        except Exception as e:
            import logging

            logger = logging.getLogger("patients.tags")
            logger.error(
                f"Error adding tag to patient {patient.pk} by user "
                f"{request.user.username}: {e!s}"
            )
            return JsonResponse({"error": "Erro interno do servidor"}, status=500)


class PatientTagRemoveView(LoginRequiredMixin, PermissionRequiredMixin, View):
    """Remove tag from patient via AJAX"""

    permission_required = "patients.change_patient"

    def post(self, request, patient_id, tag_id):
        patient = get_object_or_404(Patient, pk=patient_id)
        tag = get_object_or_404(Tag, pk=tag_id, patient=patient)

        # Enhanced permission check using new utility functions
        if not can_remove_patient_tag(request.user, patient, tag):
            return JsonResponse(
                {"error": "Você não tem permissão para remover esta tag do paciente"},
                status=403,
            )

        tag_name = tag.allowed_tag.name

        try:
            tag_assignments.remove_tag(
                actor=request.user, patient=patient, association=tag
            )

            return JsonResponse(
                {
                    "success": True,
                    "message": f'Tag "{tag_name}" removida com sucesso',
                    "tags": _patient_tags_payload(request.user, patient),
                }
            )

        except TagNotAssociated:
            return JsonResponse({"error": "Tag não encontrada"}, status=404)

        except PermissionDenied:
            return JsonResponse(
                {"error": "Você não tem permissão para remover esta tag do paciente"},
                status=403,
            )

        except TagAssignmentRejected:
            return JsonResponse({"error": "Erro interno do servidor"}, status=500)

        except Exception as e:
            import logging

            logger = logging.getLogger("patients.tags")
            logger.error(
                f"Error removing tag from patient {patient.pk} by user "
                f"{request.user.username}: {e!s}"
            )
            return JsonResponse({"error": "Erro interno do servidor"}, status=500)


class PatientTagRemoveAllView(LoginRequiredMixin, PermissionRequiredMixin, View):
    """Remove all tags from patient via AJAX"""

    permission_required = "patients.change_patient"

    def post(self, request, patient_id):
        patient = get_object_or_404(Patient, pk=patient_id)

        # Enhanced permission check using new utility functions
        if not can_manage_patient_tags(request.user, patient):
            return JsonResponse(
                {"error": "Você não tem permissão para gerenciar tags deste paciente"},
                status=403,
            )

        try:
            result = tag_assignments.remove_authorized_tags(
                actor=request.user, patient=patient
            )

            return JsonResponse(
                {
                    "success": True,
                    "message": (
                        f"{len(result.removed)} tag(s) removida(s) com sucesso"
                    ),
                    "tags": _patient_tags_payload(request.user, patient),
                    "preserved": result.preserved,
                }
            )

        except TagAssignmentRejected:
            # No association is authorized for this caller: nothing was removed.
            return JsonResponse({"error": "Nenhuma tag para remover"}, status=400)

        except PermissionDenied:
            return JsonResponse(
                {"error": "Você não tem permissão para gerenciar tags deste paciente"},
                status=403,
            )

        except Exception as e:
            import logging

            logger = logging.getLogger("patients.tags")
            logger.error(
                f"Error removing all tags from patient {patient.pk} by user "
                f"{request.user.username}: {e!s}"
            )
            return JsonResponse({"error": "Erro interno do servidor"}, status=500)


class PatientTagsAPIView(LoginRequiredMixin, View):
    """API endpoint for patient tags"""

    def get(self, request, patient_id):
        patient = get_object_or_404(Patient, pk=patient_id)

        # Enhanced permission check using new utility functions
        if not can_view_patient_tags(request.user, patient):
            return JsonResponse(
                {"error": "Você não tem permissão para visualizar tags deste paciente"},
                status=403,
            )

        try:
            # Current associations and assignable options, both projected for
            # the requester from the current catalogue and team memberships.
            tags_data = tag_projection.patient_tag_json(request.user, patient)

            available_tags_data = []
            if can_manage_patient_tags(request.user, patient):
                available_tags_data = tag_projection.available_tag_json(
                    request.user, patient
                )

            # Add permission context
            permissions = {
                "can_manage_tags": can_manage_patient_tags(request.user, patient),
                "can_view_tags": can_view_patient_tags(request.user, patient),
            }

            return JsonResponse(
                {
                    "patient_id": str(patient.pk),
                    "patient_name": patient.name,
                    "current_tags": tags_data,
                    "available_tags": available_tags_data,
                    "permissions": permissions,
                }
            )

        except Exception as e:
            import logging

            logger = logging.getLogger("patients.tags")
            logger.error(
                f"Error fetching tags for patient {patient.pk} by user "
                f"{request.user.username}: {e!s}"
            )
            return JsonResponse({"error": "Erro interno do servidor"}, status=500)


class WardPatientMapView(LoginRequiredMixin, PermissionRequiredMixin, TemplateView):
    """
    Display a tree view of wards and their current inpatients/emergency patients
    """

    template_name = "patients/ward_patient_map.html"
    permission_required = "patients.view_patient"

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        from apps.core.utils.cache import get_cached_ward_mapping

        # Get filter parameters
        search_query = self.request.GET.get("q", "").strip()
        ward_filter = self.request.GET.get("ward", "").strip()
        show_empty_wards = (
            self.request.GET.get("show_empty_wards", "false").lower() == "true"
        )

        # One selection/default contract with the patient list: explicit manual
        # state wins over the retained specialty preference, which wins over the
        # principal-tag fallback (design D6). The shared parser also rejects an
        # unknown or unreadable identity, so a forged filter never widens or
        # narrows the map.
        preference = tag_preferences.resolve_request_state(
            self.request.user, self.request.GET
        )
        selection = preference.selection
        filters = ward_tag_overlay.WardMapFilters(
            selection=selection,
            search_query=search_query,
            ward_id=ward_filter,
            show_empty_wards=show_empty_wards,
        )

        # The shared cache is a structural base only: tag metadata is reprojected
        # for this requester before the filters run, and the page totals are
        # recomputed from the rows that survive them.
        ward_mapping_data = get_cached_ward_mapping(filters, viewer=self.request.user)
        if preference.error:
            ward_mapping_data["ward_data"] = []
            ward_mapping_data["total_patients"] = 0
            ward_mapping_data["total_wards"] = 0

        context.update(
            {
                "ward_data": ward_mapping_data["ward_data"],
                "all_wards": ward_mapping_data["all_wards"],
                "total_patients": ward_mapping_data["total_patients"],
                "total_wards": ward_mapping_data["total_wards"],
                "page_title": "Mapa de Pacientes",
                "show_empty_wards": show_empty_wards,
                "from_cache": ward_mapping_data["from_cache"],
                "updating": ward_mapping_data.get("updating", False),
                "has_active_filters": bool(
                    search_query
                    or ward_filter
                    or selection.has_predicate
                    or selection.is_manual
                ),
                "search_query": search_query,
                "ward_filter": ward_filter,
            }
        )
        context.update(
            _tag_filter_context(
                self.request,
                preference,
                page_url=reverse("patients:patient_map"),
            )
        )
        context["search_remove_querystring"] = tag_filters.query_without(
            self.request.GET, selection, "q"
        )
        context["ward_remove_querystring"] = tag_filters.query_without(
            self.request.GET, selection, "ward"
        )

        return context

    def get(self, request, *args, **kwargs):
        """Handle AJAX requests for real-time updates"""
        if request.headers.get("X-Requested-With") == "XMLHttpRequest":
            # Return only the tree content for AJAX requests
            context = self.get_context_data()
            return render(request, "patients/ward_patient_map_tree_only.html", context)
        return super().get(request, *args, **kwargs)


# Admission/Discharge Edit Views


@login_required
@require_http_methods(["GET", "POST"])
def edit_admission_data(request, patient_id, admission_id):
    """Edit admission data for active admission"""
    patient = get_object_or_404(Patient, pk=patient_id)
    admission = get_object_or_404(PatientAdmission, pk=admission_id, patient=patient)

    # Permission check
    if not can_access_patient(request.user, patient):
        raise PermissionDenied("You don't have permission to access this patient.")

    if not can_edit_admission_data(request.user, admission):
        raise PermissionDenied("You don't have permission to edit this admission data.")

    if request.method == "POST":
        form = EditAdmissionForm(request.POST, instance=admission, user=request.user)
        if form.is_valid():
            admission = form.save()
            messages.success(request, "Dados da internação atualizados com sucesso!")
            return redirect("patients:patient_detail", pk=patient.pk)
        else:
            messages.error(
                request, "Erro ao atualizar dados da internação. Verifique os campos."
            )
    else:
        form = EditAdmissionForm(instance=admission, user=request.user)

    return render(
        request,
        "patients/modals/edit_admission.html",
        {
            "form": form,
            "patient": patient,
            "admission": admission,
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def edit_discharge_data(request, patient_id, admission_id):
    """Edit discharge data for completed admission"""
    patient = get_object_or_404(Patient, pk=patient_id)
    admission = get_object_or_404(PatientAdmission, pk=admission_id, patient=patient)

    # Permission check
    if not can_access_patient(request.user, patient):
        raise PermissionDenied("You don't have permission to access this patient.")

    if not can_edit_discharge_data(request.user, admission):
        raise PermissionDenied("You don't have permission to edit this discharge data.")

    if request.method == "POST":
        form = EditDischargeForm(request.POST, instance=admission, user=request.user)
        if form.is_valid():
            admission = form.save()
            messages.success(request, "Dados da alta atualizados com sucesso!")
            return redirect("patients:patient_detail", pk=patient.pk)
        else:
            messages.error(
                request, "Erro ao atualizar dados da alta. Verifique os campos."
            )
    else:
        form = EditDischargeForm(instance=admission, user=request.user)

    return render(
        request,
        "patients/modals/edit_discharge.html",
        {
            "form": form,
            "patient": patient,
            "admission": admission,
        },
    )


@login_required
@require_http_methods(["POST"])
def cancel_discharge(request, patient_id, admission_id):
    """Cancel discharge and reactivate admission"""
    patient = get_object_or_404(Patient, pk=patient_id)
    admission = get_object_or_404(PatientAdmission, pk=admission_id, patient=patient)

    # Permission check
    if not can_access_patient(request.user, patient):
        raise PermissionDenied("You don't have permission to access this patient.")

    if not can_cancel_discharge(request.user, admission):
        raise PermissionDenied("You don't have permission to cancel this discharge.")

    try:
        admission.cancel_discharge(request.user)
        messages.success(
            request,
            "Alta cancelada com sucesso! Paciente retornou ao status de internação.",
        )
    except Exception as e:
        messages.error(request, f"Erro ao cancelar alta: {e!s}")

    return redirect("patients:patient_detail", pk=patient.pk)
