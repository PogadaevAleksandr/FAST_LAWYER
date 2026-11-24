from django.urls import path, include
from rest_framework.routers import DefaultRouter
from rest_framework_simplejwt.views import TokenRefreshView
from .views import UserViewSet, MeView, LawyerRegisterView, CustomTokenObtainPairView

app_name = 'accounts'

router = DefaultRouter()
router.register(r'users', UserViewSet)

urlpatterns = [
    # ✅ Используем кастомный View (возвращает role)
    path('token/', CustomTokenObtainPairView.as_view(), name='token_obtain_pair'),
    path('token/refresh/', TokenRefreshView.as_view(), name='token_refresh'),
    path('me/', MeView.as_view(), name='me'),
    path('register-lawyer/', LawyerRegisterView.as_view(), name='register_lawyer'),
    path('', include(router.urls)),
]