import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { api } from '../Api';

const STATUSES = {
    pending: { text: 'Ожидает юриста', className: 'status-pending' },
    confirmed: { text: 'Подтверждено', className: 'status-confirmed' },
    completed: { text: 'Завершено', className: 'status-completed' },
    cancelled: { text: 'Отменено', className: 'status-cancelled' },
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

            if (!(lawyerId && slotId && serviceId) || pendingProcessed.current) return;
            pendingProcessed.current = true;

            try {
                await api.createAppointment({
                    lawyer: Number(lawyerId),
                    service: Number(serviceId),
                    slot: Number(slotId),
                });
                ['pending_lawyer_id', 'pending_slot_id', 'pending_service_id', 'pending_problem']
                    .forEach((key) => localStorage.removeItem(key));
                setNotice('Запись создана. Юрист скоро её подтвердит.');
            } catch (err) {
                setError(err.message || 'Не удалось завершить запись. Выберите слот заново.');
                ['pending_lawyer_id', 'pending_slot_id', 'pending_service_id']
                    .forEach((key) => localStorage.removeItem(key));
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
            });
            setNotice('Спасибо за отзыв! Он учтён в рейтинге юриста.');
            setReviewDraft((prev) => ({ ...prev, [id]: { rating: 0, comment: '' } }));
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

                {notice && <p className="alert alert-success">{notice}</p>}
                {error && <p className="alert alert-error">{error}</p>}

                <div className="stat-grid">
                    <div className="stat-card">
                        <span className="stat-value">{appointments.length}</span>
                        <span className="stat-label">Всего заявок</span>
                    </div>
                    <div className="stat-card">
                        <span className="stat-value">{counts.pending || 0}</span>
                        <span className="stat-label">Ожидают</span>
                    </div>
                    <div className="stat-card">
                        <span className="stat-value">{counts.confirmed || 0}</span>
                        <span className="stat-label">Подтверждено</span>
                    </div>
                    <div className="stat-card">
                        <span className="stat-value">{counts.completed || 0}</span>
                        <span className="stat-label">Завершено</span>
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
                        const canCancel = ['pending', 'confirmed'].includes(item.status)
                            && item.slot_start_time
                            && new Date(item.slot_start_time) > new Date();
                        const canReview = item.status === 'completed' && !item.review;
                        const draft = reviewDraft[item.id] || { rating: 0, comment: '' };

                        return (
                            <article key={item.id} className="panel case-card">
                                <div className="case-head">
                                    <div>
                                        <h3>{item.service_name}</h3>
                                        <p className="muted">Юрист: {item.lawyer_username}</p>
                                    </div>
                                    <span className={`status-badge ${status.className}`}>{status.text}</span>
                                </div>

                                <div className="case-grid">
                                    <div><span className="muted">Дата и время</span><strong>{fmtDateTime(item.slot_start_time)}</strong></div>
                                    <div><span className="muted">Стоимость</span><strong>{item.estimated_price != null ? `${item.estimated_price} ₽` : '—'}</strong></div>
                                    <div><span className="muted">Прогноз успеха</span><strong>{item.predicted_success != null ? `${Math.round(item.predicted_success * 100)}%` : '—'}</strong></div>
                                    <div><span className="muted">Создана</span><strong>{fmtDateTime(item.created_at)}</strong></div>
                                </div>

                                {item.outcome && (
                                    <p className="muted">Итог дела: <strong>{OUTCOMES[item.outcome] || item.outcome}</strong></p>
                                )}

                                {item.review && (
                                    <div className="review-box">
                                        <Stars value={item.review.rating} />
                                        <span className="muted">{item.review.comment || 'Без комментария'}</span>
                                    </div>
                                )}

                                {item.cancellation_reason && (
                                    <p className="alert alert-error">
                                        Причина отмены: {item.cancellation_reason}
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
