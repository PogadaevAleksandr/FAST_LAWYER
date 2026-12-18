import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { api } from '../Api';

const STATUSES = {
    pending: { text: 'Ожидает юриста', className: 'status-pending' },
    confirmed: { text: 'Подтверждена', className: 'status-confirmed' },
    completed: { text: 'Проведена', className: 'status-completed' },
    cancelled: { text: 'Отменено', className: 'status-cancelled' },
    expired: { text: 'Просрочена', className: 'status-expired' },
    awaiting_court: { text: 'Ожидает суда', className: 'status-pending' },
    court_done: { text: 'Суд проведён', className: 'status-confirmed' },
    price_calculated: { text: 'Цена рассчитана', className: 'status-confirmed' },
    paid: { text: 'Оплачено', className: 'status-completed' },
    accepted: { text: 'Принята', className: 'status-pending' },
    in_progress: { text: 'В работе', className: 'status-confirmed' },
    ready: { text: 'Готово', className: 'status-completed' },
};

const OUTCOMES = { win: 'Выиграно', loss: 'Проиграно' };

const RATING_LABELS = {
    1: 'очень плохо',
    2: 'плохо',
    3: 'нормально',
    4: 'хорошо',
    5: 'отлично',
};

const fmtDateTime = (iso) => (iso ? new Date(iso).toLocaleString('ru-RU', {
    day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit',
}) : '—');

const fmtDateOnly = (value) => {
    if (!value) return '—';
    const date = typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value)
        ? new Date(`${value}T00:00:00`)
        : new Date(value);
    if (Number.isNaN(date.getTime())) return value;
    return date.toLocaleDateString('ru-RU', {
        day: 'numeric', month: 'long', year: 'numeric',
    });
};

const clearPendingBooking = () => {
    [
        'pending_booking', 'pending_lawyer_id', 'pending_slot_id',
        'pending_service_id', 'pending_problem',
    ].forEach((key) => localStorage.removeItem(key));
};

function Stars({ value }) {
    return (
        <span className="stars" aria-label={`Оценка ${value} из 5`}>
            {'★'.repeat(value)}{'☆'.repeat(5 - value)}
        </span>
    );
}

function StarPicker({ value, onChange, disabled }) {
    const [hover, setHover] = useState(0);
    const shown = hover || value;

    return (
        <div
            className="star-picker"
            role="radiogroup"
            aria-label="Оценка консультации от 1 до 5 звёзд"
            onMouseLeave={() => setHover(0)}
        >
            {[1, 2, 3, 4, 5].map((star) => (
                <button
                    key={star}
                    type="button"
                    role="radio"
                    aria-checked={value === star}
                    aria-label={`${star} из 5 — ${RATING_LABELS[star]}`}
                    className={`star-button ${shown >= star ? 'active' : ''}`}
                    disabled={disabled}
                    onMouseEnter={() => setHover(star)}
                    onFocus={() => setHover(star)}
                    onBlur={() => setHover(0)}
                    onClick={() => onChange(star)}
                >
                    ★
                </button>
            ))}
        </div>
    );
}

export default function Dashboard() {
    const location = useLocation();
    const [profile, setProfile] = useState(null);
    const [appointments, setAppointments] = useState([]);
    const [error, setError] = useState('');
    const [notice, setNotice] = useState(location.state?.booked ? 'Запись создана. Юрист скоро её подтвердит.' : '');
    const [loading, setLoading] = useState(true);
    const [busyId, setBusyId] = useState(null);
    const [reviewDraft, setReviewDraft] = useState({});
    const pendingProcessed = useRef(false);
    const prevStatuses = useRef({});

    const load = useCallback(async () => {
        const [me, list] = await Promise.all([
            api.getProfile(),
            api.getMyAppointments(),
        ]);
        setProfile(me);
        setAppointments(list);

        // Если юрист сменил статус, показываем заметный баннер,
        // чтобы клиенту не приходилось вручную обновлять страницу.
        const changed = list.find((item) => (
            prevStatuses.current[item.id]
            && prevStatuses.current[item.id] !== item.status
        ));
        if (changed) {
            const label = STATUSES[changed.status]?.text || changed.status;
            setNotice(`Статус заявки «${changed.service_name}» изменён: ${label}.`);
        }
        prevStatuses.current = Object.fromEntries(
            list.map((item) => [item.id, item.status]),
        );
    }, []);

    useEffect(() => {
        const finishPendingBooking = async () => {
            const lawyerId = localStorage.getItem('pending_lawyer_id');
            const slotId = localStorage.getItem('pending_slot_id');
            const serviceId = localStorage.getItem('pending_service_id');
            let payload = null;
            try {
                const raw = localStorage.getItem('pending_booking');
                if (raw) payload = JSON.parse(raw);
            } catch { payload = null; }

            if ((!payload || !payload.lawyer || !payload.service)
                && !(lawyerId && slotId && serviceId)) return;
            if (pendingProcessed.current) return;
            pendingProcessed.current = true;

            if (!payload || !payload.lawyer || !payload.service) {
                payload = {
                    lawyer: Number(lawyerId),
                    service: Number(serviceId),
                    slot: Number(slotId),
                };
            }

            try {
                await api.createAppointment(payload);
                clearPendingBooking();
                setNotice('Запись создана. Юрист скоро её подтвердит.');
            } catch (err) {
                setError(err.message || 'Не удалось завершить запись. Выберите услугу и время заново.');
                clearPendingBooking();
            }
        };

        (async () => {
            setLoading(true);
            setError('');
            await finishPendingBooking();
            try {
                await load();
            } catch (err) {
                setError(err.message || 'Не удалось загрузить заявки');
            } finally {
                setLoading(false);
            }
        })();
    }, [load]);

    // Статус подтверждения приходит от юриста — обновляем кабинет без перезагрузки.
    useEffect(() => {
        const timer = window.setInterval(() => {
            load().catch(() => {});
        }, 15000);
        return () => window.clearInterval(timer);
    }, [load]);

    const handleCancel = async (id) => {
        const reason = window.prompt(
            'Причина отмены (необязательно). Юрист увидит её в заявке:',
            '',
        );
        if (reason === null) return;
        setBusyId(id);
        setError('');
        setNotice('');
        try {
            await api.cancelAppointment(id, reason.trim());
            setNotice('Запись отменена, слот снова свободен.');
            await load();
        } catch (err) {
            setError(err.message);
        } finally {
            setBusyId(null);
        }
    };

    const handlePay = async (id) => {
        setBusyId(id);
        setError('');
        setNotice('');
        try {
            await api.payAppointment(id);
            setNotice('Запись оплачена.');
            await load();
        } catch (err) {
            setError(err.message);
        } finally {
            setBusyId(null);
        }
    };

    const handleReview = async (id) => {
        const draft = reviewDraft[id] || {};
        if (!draft.rating) {
            setError('Поставьте оценку от 1 до 5 звёзд — без неё отзыв отправить нельзя.');
            return;
        }
        setBusyId(id);
        setError('');
        try {
            await api.reviewAppointment(id, {
                rating: Number(draft.rating),
                comment: draft.comment || '',
                is_anonymous: Boolean(draft.is_anonymous),
            });
            setNotice(
                draft.is_anonymous
                    ? 'Спасибо за отзыв! Он отправлен на модерацию и будет опубликован анонимно.'
                    : 'Спасибо за отзыв! Он отправлен на модерацию.',
            );
            setReviewDraft((prev) => ({
                ...prev,
                [id]: { rating: 0, comment: '', is_anonymous: false },
            }));
            await load();
        } catch (err) {
            setError(err.message);
        } finally {
            setBusyId(null);
        }
    };

    const counts = appointments.reduce((acc, item) => {
        acc[item.status] = (acc[item.status] || 0) + 1;
        return acc;
    }, {});
    const expiredNotification = appointments.find(
        (item) => item.status === 'expired' && item.notification,
    );

    if (loading) {
        return <div className="page-shell"><div className="container"><p>Загружаем кабинет…</p></div></div>;
    }

    return (
        <div className="page-shell">
            <div className="container">
                <div className="page-head">
                    <div>
                        <h1>Личный кабинет клиента</h1>
                        <p className="muted">
                            {profile ? `Добро пожаловать, ${profile.full_name || profile.username}!` : ''}
                        </p>
                    </div>
                    <Link to="/" className="btn btn-primary">Найти юриста</Link>
                </div>

                {expiredNotification && (
                    <p className="alert alert-warning" role="status">
                        {expiredNotification.notification}
                    </p>
                )}
                {notice && <p className="alert alert-success">{notice}</p>}
                {error && <p className="alert alert-error">{error}</p>}

                <div className="stat-grid">
                    <div className="stat-card">
                        <span className="stat-value">{appointments.length}</span>
                        <span className="stat-label">Всего заявок</span>
                    </div>
                    <div className="stat-card">
                        <span className="stat-value">
                            {(counts.pending || 0) + (counts.accepted || 0) + (counts.awaiting_court || 0)}
                        </span>
                        <span className="stat-label">Ожидают</span>
                    </div>
                    <div className="stat-card">
                        <span className="stat-value">
                            {(counts.confirmed || 0) + (counts.in_progress || 0)
                                + (counts.court_done || 0) + (counts.price_calculated || 0)
                                + (counts.ready || 0)}
                        </span>
                        <span className="stat-label">В работе</span>
                    </div>
                    <div className="stat-card">
                        <span className="stat-value">
                            {(counts.completed || 0) + (counts.paid || 0)}
                        </span>
                        <span className="stat-label">Завершено / оплачено</span>
                    </div>
                </div>

                <h2 className="section-title">Мои заявки</h2>

                {appointments.length === 0 ? (
                    <div className="panel empty-state">
                        <p>Заявок пока нет.</p>
                        <Link to="/" className="btn btn-primary">Описать проблему и выбрать юриста</Link>
                    </div>
                ) : (
                    appointments.map((item) => {
                        const status = STATUSES[item.status] || { text: item.status, className: '' };
                        const serviceType = item.service_type || 'consultation';
                        const isCourt = serviceType === 'court';
                        const isDocument = serviceType === 'document';
                        const lawyerName = item.lawyer_full_name || item.lawyer_username;
                        const canCancel = ['pending', 'confirmed', 'accepted', 'awaiting_court']
                            .includes(item.status)
                            && (!item.slot_start_time
                                || new Date(item.slot_start_time) > new Date());
                        const canPay = (isCourt && item.status === 'price_calculated')
                            || (isDocument && item.status === 'ready');
                        const canReview = ['completed', 'accepted', 'ready', 'paid']
                            .includes(item.status) && !item.review;
                        const draft = reviewDraft[item.id]
                            || { rating: 0, comment: '', is_anonymous: false };
                        const docs = Array.isArray(item.documents) ? item.documents : [];

                        return (
                            <article key={item.id} className="panel case-card">
                                <div className="case-head">
                                    <div>
                                        <h3>
                                            {isCourt
                                                ? `${item.service_name}, ${fmtDateOnly(item.scheduled_date)}`
                                                : isDocument
                                                    ? item.service_name
                                                    : `${item.service_name} с ${lawyerName}`}
                                        </h3>
                                        {!isDocument && (
                                            <p className="muted">Юрист: {lawyerName}</p>
                                        )}
                                        <p className="muted">
                                            Категория: {item.category_name || '—'}
                                            {item.lawyer_rating != null && (
                                                <> · Рейтинг юриста: ★ {item.lawyer_rating}
                                                    {item.lawyer_reviews_count
                                                        ? ` (${item.lawyer_reviews_count})`
                                                        : ''}</>
                                            )}
                                        </p>
                                    </div>
                                    <span className={`status-badge ${status.className}`}>{status.text}</span>
                                </div>

                                <div className="case-grid">
                                    {isCourt && (
                                        <>
                                            <div>
                                                <span className="muted">Дата суда</span>
                                                <strong>{fmtDateOnly(item.scheduled_date)}</strong>
                                            </div>
                                            <div>
                                                <span className="muted">Стоимость</span>
                                                <strong>
                                                    {item.final_price != null
                                                        ? `Итого: ${item.final_price} ₽`
                                                        : `Предварительно: от ${item.estimated_price} ₽`}
                                                </strong>
                                            </div>
                                            {item.worked_hours != null && (
                                                <div>
                                                    <span className="muted">Отработано часов</span>
                                                    <strong>{item.worked_hours}</strong>
                                                </div>
                                            )}
                                        </>
                                    )}
                                    {isDocument && (
                                        <>
                                            <div>
                                                <span className="muted">Готово к</span>
                                                <strong>{fmtDateOnly(item.due_date)}</strong>
                                            </div>
                                            <div>
                                                <span className="muted">Стоимость</span>
                                                <strong>{item.estimated_price != null ? `${item.estimated_price} ₽` : '—'}</strong>
                                            </div>
                                        </>
                                    )}
                                    {!isCourt && !isDocument && (
                                        <>
                                            <div><span className="muted">Дата и время</span><strong>{fmtDateTime(item.slot_start_time)}</strong></div>
                                            <div><span className="muted">Длительность</span><strong>{item.service_duration_minutes ? `${item.service_duration_minutes} минут` : '—'}</strong></div>
                                            <div><span className="muted">Стоимость</span><strong>{item.estimated_price != null ? `${item.estimated_price} ₽` : '—'}</strong></div>
                                        </>
                                    )}
                                    <div><span className="muted">Создана</span><strong>{fmtDateTime(item.created_at)}</strong></div>
                                </div>

                                {docs.length > 0 && (
                                    <div className="doc-list-box">
                                        <span className="muted">Документы и объём:</span>
                                        <ul>
                                            {docs.map((doc, index) => (
                                                <li key={`${doc.name}-${index}`}>
                                                    {doc.name} — {doc.pages || 0} стр.
                                                    {doc.version ? ` · версия ${doc.version}` : ''}
                                                    {doc.file_url && (
                                                        <> · <a href={doc.file_url}
                                                            target="_blank" rel="noreferrer">файл</a></>
                                                    )}
                                                </li>
                                            ))}
                                        </ul>
                                    </div>
                                )}

                                {item.review_invitation && !item.review && (
                                    <p className="alert alert-info">
                                        {item.review_invitation.message}
                                    </p>
                                )}

                                {item.change_log?.length > 0 && (
                                    <details className="status-history">
                                        <summary>История изменений</summary>
                                        <ol>
                                            {item.change_log.map((entry, index) => (
                                                <li key={`${entry.at}-${index}`}>
                                                    <span className="muted">
                                                        {fmtDateTime(entry.at)} · {entry.by}
                                                        {entry.details ? ` · ${entry.details}` : ''}
                                                    </span>
                                                </li>
                                            ))}
                                        </ol>
                                    </details>
                                )}

                                {item.outcome && (
                                    <p className="muted">Итог дела: <strong>{OUTCOMES[item.outcome] || item.outcome}</strong></p>
                                )}

                                {item.review && (
                                    <div className="review-box">
                                        <Stars value={item.review.rating} />
                                        <span className="muted">{item.review.comment || 'Без комментария'}</span>
                                    </div>
                                )}

                                {item.status === 'cancelled' && item.cancellation_reason && (
                                    <p className="alert alert-error">
                                        Причина отмены: {item.cancellation_reason}
                                    </p>
                                )}

                                {item.status === 'expired' && item.notification && (
                                    <p className="alert alert-warning">
                                        {item.notification}
                                    </p>
                                )}

                                {item.status === 'completed' && item.outcome && (
                                    <p className="muted">
                                        {item.outcome_verified
                                            ? '✓ Исход проверен администратором по документу'
                                            : (item.outcome_verification_note
                                                ? `Исход отклонён администратором: ${item.outcome_verification_note}`
                                                : 'Исход отмечен юристом — ждёт проверки администратором')}
                                        {item.outcome_confirmed_by_client ? ' · вы подтвердили его отзывом' : ''}
                                        {item.outcome_document_url && (
                                            <> · <a href={item.outcome_document_url}
                                                target="_blank" rel="noreferrer">документ</a></>
                                        )}
                                    </p>
                                )}

                                {item.status_history?.length > 0 && (
                                    <details className="status-history">
                                        <summary>История статусов</summary>
                                        <ol>
                                            {item.status_history.map((entry, index) => (
                                                <li key={`${entry.at}-${index}`}>
                                                    <span className={`status-badge ${STATUSES[entry.status]?.className || ''}`}>
                                                        {entry.label || STATUSES[entry.status]?.text || entry.status}
                                                    </span>
                                                    <span className="muted">
                                                        {' '}{fmtDateTime(entry.at)}
                                                        {entry.by ? ` · ${entry.by}` : ''}
                                                        {entry.reason ? ` · ${entry.reason}` : ''}
                                                    </span>
                                                </li>
                                            ))}
                                        </ol>
                                    </details>
                                )}

                                <div className="actions-row">
                                    {canPay && (
                                        <button
                                            className="btn btn-success btn-sm"
                                            onClick={() => handlePay(item.id)}
                                            disabled={busyId === item.id}
                                        >
                                            {busyId === item.id
                                                ? 'Оплачиваем…'
                                                : `Оплатить ${item.final_price ?? item.estimated_price} ₽`}
                                        </button>
                                    )}
                                    {canCancel && (
                                        <button
                                            className="btn btn-danger btn-sm"
                                            onClick={() => handleCancel(item.id)}
                                            disabled={busyId === item.id}
                                        >
                                            {busyId === item.id ? 'Отменяем…' : 'Отменить запись'}
                                        </button>
                                    )}
                                    {item.status === 'pending' && (
                                        <span className="muted">
                                            Юрист ещё не подтвердил запись. Дата, время и стоимость уже закреплены за вами.
                                        </span>
                                    )}
                                </div>

                                {canReview && (
                                    <div className="review-form">
                                        <h4>Оцените консультацию</h4>
                                        <StarPicker
                                            value={draft.rating}
                                            disabled={busyId === item.id}
                                            onChange={(rating) => setReviewDraft((prev) => ({
                                                ...prev,
                                                [item.id]: { ...draft, rating },
                                            }))}
                                        />
                                        <p className={`rating-hint ${draft.rating ? 'is-set' : ''}`}>
                                            {draft.rating
                                                ? `${draft.rating} из 5 — ${RATING_LABELS[draft.rating]}`
                                                : 'Нажмите на звезду, чтобы поставить оценку'}
                                        </p>
                                        <textarea
                                            className="input"
                                            rows={2}
                                            placeholder="Короткий отзыв (необязательно)"
                                            value={draft.comment}
                                            onChange={(e) => setReviewDraft((prev) => ({
                                                ...prev,
                                                [item.id]: { ...draft, comment: e.target.value },
                                            }))}
                                        />
                                        <label className="checkbox-row">
                                            <input
                                                type="checkbox"
                                                checked={Boolean(draft.is_anonymous)}
                                                onChange={(e) => setReviewDraft((prev) => ({
                                                    ...prev,
                                                    [item.id]: {
                                                        ...draft,
                                                        is_anonymous: e.target.checked,
                                                    },
                                                }))}
                                            />
                                            <span>
                                                Анонимно — в профиле юриста будет виден
                                                только рейтинг, без имени
                                            </span>
                                        </label>
                                        <button
                                            className="btn btn-primary btn-sm"
                                            onClick={() => handleReview(item.id)}
                                            disabled={busyId === item.id || !draft.rating}
                                        >
                                            {busyId === item.id ? 'Отправляем…' : 'Отправить отзыв'}
                                        </button>
                                    </div>
                                )}
                            </article>
                        );
                    })
                )}
            </div>
        </div>
    );
}
