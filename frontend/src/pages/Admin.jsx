import React, { useCallback, useEffect, useState } from 'react';
import { api } from '../Api';

const STATUS_LABELS = {
    pending: 'На проверке',
    approved: 'Одобрен',
    rejected: 'Отклонён',
    empty: 'Не загружен',
};

const statusClass = (status) => {
    if (status === 'approved') return 'status-confirmed';
    if (status === 'rejected') return 'status-cancelled';
    return 'status-pending';
};

const OUTCOMES = { win: 'Выиграно', loss: 'Проиграно', settled: 'Мировое соглашение' };

const fmtDateTime = (iso) => (iso ? new Date(iso).toLocaleString('ru-RU', {
    day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit',
}) : '—');

export default function Admin() {
    const [profile, setProfile] = useState(null);
    const [stats, setStats] = useState(null);
    const [lawyers, setLawyers] = useState([]);
    const [pendingReviews, setPendingReviews] = useState([]);
    const [allAppointments, setAllAppointments] = useState([]);
    const [filter, setFilter] = useState('pending');
    const [outcomeFilter, setOutcomeFilter] = useState('pending');
    const [outcomes, setOutcomes] = useState([]);
    const [error, setError] = useState('');
    const [notice, setNotice] = useState('');
    const [loading, setLoading] = useState(true);
    const [busyId, setBusyId] = useState(null);
    const [busyOutcomeId, setBusyOutcomeId] = useState(null);

    const load = useCallback(async (status = filter, verification = outcomeFilter) => {
        const [pending, statsData, outcomeList, reviews, appointments] = await Promise.all([
            api.getPendingDiplomas(status),
            api.getAdminStats(),
            api.getOutcomeReview(verification),
            api.getPendingReviews(),
            api.getMyAppointments(),
        ]);
        setLawyers(pending);
        setStats(statsData);
        setOutcomes(outcomeList);
        setPendingReviews(reviews);
        setAllAppointments(appointments);
    }, [filter, outcomeFilter]);

    const handleModerateReview = async (appointmentId, decision) => {
        setBusyOutcomeId(appointmentId);
        setError('');
        setNotice('');
        try {
            await api.moderateReview(appointmentId, decision);
            setNotice(decision === 'approve' ? 'Отзыв опубликован.' : 'Отзыв отклонён.');
            await load(filter);
        } catch (err) {
            setError(err.message);
        } finally {
            setBusyOutcomeId(null);
        }
    };

    const handleOverridePrice = async (item) => {
        const raw = window.prompt(
            `Новая итоговая стоимость для «${item.service_name}» (сейчас ${item.final_price ?? item.estimated_price} руб.):`,
            String(item.final_price ?? item.estimated_price ?? ''),
        );
        if (raw === null) return;
        const comment = window.prompt('Причина ручного изменения цены (обязательно):', '');
        if (comment === null) return;
        if (!comment.trim()) {
            setError('Без комментария менять цену запрещено.');
            return;
        }
        setBusyId(item.id);
        setError('');
        setNotice('');
        try {
            await api.overrideAppointmentPrice(item.id, {
                final_price: raw.trim().replace(',', '.'),
                comment: comment.trim(),
            });
            setNotice('Цена изменена, комментарий сохранён в истории.');
            await load(filter);
        } catch (err) {
            setError(err.message);
        } finally {
            setBusyId(null);
        }
    };

    useEffect(() => {
        (async () => {
            try {
                const me = await api.getProfile();
                setProfile(me);
                if (me.role !== 'admin' && !me.is_staff) {
                    setError('Доступ к админ-панели есть только у администратора.');
                    return;
                }
                await load(filter);
            } catch (err) {
                setError(err.message || 'Не удалось загрузить панель администратора');
            } finally {
                setLoading(false);
            }
        })();
    }, [load, filter]);

    const handleVerify = async (id, status) => {
        setBusyId(id);
        setError('');
        setNotice('');
        try {
            await api.verifyLawyer(id, status);
            setNotice(status === 'approved' ? 'Диплом одобрен.' : 'Диплом отклонён.');
            await load(filter);
        } catch (err) {
            setError(err.message);
        } finally {
            setBusyId(null);
        }
    };

    const handleVerifyOutcome = async (item, decision) => {
        const note = window.prompt(
            decision === 'approve'
                ? 'Комментарий к проверке (необязательно):'
                : 'Причина отклонения исхода (её увидят юрист и клиент):',
            '',
        );
        if (note === null) return;
        if (decision === 'reject' && !note.trim()) {
            setError('Укажите причину отклонения исхода.');
            return;
        }

        setBusyOutcomeId(item.id);
        setError('');
        setNotice('');
        try {
            await api.verifyOutcome(item.id, { decision, note: note.trim() });
            setNotice(
                decision === 'approve'
                    ? 'Исход подтверждён — он учтён в статистике юриста.'
                    : 'Исход отклонён — в статистику он не попадёт.',
            );
            await load(filter);
        } catch (err) {
            setError(err.message);
        } finally {
            setBusyOutcomeId(null);
        }
    };

    if (loading) {
        return <div className="page-shell"><div className="container"><p>Загружаем панель…</p></div></div>;
    }

    if (error && !profile) {
        return (
            <div className="page-shell">
                <div className="container">
                    <p className="alert alert-error">{error}</p>
                </div>
            </div>
        );
    }

    if (profile && profile.role !== 'admin' && !profile.is_staff) {
        return (
            <div className="page-shell">
                <div className="container">
                    <h1>Доступ запрещён</h1>
                    <p className="alert alert-error">
                        Раздел доступен только администратору платформы.
                    </p>
                </div>
            </div>
        );
    }

    return (
        <div className="page-shell">
            <div className="container">
                <div className="page-head">
                    <div>
                        <h1>Админ-панель</h1>
                        <p className="muted">
                            Модерация дипломов, проверка исходов дел и сводка по платформе
                        </p>
                    </div>
                    <a className="btn btn-ghost" href="/django-admin/" target="_blank" rel="noreferrer">
                        Django-админка
                    </a>
                </div>

                {notice && <p className="alert alert-success">{notice}</p>}
                {error && <p className="alert alert-error">{error}</p>}

                {stats && (
                    <div className="stat-grid">
                        <div className="stat-card">
                            <span className="stat-value">{stats.users_total}</span>
                            <span className="stat-label">Пользователей</span>
                        </div>
                        <div className="stat-card">
                            <span className="stat-value">{stats.lawyers_total}</span>
                            <span className="stat-label">Юристов</span>
                        </div>
                        <div className="stat-card">
                            <span className="stat-value">{stats.pending_diplomas}</span>
                            <span className="stat-label">Дипломов на проверке</span>
                        </div>
                        <div className="stat-card">
                            <span className="stat-value">{stats.appointments_total}</span>
                            <span className="stat-label">Заявок всего</span>
                        </div>
                        <div className="stat-card">
                            <span className="stat-value">{stats.completed_total}</span>
                            <span className="stat-label">Завершено</span>
                        </div>
                        <div className="stat-card">
                            <span className="stat-value">{stats.outcomes_pending || 0}</span>
                            <span className="stat-label">Исходов на проверке</span>
                        </div>
                        <div className="stat-card">
                            <span className="stat-value">{stats.avg_review || '—'}</span>
                            <span className="stat-label">Средняя оценка</span>
                        </div>
                    </div>
                )}

                <section className="panel">
                    <div className="panel-head">
                        <h2 className="section-title">Проверка дипломов юристов</h2>
                        <select className="input input-compact" value={filter}
                            onChange={(e) => setFilter(e.target.value)}>
                            <option value="pending">На проверке</option>
                            <option value="approved">Одобренные</option>
                            <option value="rejected">Отклонённые</option>
                            <option value="all">Все</option>
                        </select>
                    </div>

                    {lawyers.length === 0 ? (
                        <p className="muted">Записей с таким статусом нет.</p>
                    ) : (
                        lawyers.map((lawyer) => (
                            <div key={lawyer.id} className="moderation-row">
                                <div>
                                    <strong>{lawyer.username}</strong>
                                    <span className="muted"> · {lawyer.category?.name || 'без специализации'}</span>
                                    <div className="muted">
                                        {lawyer.email}
                                        {' · '}
                                        <span className={`status-badge ${statusClass(lawyer.diploma_status)}`}>
                                            {STATUS_LABELS[lawyer.diploma_status] || lawyer.diploma_status}
                                        </span>
                                    </div>
                                    {lawyer.diploma_file && (
                                        <a href={lawyer.diploma_file} target="_blank" rel="noreferrer">
                                            Открыть скан диплома
                                        </a>
                                    )}
                                </div>
                                <div className="actions-row">
                                    <button className="btn btn-success btn-sm"
                                        onClick={() => handleVerify(lawyer.id, 'approved')}
                                        disabled={busyId === lawyer.id || lawyer.diploma_status === 'approved'}>
                                        Одобрить
                                    </button>
                                    <button className="btn btn-danger btn-sm"
                                        onClick={() => handleVerify(lawyer.id, 'rejected')}
                                        disabled={busyId === lawyer.id || lawyer.diploma_status === 'rejected'}>
                                        Отклонить
                                    </button>
                                </div>
                            </div>
                        ))
                    )}
                </section>

                <section className="panel">
                    <h2 className="section-title">Модерация отзывов</h2>
                    <p className="muted">
                        Новые отзывы публикуются только после проверки администратором.
                        Анонимные отзывы отображаются в профиле юриста без имени клиента.
                    </p>
                    {pendingReviews.length === 0 ? (
                        <p className="muted">Отзывов, ожидающих модерации, нет.</p>
                    ) : (
                        pendingReviews.map((review) => (
                            <div key={review.id} className="moderation-row">
                                <div>
                                    <strong>★ {review.rating} из 5</strong>
                                    <span className="muted">
                                        {' · '}{review.client_username}
                                        {review.is_anonymous ? ' (анонимно)' : ''}
                                    </span>
                                    <div className="muted">
                                        {review.comment || 'Без комментария'}
                                        {' · '}{fmtDateTime(review.created_at)}
                                    </div>
                                </div>
                                <div className="actions-row">
                                    <button className="btn btn-success btn-sm"
                                        onClick={() => handleModerateReview(review.appointment, 'approve')}
                                        disabled={busyOutcomeId === review.appointment}>
                                        Опубликовать
                                    </button>
                                    <button className="btn btn-danger btn-sm"
                                        onClick={() => handleModerateReview(review.appointment, 'reject')}
                                        disabled={busyOutcomeId === review.appointment}>
                                        Отклонить
                                    </button>
                                </div>
                            </div>
                        ))
                    )}
                </section>

                <section className="panel">
                    <h2 className="section-title">Цены записей</h2>
                    <p className="muted">
                        Цена рассчитывается автоматически по услуге. Ручное изменение
                        доступно только администратору и требует обязательного комментария.
                    </p>
                    {allAppointments.length === 0 ? (
                        <p className="muted">Записей нет.</p>
                    ) : (
                        allAppointments.map((item) => (
                            <div key={item.id} className="moderation-row">
                                <div>
                                    <strong>{item.service_name}</strong>
                                    <span className="muted">
                                        {' · '}клиент {item.client_username}
                                        {' · '}юрист {item.lawyer_username}
                                        {' · '}{item.status_label || item.status}
                                    </span>
                                    <div className="muted">
                                        Расчётная: {item.estimated_price} руб.
                                        {' · '}Итоговая: {item.final_price ?? 'не зафиксирована'}
                                    </div>
                                </div>
                                <div className="actions-row">
                                    <button className="btn btn-ghost btn-sm"
                                        onClick={() => handleOverridePrice(item)}
                                        disabled={busyId === item.id}>
                                        Изменить цену
                                    </button>
                                </div>
                            </div>
                        ))
                    )}
                </section>

                <section className="panel">
                    <div className="panel-head">
                        <h2 className="section-title">Проверка исходов дел по документу</h2>
                        <select className="input input-compact" value={outcomeFilter}
                            onChange={(e) => setOutcomeFilter(e.target.value)}>
                            <option value="pending">На проверке</option>
                            <option value="approved">Подтверждённые</option>
                            <option value="rejected">Отклонённые</option>
                            <option value="all">Все исходы</option>
                        </select>
                    </div>
                    <p className="muted">
                        Сервис не подключён к судебным базам, поэтому исход дела не
                        определяется автоматически: его фиксирует юрист, а вы проверяете
                        по приложенному документу (решение суда, постановление и т.п.).
                        Неподтверждённый исход не учитывается в статистике и рейтинге
                        юриста — в зачёт идут только проверенные вами результаты.
                    </p>

                    {outcomes.length === 0 ? (
                        <p className="muted">Исходов с таким статусом нет.</p>
                    ) : (
                        outcomes.map((item) => {
                            const verified = Boolean(item.outcome_verified);
                            const rejected = !verified && Boolean(item.outcome_verification_note);
                            return (
                                <div key={item.id} className="moderation-row">
                                    <div>
                                        <strong>{item.service_name}</strong>
                                        <span className="muted">
                                            {' · '}юрист {item.lawyer_username}
                                            {' · '}клиент {item.client_username}
                                        </span>
                                        <div className="muted">
                                            {item.court_date
                                                ? `Дата суда: ${new Date(`${item.court_date}T00:00:00`).toLocaleDateString('ru-RU')}`
                                                : fmtDateTime(item.slot_start_time)}
                                            {item.case_number && ` · Дело № ${item.case_number}`}
                                            {' · '}исход:{' '}
                                            <strong>{OUTCOMES[item.outcome] || item.outcome}</strong>
                                            {' · '}
                                            <span className={`status-badge ${verified
                                                ? 'status-confirmed'
                                                : (rejected ? 'status-cancelled' : 'status-pending')}`}>
                                                {verified
                                                    ? 'Подтверждён'
                                                    : (rejected ? 'Отклонён' : 'На проверке')}
                                            </span>
                                            {item.outcome_verification_note && (
                                                <> · {item.outcome_verification_note}</>
                                            )}
                                        </div>
                                        {item.outcome_document_url ? (
                                            <a href={item.outcome_document_url}
                                                target="_blank" rel="noreferrer">
                                                Открыть документ об исходе
                                            </a>
                                        ) : (
                                            <span className="muted">Документ не приложен</span>
                                        )}
                                    </div>
                                    <div className="actions-row">
                                        <button className="btn btn-success btn-sm"
                                            onClick={() => handleVerifyOutcome(item, 'approve')}
                                            disabled={busyOutcomeId === item.id || verified
                                                || !item.outcome_document_url}
                                            title={item.outcome_document_url
                                                ? 'Подтвердить исход по документу'
                                                : 'Сначала нужен документ от юриста'}>
                                            Подтвердить
                                        </button>
                                        <button className="btn btn-danger btn-sm"
                                            onClick={() => handleVerifyOutcome(item, 'reject')}
                                            disabled={busyOutcomeId === item.id || rejected}>
                                            Отклонить
                                        </button>
                                    </div>
                                </div>
                            );
                        })
                    )}
                </section>
            </div>
        </div>
    );
}
