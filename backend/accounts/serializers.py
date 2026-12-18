import hashlib

from django.contrib.auth import get_user_model
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from .models import User

User = get_user_model()


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = User._meta.get_field('category').related_model
        fields = ('id', 'name')


class SimpleUserSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = ('id', 'username')


class UserSerializer(serializers.ModelSerializer):
    """Публичная регистрация клиента.

    Роль и права администратора намеренно нельзя передать из запроса —
    клиент всегда создаётся с role='client'.
    """
    password = serializers.CharField(write_only=True, min_length=6)
    email = serializers.EmailField(required=True)

    class Meta:
        model = User
        fields = ('id', 'username', 'email', 'password')
        read_only_fields = ('id',)
        extra_kwargs = {
            'username': {'required': True},
        }

    def validate_email(self, value):
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError('Пользователь с таким email уже зарегистрирован.')
        return value

    def create(self, validated_data):
        password = validated_data.pop('password')
        user = User(
            **validated_data,
            role='client',
            is_lawyer=False,
            is_staff=False,
            is_superuser=False,
        )
        user.set_password(password)
        user.save()
        return user


class UserDetailSerializer(serializers.ModelSerializer):
    """Полная карточка пользователя для администратора.

    Содержит email, статус диплома и ссылку на скан — поэтому не должна
    отдаваться публично.
    """
    category = CategorySerializer(read_only=True)
    categories = CategorySerializer(many=True, read_only=True)
    diploma_reviewer = SimpleUserSerializer(read_only=True, allow_null=True)
    diploma_file = serializers.FileField(read_only=True, allow_null=True)
    avatar = serializers.FileField(read_only=True, allow_null=True)

    avg_rating = serializers.SerializerMethodField()
    cases_count = serializers.SerializerMethodField()
    reviews_count = serializers.SerializerMethodField()
    win_rate = serializers.SerializerMethodField()
    is_new = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            'id', 'username', 'first_name', 'last_name', 'email', 'role', 'is_lawyer',
            'is_verified', 'success_score', 'competence_score',
            'competence_total_cases', 'competence_wins',
            'category', 'categories', 'bio', 'address',
            'avatar', 'diploma_reviewer', 'diploma_status', 'diploma_file',
            'avg_rating', 'cases_count', 'reviews_count', 'win_rate', 'is_new',
        )
        read_only_fields = fields

    def get_cases_count(self, obj):
        from core.competence import court_case_q
        return obj.lawyer_appointments.filter(
            status='completed', outcome__isnull=False
        ).filter(court_case_q()).count()

    def get_win_rate(self, obj):
        """Процент побед = win / total_cases (только завершённые судебные дела)."""
        from core.competence import court_case_q
        total = self.get_cases_count(obj)
        if not total:
            return None
        wins = obj.lawyer_appointments.filter(
            status='completed', outcome='win'
        ).filter(court_case_q()).count()
        return round(wins / total * 100)

    def get_reviews_count(self, obj):
        return obj.reviews_received.count()

    def get_is_new(self, obj):
        return self.get_cases_count(obj) < 3

    def get_avg_rating(self, obj):
        reviews = list(obj.reviews_received.all())
        if not reviews:
            return None
        return round(sum(r.rating for r in reviews) / len(reviews), 1)


class PublicLawyerSerializer(UserDetailSerializer):
    """Публичная карточка одобренного юриста.

    Без email и скана диплома: эти данные видны только администратору.
    """

    class Meta(UserDetailSerializer.Meta):
        fields = (
            'id', 'username', 'first_name', 'last_name', 'role', 'is_lawyer',
            'is_verified', 'success_score', 'competence_score',
            'competence_total_cases', 'competence_wins',
            'category', 'categories', 'bio', 'address',
            'avatar', 'avg_rating', 'cases_count', 'reviews_count', 'win_rate', 'is_new',
        )
        read_only_fields = fields


class MeSerializer(serializers.ModelSerializer):
    category = CategorySerializer(read_only=True)
    categories = CategorySerializer(many=True, read_only=True)
    diploma_reviewer = SimpleUserSerializer(read_only=True, allow_null=True)
    diploma_file = serializers.FileField(required=False, allow_null=True)
    avatar = serializers.FileField(required=False, allow_null=True)
    full_name = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            'id', 'username', 'first_name', 'last_name', 'full_name', 'email',
            'role', 'is_lawyer', 'is_staff', 'is_verified', 'success_score',
            'competence_score', 'competence_total_cases', 'competence_wins',
            'category', 'categories', 'bio', 'address', 'avatar',
            'diploma_reviewer', 'diploma_file', 'diploma_status',
        )
        read_only_fields = (
            'id', 'username', 'role', 'is_lawyer', 'is_staff', 'is_verified',
            'success_score', 'competence_score', 'competence_total_cases',
            'competence_wins',
            'category', 'categories', 'diploma_reviewer',
            'diploma_status', 'full_name',
        )

    def get_full_name(self, obj):
        return obj.get_full_name() or obj.username

    def update(self, instance, validated_data):
        diploma_file = validated_data.pop('diploma_file', None)
        avatar = validated_data.pop('avatar', None)
        instance = super().update(instance, validated_data)

        update_fields = []
        if avatar:
            instance.avatar = avatar
            update_fields.append('avatar')
        if diploma_file:
            file_hash = hashlib.sha256(diploma_file.read()).hexdigest()
            diploma_file.seek(0)
            instance.diploma_file = diploma_file
            instance.diploma_hash = file_hash
            instance.diploma_status = 'pending'
            instance.is_verified = False
            update_fields += [
                'diploma_file', 'diploma_hash', 'diploma_status', 'is_verified',
            ]
        if update_fields:
            instance.save(update_fields=update_fields)
        return instance


class LawyerRegistrationSerializer(serializers.ModelSerializer):
    """Регистрация юриста: обязательны категория и скан диплома.

    Аккаунт создаётся в статусе «на проверке» и не может принимать записи
    до одобрения администратором.
    """
    password = serializers.CharField(write_only=True, min_length=6)
    category = serializers.PrimaryKeyRelatedField(
        queryset=User._meta.get_field('category').related_model.objects.all()
    )
    categories = serializers.PrimaryKeyRelatedField(
        queryset=User._meta.get_field('categories').related_model.objects.all(),
        many=True,
        required=False,
    )
    diploma_file = serializers.FileField()

    class Meta:
        model = User
        fields = ('id', 'username', 'email', 'password', 'category', 'categories',
                  'bio', 'address', 'diploma_file')
        read_only_fields = ('id',)
        extra_kwargs = {'email': {'required': True}}

    def validate_email(self, value):
        if User.objects.filter(email__iexact=value).exists():
            raise serializers.ValidationError('Пользователь с таким email уже зарегистрирован.')
        return value

    def validate_diploma_file(self, value):
        if value.size > 5 * 1024 * 1024:
            raise serializers.ValidationError('Файл не должен превышать 5 МБ.')
        if not value.name.lower().endswith(('.pdf', '.jpg', '.jpeg', '.png')):
            raise serializers.ValidationError('Разрешены только PDF, JPG, PNG.')
        return value

    def create(self, validated_data):
        diploma_file = validated_data.pop('diploma_file')
        password = validated_data.pop('password')
        extra_categories = validated_data.pop('categories', [])

        user = User(
            **validated_data,
            role='lawyer',
            is_lawyer=True,
            is_verified=False,
            is_staff=False,
            is_superuser=False,
            diploma_file=diploma_file,
            diploma_status='pending',
        )
        user.set_password(password)

        file_hash = hashlib.sha256(diploma_file.read()).hexdigest()
        diploma_file.seek(0)
        user.diploma_hash = file_hash
        user.save()

        # Основная категория всегда входит в набор практик.
        user.categories.set(set(extra_categories) | {user.category})
        return user


class DiplomaModerationSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=['approved', 'rejected'])
    comment = serializers.CharField(required=False, allow_blank=True)


class CustomTokenObtainPairSerializer(TokenObtainPairSerializer):
    """JWT-ответ сразу содержит роль, чтобы фронтенд не делал лишний запрос."""

    def validate(self, attrs):
        data = super().validate(attrs)
        # Флаг is_lawyer важнее устаревшего role='client' у старых аккаунтов.
        if self.user.is_lawyer and self.user.role != 'admin':
            data['role'] = 'lawyer'
        else:
            data['role'] = self.user.role
        data['is_lawyer'] = self.user.is_lawyer
        data['is_staff'] = self.user.is_staff
        data['username'] = self.user.username
        return data
