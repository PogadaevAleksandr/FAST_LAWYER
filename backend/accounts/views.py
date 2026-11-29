from django.contrib.auth import get_user_model
from django.db.models import Q
from rest_framework import filters, generics, permissions, status, viewsets
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework_simplejwt.views import TokenObtainPairView

from .models import User
from .serializers import (
    CustomTokenObtainPairSerializer,
    DiplomaModerationSerializer,
    LawyerRegistrationSerializer,
    MeSerializer,
    PublicLawyerSerializer,
    UserDetailSerializer,
    UserSerializer,
)

User = get_user_model()


class UserViewSet(viewsets.ModelViewSet):
    """Пользователи.

    - POST /auth/users/ — публичная регистрация клиента;
    - GET  /auth/users/lawyers/ — публичный каталог одобренных юристов;
    - всё остальное — только администратор;
    - модерация дипломов — администратор.
    """
    queryset = User.objects.select_related(
        'category', 'diploma_reviewer'
    ).prefetch_related('categories').all()
    filter_backends = [filters.SearchFilter, filters.OrderingFilter]
    search_fields = ['username', 'email']
    ordering_fields = ['date_joined', 'success_score']

    def get_serializer_class(self):
        if self.action == 'create':
            return UserSerializer
        if self.action == 'lawyers':
            return PublicLawyerSerializer
        return UserDetailSerializer

    def get_permissions(self):
        if self.action == 'create':
            return [permissions.AllowAny()]
        if self.action == 'lawyers':
            return [permissions.AllowAny()]
        return [permissions.IsAdminUser()]

    def get_queryset(self):
        if self.action == 'lawyers':
            return User.objects.filter(
                is_lawyer=True, diploma_status='approved'
            ).select_related('category').prefetch_related('categories')
        return super().get_queryset()

    @action(detail=False, methods=['get'], permission_classes=[permissions.AllowAny])
    def lawyers(self, request):
        """Каталог юристов, которых одобрил администратор."""
        queryset = self.get_queryset()
        category_id = request.query_params.get('category')
        if category_id:
            queryset = queryset.filter(
                Q(category_id=category_id) | Q(categories__id=category_id)
            ).distinct()
        serializer = self.get_serializer(queryset, many=True)
        return Response(serializer.data)

    @action(
        detail=False,
        methods=['get'],
        permission_classes=[permissions.IsAdminUser],
        url_path='pending-diplomas',
    )
    def pending_diplomas(self, request):
        """Список юристов, ожидающих проверки диплома."""
        qs = User.objects.filter(is_lawyer=True).select_related('category', 'diploma_reviewer')
        status_filter = request.query_params.get('status', 'pending')
        if status_filter != 'all':
            qs = qs.filter(diploma_status=status_filter)
        qs = qs.order_by('-date_joined')
        serializer = self.get_serializer(qs, many=True)
        return Response(serializer.data)

    @action(
        detail=True,
        methods=['post'],
        permission_classes=[permissions.IsAdminUser],
        url_path='verify-diploma',
    )
    def verify_diploma(self, request, pk=None):
        """Одобрение или отклонение диплома юриста."""
        lawyer = self.get_object()
        if not lawyer.is_lawyer:
            return Response(
                {'detail': 'Пользователь не является юристом.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        serializer = DiplomaModerationSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        new_status = serializer.validated_data['status']

        lawyer.diploma_status = new_status
        lawyer.is_verified = new_status == 'approved'
        lawyer.diploma_reviewer = request.user
        lawyer.save(update_fields=['diploma_status', 'is_verified', 'diploma_reviewer'])

        return Response(self.get_serializer(lawyer).data)


class LawyerRegisterView(generics.CreateAPIView):
    serializer_class = LawyerRegistrationSerializer
    permission_classes = [permissions.AllowAny]


class MeView(generics.RetrieveUpdateAPIView):
    serializer_class = MeSerializer
    permission_classes = [permissions.IsAuthenticated]

    def get_queryset(self):
        return User.objects.select_related('category', 'diploma_reviewer')

    def get_object(self):
        return self.request.user


class CustomTokenObtainPairView(TokenObtainPairView):
    serializer_class = CustomTokenObtainPairSerializer
