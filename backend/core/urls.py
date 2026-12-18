from django.urls import include, path
from rest_framework.routers import DefaultRouter

from .views import (
    AdminStatsView,
    AnalyzeProblemView,
    AppointmentViewSet,
    CategoryViewSet,
    LawyerDetailView,
    LawyersListView,
    ScoreDocumentsView,
    ServiceViewSet,
    TimeSlotViewSet,
    ValidateDocumentsView,
)

router = DefaultRouter()
router.register(r'categories', CategoryViewSet, basename='category')
router.register(r'services', ServiceViewSet, basename='service')
router.register(r'time-slots', TimeSlotViewSet, basename='timeslot')
router.register(r'appointments', AppointmentViewSet, basename='appointment')

urlpatterns = [
    path('appointments/validate-documents/', ValidateDocumentsView.as_view(),
         name='validate_documents'),
    path('', include(router.urls)),
    path('analyze/', AnalyzeProblemView.as_view(), name='analyze_problem'),
    path('analyze/documents/', ScoreDocumentsView.as_view(), name='score_documents'),
    path('lawyers/', LawyersListView.as_view(), name='lawyers-list'),
    path('lawyers/<int:pk>/', LawyerDetailView.as_view(), name='lawyer-detail'),
    path('admin/stats/', AdminStatsView.as_view(), name='admin-stats'),
]
