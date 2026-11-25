from rest_framework import permissions


class IsApprovedLawyer(permissions.BasePermission):
    """Юрист, чей диплом одобрен администратором.

    Именно такие пользователи могут публиковать слоты, подтверждать
    и завершать записи. Непроверенный юрист видит свой кабинет, но
    не может работать с клиентами.
    """
    message = 'Ваш аккаунт ещё не подтверждён администратором.'

    def has_permission(self, request, view):
        user = request.user
        if not (user and user.is_authenticated):
            return False
        # is_lawyer — главный флаг роли. Старые аккаунты могли иметь
        # role='client' при is_lawyer=True, поэтому на role не опираемся.
        if not user.is_lawyer:
            self.message = 'Это действие доступно только юристам. Войдите в аккаунт юриста.'
            return False
        if user.diploma_status != 'approved':
            self.message = (
                'Ваш диплом ещё не одобрен администратором. '
                'Создание слотов станет доступно после проверки.'
            )
            return False
        return True


class IsAdminLawyer(permissions.BasePermission):
    """Совместимость: юрист без требования проверки диплома."""

    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.is_lawyer
        )


class IsAdminOrReadOnly(permissions.BasePermission):
    """Читать может любой, изменять — только администратор."""

    def has_permission(self, request, view):
        if request.method in permissions.SAFE_METHODS:
            return True
        return bool(request.user and request.user.is_staff)


class IsSlotOwnerOrAdmin(permissions.BasePermission):
    """Изменять слот может только его автор или администратор."""

    def has_object_permission(self, request, view, obj):
        if request.method in permissions.SAFE_METHODS:
            return True
        if request.user.is_staff:
            return True
        return obj.lawyer_id == request.user.id


class IsAppointmentParticipant(permissions.BasePermission):
    """Запись видят только клиент, назначенный юрист и администратор."""

    def has_object_permission(self, request, view, obj):
        if request.user.is_staff:
            return True
        return request.user.id in (obj.client_id, obj.lawyer_id)


class IsClient(permissions.BasePermission):
    def has_permission(self, request, view):
        return bool(
            request.user
            and request.user.is_authenticated
            and request.user.role == 'client'
            and not request.user.is_lawyer
        )


class IsClientOwner(permissions.BasePermission):
    def has_object_permission(self, request, view, obj):
        return obj.client == request.user


class IsReviewerOrAdmin(permissions.BasePermission):
    def has_object_permission(self, request, view, obj):
        if request.user.is_staff:
            return True
        return obj.diploma_reviewer == request.user
