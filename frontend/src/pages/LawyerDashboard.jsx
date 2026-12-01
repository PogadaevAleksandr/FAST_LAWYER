import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../Api';

const STATUSES = {
    pending: { text: 'Ожидает подтверждения', className: 'status-pending' },
    confirmed: { text: 'Подтверждено', className: 'status-confirmed' },
    completed: { text: 'Завершено', className: 'status-completed' },
    cancelled: { text: 'Отменено', className: 'status-cancelled' },
};

const OUTCOMES = { win: 'Выиграно', loss: 'Проиграно' };

const fmtDateTime = (iso) => (iso ? new Date(iso).toLocaleString('ru-RU', {
    day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit',
}) : '—');

export default function LawyerDashboard() {
    const [profile, setProfile] = useState(null);
    const [appointments, setAppointments] = useState([]);
    const [slots, setSlots] = useState([]);
    const [services, setServices] = useState([]);
    const [form, setForm] = useState({ date: '', start_time: '', service: '' });
    const [error, setError] = useState('');
    const [notice, setNotice] = useState('');
    const [loading, setLoading] = useState(true);
    const [busyId, setBusyId] = useState(null);
    const [creating, setCreating] = useState(false);
    const [uploadingAvatar, setUploadingAvatar] = useState(false);
    const [bio, setBio] = useState('');
    const [savingBio, setSavingBio] = useState(false);
    const [outcomeDrafts, setOutcomeDrafts] = useState({});
    // Время на клиенте обновляем, чтобы кнопки завершения появлялись
    // ровно после начала консультации, даже если страница открыта давно.
    const [nowMs, setNowMs] = useState(() => Date.now());

    useEffect(() => {
        const timer = setInterval(() => setNowMs(Date.now()), 30000);
        return () => clearInterval(timer);
    }, []);

    const loadData = useCallback(async () => {
        const me = await api.getProfile();
        setProfile(me);
        setBio(me.bio || '');
        const [apps, slotList] = await Promise.all([
            api.getMyAppointments(),
            api.getMySlots(me.id),
        ]);
        setAppointments(apps);
        // Прошедшие слоты не удаляем из базы: «просроченность» считается
        // на сервере (is_past) и просто показывается отдельным статусом.
        // В списке сначала идут предстоящие, затем прошедшие.
        setSlots([...slotList].sort((a, b) => {
            if (Boolean(a.is_past) !== Boolean(b.is_past)) {
                return a.is_past ? 1 : -1;
            }
            return new Date(a.start_time) - new Date(b.start_time);
        }));
    }, []);

    useEffect(() => {
        (async () => {
            try {
                await loadData();
                const data = await api.getServices();
                setServices(data);
            } catch (err) {
                setError(err.message || 'Не удалось загрузить данные');
            } finally {
                setLoading(false);
            }
        })();
    }, [loadData]);

    const approved = profile?.diploma_status === 'approved';
    const today = new Date().toISOString().slice(0, 10);

    // Бэкенд дополнительно проверяет это же условие по slot.start_time.
    const slotHasStarted = (item) => (
        !item.slot_start_time
        || new Date(item.slot_start_time).getTime() <= nowMs
    );

    const selectedService = useMemo(
        () => services.find((service) => String(service.id) === String(form.service)),
        [services, form.service],
    );

    const winStats = useMemo(() => {
        // В статистику идут только исходы, проверенные администратором.
        const decided = appointments.filter((item) => item.outcome && item.outcome_verified);
        const wins = decided.filter((item) => item.outcome === 'win').length;
        return {
            total: decided.length,
            wins,
            rate: decided.length ? Math.round((wins / decided.length) * 100) : null,
        };
    }, [appointments]);

    const pendingOutcomes = useMemo(
        () => appointments.filter((item) => item.outcome && !item.outcome_verified).length,
        [appointments],
    );

    const handleAvatarUpload = async (event) => {
        const file = event.target.files?.[0];
        event.target.value = '';
        if (!file) return;
        const formData = new FormData();
        formData.append('avatar', file);
        setUploadingAvatar(true);
        setError('');
        setNotice('');
        try {
            await api.updateProfile(formData);
            setNotice('Фото профиля обновлено.');
            await loadData();
        } catch (err) {
            setError(err.message || 'Не удалось загрузить фото.');
        } finally {
            setUploadingAvatar(false);
        }
    };

    const runAction = async (id, action) => {
        setBusyId(id);
        setError('');
        setNotice('');
        try {
            await action();
            await loadData();
        } catch (err) {
            setError(err.message);
        } finally {
            setBusyId(null);
        }
    };

    const handleConfirm = (id) => runAction(id, async () => {
        await api.confirmAppointment(id);
        setNotice('Заявка подтверждена.');
    });

    const handleCancel = (id, status = 'pending') => {
        const isDecline = status === 'pending';
        const reason = window.prompt(
            isDecline
                ? 'Причина отклонения заявки (клиент её увидит):'
                : 'Причина отмены записи (клиент её увидит):',
            '',
        );
        if (reason === null) return;
        runAction(id, async () => {
            await api.cancelAppointment(id, reason.trim());
            setNotice(isDecline ? 'Заявка отклонена.' : 'Запись отменена.');
        });
    };

    const handleSaveBio = async () => {
        setSavingBio(true);
        setError('');
        setNotice('');
        try {
            await api.updateProfile({ bio });
            setNotice('Информация о себе сохранена.');
            await loadData();
        } catch (err) {
            setError(err.message || 'Не удалось сохранить информацию о себе.');
        } finally {
            setSavingBio(false);
        }
    };

    const handleComplete = (id) => runAction(id, async () => {
        await api.completeAppointment(id);
        setNotice('Консультация завершена. Клиент может оставить отзыв.');
    });

    const updateOutcomeDraft = (id, patch) => setOutcomeDrafts((prev) => ({
        ...prev,
        [id]: { outcome: 'win', ...(prev[id] || {}), ...patch },
    }));

    const handleCourtComplete = (id) => {
        const draft = outcomeDrafts[id] || { outcome: 'win', document: null };
        if (!draft.document) {
            setError(
                'Приложите документ об исходе дела — без него администратор '
                + 'не подтвердит результат.',
            );
            return;
        }
        runAction(id, async () => {
            await api.completeAppointment(id, draft.outcome, draft.document || null);
            setNotice(
                'Дело завершено. Исход отправлен администратору на проверку по документу.',
            );
            setOutcomeDrafts((prev) => ({
                ...prev,
                [id]: { outcome: 'win', document: null },
            }));
        });
    };

    const handleDeleteSlot = (slot) => {
        if (!window.confirm('Удалить свободный слот?')) return;
        runAction(slot.id, async () => {
            await api.deleteSlot(slot.id);
            setNotice('Слот удалён.');
        });
    };

    const handleCreateSlot = async (e) => {
        e.preventDefault();
        setError('');
        setNotice('');

        if (!form.date || !form.start_time || !form.service || !selectedService) {
            setError('Выберите услугу, дату и время начала.');
            return;
        }

        const start = new Date(`${form.date}T${form.start_time}:00`);
        if (Number.isNaN(start.getTime()) || start < new Date()) {
            setError('Нельзя создать слот на прошедшее время.');
            return;
        }
        const end = new Date(start.getTime() + selectedService.duration_minutes * 60000);

        setCreating(true);
        try {
            await api.createSlot({
                service: Number(form.service),
                start_time: start.toISOString(),
                end_time: end.toISOString(),
            });
            setForm({ date: '', start_time: '', service: '' });
            setNotice('Слот создан — клиенты увидят его на главной.');
            await loadData();
        } catch (err) {
            setError(`Ошибка создания слота: ${err.message}`);
        } finally {
            setCreating(false);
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
                        <h1>Кабинет юриста</h1>
                        <p className="muted">Добро пожаловать, {profile?.full_name || profile?.username}!</p>
                    </div>
                    <div className="header-actions">
                        <label className="avatar-upload" title="Загрузить фото профиля">
                            {profile?.avatar
                                ? <img src={profile.avatar} alt="Фото профиля" />
                                : <span>{(profile?.full_name || profile?.username || '?').trim().charAt(0).toUpperCase()}</span>}
                            <input
                                type="file"
                                accept="image/*"
                                onChange={handleAvatarUpload}
                                hidden
                                disabled={uploadingAvatar}
                            />
                            <small>{uploadingAvatar ? 'Загрузка…' : 'Фото'}</small>
                        </label>
                        <Link to="/" className="btn btn-ghost">На главную</Link>
                    </div>
                </div>

                <p className="muted">
                    Практика: {profile?.categories?.length
                        ? profile.categories.map((cat) => cat.name).join(' · ')
                        : profile?.category?.name || 'не указана'}
                </p>

                {counts.pending > 0 && approved && (
                    <p className="alert alert-info">
                        Требуют подтверждения: {counts.pending}. Клиенты ждут вашего ответа —
                        подтвердите заявку или отклоните с причиной.
                    </p>
                )}

                {pendingOutcomes > 0 && (
                    <p className="alert alert-info">
                        Исходов на проверке у администратора: {pendingOutcomes}.
                        Они появятся в статистике после проверки документа.
                    </p>
                )}

                <div className={`panel diploma-banner ${approved ? 'diploma-approved' : 'diploma-pending'}`}>
                    <div>
                        <strong>
                            {approved
                                ? 'Диплом подтверждён — вы можете принимать клиентов'
                                : 'Диплом на проверке администратором'}
                        </strong>
                        <p className="muted">
                            {approved
                                ? 'Публикуйте слоты, подтверждайте заявки и завершайте консультации.'
                                : 'Пока диплом не одобрен, создание слотов и работа с заявками недоступны.'}
                        </p>
                    </div>
                    <span className={`status-badge ${approved ? 'status-confirmed' : 'status-pending'}`}>
                        {approved ? 'Одобрен' : profile?.diploma_status === 'rejected' ? 'Отклонён' : 'Проверяется'}
                    </span>
                </div>

                {notice && <p className="alert alert-success">{notice}</p>}
                {error && <p className="alert alert-error">{error}</p>}

                <div className="stat-grid">
                    <div className="stat-card">
                        <span className="stat-value">{counts.pending || 0}</span>
                        <span className="stat-label">Новые заявки</span>
                    </div>
                    <div className="stat-card">
                        <span className="stat-value">{counts.confirmed || 0}</span>
                        <span className="stat-label">Подтверждено</span>
                    </div>
                    <div className="stat-card">
                        <span className="stat-value">{counts.completed || 0}</span>
                        <span className="stat-label">Завершено</span>
                    </div>
                    <div className="stat-card">
                        <span className="stat-value">
                            {profile?.success_score != null ? `${Math.round(profile.success_score * 100)}%` : '—'}
                        </span>
                        <span className="stat-label">Индекс успеха</span>
                    </div>
                    <div className="stat-card">
                        <span className="stat-value">
                            {winStats.rate != null ? `${winStats.rate}%` : '—'}
                        </span>
                        <span className="stat-label">
                            Процент побед{winStats.total ? ` (${winStats.wins} из ${winStats.total})` : ''}
                        </span>
                    </div>
                </div>

                <section className="panel">
                    <h2 className="section-title">О себе</h2>
                    <p className="muted">
                        Этот текст клиенты увидят в вашем публичном профиле.
                    </p>
                    <textarea
                        className="input"
                        rows={4}
                        maxLength={1000}
                        placeholder="Опыт, специализация, подход к работе…"
                        value={bio}
                        onChange={(e) => setBio(e.target.value)}
                    />
                    <div className="actions-row" style={{ marginTop: 10 }}>
                        <button
                            type="button"
                            className="btn btn-primary"
                            onClick={handleSaveBio}
                            disabled={savingBio || bio === (profile?.bio || '')}
                        >
                            {savingBio ? 'Сохраняем…' : 'Сохранить'}
                        </button>
                        <span className="muted">{bio.length}/1000</span>
                    </div>
                </section>

                <section className="panel">
                    <h2 className="section-title">Входящие заявки</h2>
                    {appointments.length === 0 ? (
                        <p className="muted">
                            Заявок пока нет. Опубликуйте слоты — клиенты смогут записаться.
                        </p>
                    ) : (
                        <div className="table-wrap">
                            <table className="data-table">
                                <thead>
                                    <tr>
                                        <th>Клиент</th>
                                        <th>Услуга</th>
                                        <th>Время</th>
                                        <th>Цена</th>
                                        <th>Статус</th>
                                        <th>Действия</th>
                                    </tr>
                                </thead>
                                <tbody>
                                    {appointments.map((item) => {
                                        const status = STATUSES[item.status] || { text: item.status, className: '' };
                                        const outcomeDraft = outcomeDrafts[item.id]
                                            || { outcome: 'win', document: null };
                                        return (
                                            <tr key={item.id}>
                                                <td>{item.client_username}</td>
                                                <td>{item.service_name}</td>
                                                <td>{fmtDateTime(item.slot_start_time)}</td>
                                                <td>{item.estimated_price != null ? `${item.estimated_price} ₽` : '—'}</td>
                                                <td>
                                                    <span className={`status-badge ${status.className}`}>
                                                        {status.text}
                                                    </span>
                                                </td>
                                                <td>
                                                    <div className="actions-row">
                                                        {item.status === 'pending' && approved && (
                                                            <>
                                                                <button className="btn btn-success btn-sm"
                                                                    onClick={() => handleConfirm(item.id)}
                                                                    disabled={busyId === item.id}>
                                                                    Подтвердить
                                                                </button>
                                                                <button className="btn btn-danger btn-sm"
                                                                    onClick={() => handleCancel(item.id, 'pending')}
                                                                    disabled={busyId === item.id}>
                                                                    Отклонить
                                                                </button>
                                                            </>
                                                        )}
                                                        {item.status === 'confirmed' && approved && (
                                                            slotHasStarted(item) ? (
                                                                item.is_court_case ? (
                                                                    <div className="outcome-form">
                                                                        <select
                                                                            className="input input-compact"
                                                                            value={outcomeDraft.outcome || 'win'}
                                                                            onChange={(e) => updateOutcomeDraft(
                                                                                item.id, { outcome: e.target.value },
                                                                            )}
                                                                        >
                                                                            <option value="win">Выиграно</option>
                                                                            <option value="loss">Проиграно</option>
                                                                        </select>
                                                                        <div className="file-picker">
                                                                            <label className="btn btn-ghost btn-sm file-picker-btn">
                                                                                {outcomeDraft.document ? 'Заменить файл' : 'Выбрать файл'}
                                                                                <input
                                                                                    className="file-input-hidden"
                                                                                    type="file"
                                                                                    accept=".pdf,.jpg,.jpeg,.png,.doc,.docx"
                                                                                    onChange={(e) => updateOutcomeDraft(
                                                                                        item.id,
                                                                                        { document: e.target.files?.[0] || null },
                                                                                    )}
                                                                                />
                                                                            </label>
                                                                            <span
                                                                                className={`file-picker-name${outcomeDraft.document ? ' has-file' : ''}`}
                                                                                title={outcomeDraft.document?.name || ''}
                                                                            >
                                                                                {outcomeDraft.document
                                                                                    ? outcomeDraft.document.name
                                                                                    : 'Файл не выбран'}
                                                                            </span>
                                                                            {outcomeDraft.document && (
                                                                                <button
                                                                                    type="button"
                                                                                    className="btn btn-ghost btn-sm"
                                                                                    onClick={() => updateOutcomeDraft(
                                                                                        item.id, { document: null },
                                                                                    )}
                                                                                >
                                                                                    Убрать
                                                                                </button>
                                                                            )}
                                                                        </div>
                                                                        <button className="btn btn-success btn-sm"
                                                                            onClick={() => handleCourtComplete(item.id)}
                                                                            disabled={busyId === item.id}>
                                                                            Завершить и отправить на проверку
                                                                        </button>
                                                                        <span className="muted outcome-hint">
                                                                            Приложите решение суда: исход проверит
                                                                            администратор, и только после этого он
                                                                            попадёт в статистику и рейтинг.
                                                                        </span>
                                                                    </div>
                                                                ) : (
                                                                    <button className="btn btn-primary btn-sm"
                                                                        onClick={() => handleComplete(item.id)}
                                                                        disabled={busyId === item.id}>
                                                                        Завершить
                                                                    </button>
                                                                )
                                                            ) : (
                                                                <span className="muted">
                                                                    Завершение станет доступно после начала
                                                                    встречи ({fmtDateTime(item.slot_start_time)}).
                                                                </span>
                                                            )
                                                        )}
                                                        {item.status === 'confirmed' && approved && (
                                                            <button className="btn btn-ghost btn-sm"
                                                                onClick={() => handleCancel(item.id, 'confirmed')}
                                                                disabled={busyId === item.id}>
                                                                Отменить
                                                            </button>
                                                        )}
                                                        {item.status === 'completed' && (
                                                            <span className="muted">
                                                                {item.outcome ? (OUTCOMES[item.outcome] || item.outcome) : 'Без исхода'}
                                                                {item.outcome && (
                                                                    item.outcome_verified
                                                                        ? ' · проверен администратором'
                                                                        : ' · на проверке у администратора'
                                                                )}
                                                                {item.outcome_confirmed_by_client ? ' · клиент подтвердил' : ''}
                                                                {item.outcome_document_url && (
                                                                    <> · <a href={item.outcome_document_url}
                                                                        target="_blank" rel="noreferrer">документ</a></>
                                                                )}
                                                                {item.outcome_verification_note
                                                                    ? ` · ${item.outcome_verification_note}` : ''}
                                                                {item.review ? ` · ★ ${item.review.rating}` : ''}
                                                            </span>
                                                        )}
                                                        {item.status === 'cancelled' && (
                                                            <span className="muted">
                                                                Отменено
                                                                {item.cancellation_reason ? `: ${item.cancellation_reason}` : ''}
                                                            </span>
                                                        )}
                                                        {!approved && ['pending', 'confirmed'].includes(item.status) && (
                                                            <span className="muted">Нужно одобрение диплома</span>
                                                        )}
                                                    </div>
                                                </td>
                                            </tr>
                                        );
                                    })}
                                </tbody>
                            </table>
                        </div>
                    )}
                </section>

                <section className="panel">
                    <div className="panel-head">
                        <h2 className="section-title">Мои слоты ({slots.length})</h2>
                    </div>

                    {slots.length === 0 ? (
                        <p className="muted">Слотов пока нет.</p>
                    ) : (
                        <ul className="slot-list">
                            {slots.map((slot) => (
                                <li key={slot.id}>
                                    <div>
                                        <strong>{fmtDateTime(slot.start_time)}</strong>
                                        <span className="muted"> · {slot.service_name}</span>
                                        {slot.price != null && <span className="muted"> · {slot.price} ₽</span>}
                                    </div>
                                    <div className="actions-row">
                                        <span className={`status-badge ${
                                            slot.is_past
                                                ? 'status-past'
                                                : slot.is_booked
                                                    ? 'status-confirmed'
                                                    : 'status-pending'
                                        }`}>
                                            {slot.is_past
                                                ? 'Прошёл'
                                                : slot.is_booked
                                                    ? 'Занят'
                                                    : 'Свободен'}
                                        </span>
                                        {slot.is_past && (
                                            <span className="muted">время слота уже прошло</span>
                                        )}
                                        {!slot.is_booked && approved && (
                                            <button className="btn btn-danger btn-sm"
                                                onClick={() => handleDeleteSlot(slot)}
                                                disabled={busyId === slot.id}>
                                                Удалить
                                            </button>
                                        )}
                                    </div>
                                </li>
                            ))}
                        </ul>
                    )}

                    <h3 className="section-title" style={{ marginTop: 28 }}>Создать слот</h3>
                    {!approved && (
                        <p className="alert alert-error">
                            Создание слотов станет доступно после одобрения диплома администратором.
                        </p>
                    )}
                    <form className="form-grid" onSubmit={handleCreateSlot}>
                        <select className="input" value={form.service} disabled={!approved}
                            onChange={(e) => setForm({ ...form, service: e.target.value })} required>
                            <option value="">Услуга…</option>
                            {services.map((service) => (
                                <option key={service.id} value={service.id}>
                                    {service.name} · {service.duration_minutes} мин
                                </option>
                            ))}
                        </select>
                        <input className="input" type="date" value={form.date} min={today}
                            disabled={!approved}
                            onChange={(e) => setForm({ ...form, date: e.target.value })} required />
                        <input className="input" type="time" value={form.start_time}
                            disabled={!approved}
                            onChange={(e) => setForm({ ...form, start_time: e.target.value })} required />
                        <button type="submit" className="btn btn-primary" disabled={!approved || creating}>
                            {creating ? 'Создаём…' : 'Создать слот'}
                        </button>
                    </form>
                    {selectedService && form.start_time && (
                        <p className="muted" style={{ marginTop: 10 }}>
                            Слот: {form.start_time} – {
                                new Date(new Date(`${form.date}T${form.start_time}:00`).getTime()
                                    + selectedService.duration_minutes * 60000)
                                    .toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' })
                            } ({selectedService.duration_minutes} мин)
                        </p>
                    )}
                </section>
            </div>
        </div>
    );
}
