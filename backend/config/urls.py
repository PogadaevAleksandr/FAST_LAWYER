from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.db import connection
from django.http import JsonResponse
from django.urls import include, path
from django.views.generic import RedirectView


def health(request):
    """Health-check для Docker и мониторинга: приложение и PostgreSQL живы."""
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
        database_ok = True
    except Exception:
        database_ok = False

    return JsonResponse(
        {'status': 'ok' if database_ok else 'degraded', 'database': database_ok},
        status=200 if database_ok else 503,
    )


urlpatterns = [
    # Django-админка вынесена на /django-admin/, чтобы /admin на фронтенде
    # открывал собственную админ-панель приложения (проверка дипломов и
    # исходов дел). Старый адрес /admin/ перенаправляем для удобства.
    path('django-admin/', admin.site.urls),
    path('admin/', RedirectView.as_view(url='/django-admin/', permanent=False)),

    # Health-check без и со слешем — удобно для docker/CI
    path('health', health, name='health'),
    path('health/', health, name='health-slash'),

    # Приложения
    path('api/auth/', include(('accounts.urls', 'accounts'), namespace='accounts')),
    path('api/', include(('core.urls', 'core'), namespace='core')),
]

if settings.DEBUG:
    urlpatterns += static(settings.STATIC_URL, document_root=settings.STATIC_ROOT)
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
