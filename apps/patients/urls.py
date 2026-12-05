from django.urls import path

from apps.events.views import PatientEventsTimelineView

from . import views, views_tag_filters, views_team_tags
from .views_patient_list_filters import PatientListFilterActionsView
from .views_ward_map_export import WardMapExportXlsxView
from .views_ward_map_filters import WardMapFilterActionsView

app_name = "apps.patients"

urlpatterns = [
    # Patient URLs
    path("", PatientListFilterActionsView.as_view(), name="patient_list"),
    # Pending temporary records dashboard (staff-only, design D7). Placed
    # before the <uuid:pk> routes for clarity; the uuid converter never
    # matches "temporary-records" anyway.
    path(
        "temporary-records/",
        views.TemporaryRecordListView.as_view(),
        name="temporary_record_list",
    ),
    path("<uuid:pk>/", views.PatientDetailView.as_view(), name="patient_detail"),
    path(
        "<uuid:patient_id>/timeline/",
        PatientEventsTimelineView.as_view(),
        name="patient_events_timeline",
    ),
    path("create/", views.PatientCreateView.as_view(), name="patient_create"),
    path("<uuid:pk>/update/", views.PatientUpdateView.as_view(), name="patient_update"),
    path("<uuid:pk>/delete/", views.PatientDeleteView.as_view(), name="patient_delete"),
    path("<uuid:pk>/restore/", views.PatientRestoreView.as_view(), name="patient_restore"),
    # Patient Record Number URLs
    path(
        "<uuid:patient_id>/record-number/create/",
        views.PatientRecordNumberCreateView.as_view(),
        name="record_number_create",
    ),
    path(
        "record-number/<uuid:pk>/edit/",
        views.PatientRecordNumberUpdateView.as_view(),
        name="record_number_update",
    ),
    path(
        "record-number/<uuid:pk>/delete/",
        views.PatientRecordNumberDeleteView.as_view(),
        name="record_number_delete",
    ),
    path(
        "<uuid:patient_id>/record-number/quick-update/",
        views.QuickRecordNumberUpdateView.as_view(),
        name="quick_record_number_update",
    ),
    # Patient Admission URLs
    path(
        "<uuid:patient_id>/admit/",
        views.PatientAdmissionCreateView.as_view(),
        name="create_admission",
    ),
    path(
        "admission/<uuid:pk>/edit/",
        views.PatientAdmissionUpdateView.as_view(),
        name="admission_update",
    ),
    path(
        "admission/<uuid:pk>/discharge/",
        views.PatientDischargeView.as_view(),
        name="discharge_patient",
    ),
    path(
        "<uuid:patient_id>/quick-admit/",
        views.QuickAdmissionView.as_view(),
        name="quick_admit_patient",
    ),
    path(
        "admission/<uuid:admission_id>/quick-discharge/",
        views.QuickDischargeView.as_view(),
        name="quick_discharge_patient",
    ),
    # Admission/Discharge Edit URLs
    path(
        "<uuid:patient_id>/admissions/<uuid:admission_id>/edit/",
        views.edit_admission_data,
        name="edit_admission_data",
    ),
    path(
        "<uuid:patient_id>/admissions/<uuid:admission_id>/edit-discharge/",
        views.edit_discharge_data,
        name="edit_discharge_data",
    ),
    path(
        "<uuid:patient_id>/admissions/<uuid:admission_id>/cancel-discharge/",
        views.cancel_discharge,
        name="cancel_discharge",
    ),
    # Status Change URLs
    path(
        "<uuid:pk>/status/admit/",
        views.AdmitPatientView.as_view(),
        name="admit_patient",
    ),
    path(
        "<uuid:pk>/status/discharge/",
        views.DischargePatientView.as_view(),
        name="discharge_patient",
    ),
    path(
        "<uuid:pk>/status/emergency/",
        views.EmergencyAdmissionView.as_view(),
        name="emergency_admission",
    ),
    path(
        "<uuid:pk>/status/transfer/",
        views.TransferPatientView.as_view(),
        name="transfer_patient",
    ),
    path(
        "<uuid:pk>/status/declare-death/",
        views.DeclareDeathView.as_view(),
        name="declare_death",
    ),
    path(
        "<uuid:pk>/status/set-outpatient/",
        views.SetOutpatientView.as_view(),
        name="set_outpatient",
    ),
    # Ward management URLs
    path("wards/", views.WardListView.as_view(), name="ward_list"),
    path("wards/add/", views.WardCreateView.as_view(), name="ward_create"),
    path("wards/<uuid:pk>/", views.WardDetailView.as_view(), name="ward_detail"),
    path("wards/<uuid:pk>/edit/", views.WardUpdateView.as_view(), name="ward_update"),
    path("map/", WardMapFilterActionsView.as_view(), name="patient_map"),
    path(
        "map/export/",
        WardMapExportXlsxView.as_view(),
        name="patient_map_export",
    ),
    # Tag URLs
    path("tags/", views.AllowedTagListView.as_view(), name="tag_list"),
    # Searchable read-only tag lookup used by the patient-list multi-tag
    # selector (S7). It has no create/mutation operation.
    path(
        "tags/lookup/",
        views_tag_filters.TagLookupView.as_view(),
        name="tag_lookup",
    ),
    path("tags/create/", views.AllowedTagCreateView.as_view(), name="tag_create"),
    path(
        "tags/<int:pk>/update/", views.AllowedTagUpdateView.as_view(), name="tag_update"
    ),
    path(
        "tags/<int:pk>/delete/", views.AllowedTagDeleteView.as_view(), name="tag_delete"
    ),
    # Responsible leader team tag page (S6). The team is explicit in the URL and
    # never changes the user's active specialty.
    path(
        "tags/team/<uuid:specialty_id>/",
        views_team_tags.TeamTagListView.as_view(),
        name="team_tags",
    ),
    path(
        "tags/team/<uuid:specialty_id>/create/",
        views_team_tags.TeamTagCreateView.as_view(),
        name="team_tag_create",
    ),
    path(
        "tags/team/<uuid:specialty_id>/<int:pk>/edit/",
        views_team_tags.TeamTagEditView.as_view(),
        name="team_tag_edit",
    ),
    path(
        "tags/team/<uuid:specialty_id>/<int:pk>/deactivate/",
        views_team_tags.TeamTagDeactivateView.as_view(),
        name="team_tag_deactivate",
    ),
    path(
        "tags/team/<uuid:specialty_id>/<int:pk>/reactivate/",
        views_team_tags.TeamTagReactivateView.as_view(),
        name="team_tag_reactivate",
    ),
    # Patient Tag Management URLs
    path(
        "<uuid:patient_id>/tags/add/", 
        views.PatientTagAddView.as_view(), 
        name="patient_tag_add"
    ),
    path(
        "<uuid:patient_id>/tags/<uuid:tag_id>/remove/", 
        views.PatientTagRemoveView.as_view(), 
        name="patient_tag_remove"
    ),
    path(
        "<uuid:patient_id>/tags/remove-all/", 
        views.PatientTagRemoveAllView.as_view(), 
        name="patient_tag_remove_all"
    ),
    path(
        "<uuid:patient_id>/tags/api/", 
        views.PatientTagsAPIView.as_view(), 
        name="patient_tags_api"
    ),
    # API URLs
    path(
        "api/<uuid:patient_id>/record-numbers/",
        views.PatientRecordNumbersAPIView.as_view(),
        name="api_patient_record_numbers",
    ),
    path(
        "api/<uuid:patient_id>/admissions/",
        views.PatientAdmissionsAPIView.as_view(),
        name="api_patient_admissions",
    ),
    path(
        "api/record-number/<path:record_number>/",
        views.RecordNumberLookupAPIView.as_view(),
        name="api_record_number_lookup",
    ),
    path(
        "api/admission/<uuid:admission_id>/",
        views.AdmissionDetailAPIView.as_view(),
        name="api_admission_detail",
    ),
    path(
        "api/patients/search/",
        views.PatientSearchAPIView.as_view(),
        name="api_patient_search",
    ),
]
