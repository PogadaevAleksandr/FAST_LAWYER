"""Валидация и сохранение загружаемых клиентом документов.

Модель ProblemDocument удалена, поэтому метаданные документов хранятся
в Appointment.documents (JSON), а сами файлы — в медиахранилище.
"""
import json
import re
from pathlib import Path

from django.core.files.storage import default_storage
from django.utils import timezone

MAX_DOCUMENT_SIZE = 20 * 1024 * 1024  # 20 МБ
MAX_DOCUMENT_PAGES = 50
ALLOWED_EXTENSIONS = {'.pdf', '.jpg', '.jpeg'}
ALLOWED_CONTENT_TYPES = {
    'application/pdf',
    'image/jpeg',
    'image/jpg',
    'image/pjpeg',
}


def count_pdf_pages(data):
    """Приблизительный подсчёт страниц PDF без внешних библиотек."""
    if not isinstance(data, (bytes, bytearray)):
        return 0
    return len(re.findall(rb'/Type\s*/Page(?!s)', bytes(data)))


def validate_uploaded_file(upload):
    """Проверяет формат, размер и число страниц одного файла.

    Возвращает (ошибки, метаданные).
    """
    errors = []
    name = getattr(upload, 'name', '') or 'документ'
    ext = Path(name).suffix.lower()
    content_type = (getattr(upload, 'content_type', '') or '').lower()
    size = getattr(upload, 'size', 0) or 0

    if ext not in ALLOWED_EXTENSIONS or (
        content_type and content_type not in ALLOWED_CONTENT_TYPES
    ):
        errors.append(
            f'{name}: недопустимый формат. Разрешены только PDF и JPG.'
        )

    if size > MAX_DOCUMENT_SIZE:
        errors.append(
            f'{name}: файл больше 20 МБ ({round(size / 1024 / 1024, 2)} МБ).'
        )

    pages = 1 if ext in {'.jpg', '.jpeg'} else 0
    if ext == '.pdf':
        try:
            position = upload.tell() if hasattr(upload, 'tell') else None
            data = upload.read()
            pages = count_pdf_pages(data) or 1
            if position is not None and hasattr(upload, 'seek'):
                upload.seek(position)
        except Exception:
            pages = 1
        if pages > MAX_DOCUMENT_PAGES:
            errors.append(
                f'{name}: документ содержит {pages} страниц — '
                f'максимум {MAX_DOCUMENT_PAGES} страниц.'
            )
    elif ext in {'.jpg', '.jpeg'}:
        if pages > MAX_DOCUMENT_PAGES:
            errors.append(
                f'{name}: документ содержит {pages} страниц — '
                f'максимум {MAX_DOCUMENT_PAGES} страниц.'
            )

    meta = {
        'file_name': name,
        'content_type': content_type,
        'size': size,
        'pages': pages,
        'extension': ext,
    }
    return errors, meta


def validate_files(files):
    """Проверяет список файлов и возвращает (ошибки, метаданные)."""
    all_errors = []
    metas = []
    for upload in files or []:
        errors, meta = validate_uploaded_file(upload)
        all_errors.extend(errors)
        meta['upload'] = upload
        metas.append(meta)
    return all_errors, metas


def parse_documents_payload(raw):
    """Разбирает поле documents из JSON/multipart-запроса.

    Возвращает (нормализованный список, ошибки).
    """
    if raw in (None, ''):
        return [], []
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except Exception:
            return [], ['documents: передайте список документов в формате JSON.']
    if not isinstance(raw, list):
        return [], ['documents: ожидается список документов.']

    result, errors = [], []
    for index, item in enumerate(raw, start=1):
        if isinstance(item, str):
            item = {'name': item}
        if not isinstance(item, dict):
            errors.append(f'Документ #{index}: неверный формат записи.')
            continue
        name = str(item.get('name') or '').strip()
        if not name:
            errors.append(f'Документ #{index}: укажите название документа.')
            continue
        try:
            pages = int(item.get('pages') or 1)
        except (TypeError, ValueError):
            pages = 0
        if pages <= 0:
            errors.append(
                f'«{name}»: укажите количество страниц больше нуля.'
            )
            continue
        if pages > MAX_DOCUMENT_PAGES:
            errors.append(
                f'«{name}»: не более {MAX_DOCUMENT_PAGES} страниц.'
            )
            continue
        entry = {'name': name, 'pages': pages}
        if item.get('file_name'):
            entry['file_name'] = str(item['file_name'])
        if item.get('content_type'):
            entry['content_type'] = str(item['content_type'])
        if item.get('size'):
            try:
                entry['size'] = int(item['size'])
            except (TypeError, ValueError):
                pass
        result.append(entry)
    return result, errors


def next_version(existing_documents, name):
    """Следующий номер версии файла с данным названием."""
    versions = [
        int(item.get('version') or 1)
        for item in existing_documents or []
        if isinstance(item, dict) and item.get('name') == name
    ]
    return (max(versions) if versions else 0) + 1


def store_uploaded_files(appointment, uploads, user=None):
    """Сохраняет файлы в медиахранилище и возвращает метаданные."""
    stored = []
    existing = list(appointment.documents or [])
    for upload in uploads or []:
        errors, meta = validate_uploaded_file(upload)
        if errors:
            continue
        name = meta['file_name']
        version = next_version(existing + stored, name)
        safe_name = re.sub(r'[^A-Za-z0-9._-]+', '_', name)
        path = default_storage.save(
            f'appointment_documents/{appointment.pk}/{version}_{safe_name}',
            upload,
        )
        stored.append({
            'name': name,
            'pages': meta['pages'],
            'file_name': name,
            'file_path': path,
            'content_type': meta['content_type'],
            'size': meta['size'],
            'version': version,
            'uploaded_by': getattr(user, 'id', None),
            'uploaded_by_username': getattr(user, 'username', ''),
            'uploaded_at': timezone.now().isoformat(),
        })
    return stored


def attachment_url(request, path):
    if not path:
        return None
    try:
        url = default_storage.url(path)
    except Exception:
        return None
    return request.build_absolute_uri(url) if request else url
