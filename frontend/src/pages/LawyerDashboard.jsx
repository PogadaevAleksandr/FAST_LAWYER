import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../Api';

const STATUSES = {
    pending: { text: 'Ожидает подтверждения', className: 'status-pending' },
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

const OUTCOMES = { win: 'Выиграно', loss: 'Проиграно', settled: 'Мировое соглашение' };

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

const todayLocalIso = () => {
    const now = new Date();
    return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;
};

const fmtDateNumeric = (value) => {
    if (!value) return '—';
    const date = typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value)
        ? new Date(`${value}T00:00:00`)
        : new Date(value);
    if (Number.isNaN(date.getTime())) return value;
    return date.toLocaleDateString('ru-RU');
};

// Дублирует серверную проверку: суд нельзя отметить раньше даты заседания.
const courtTooEarly = (item) => Boolean(
    item?.scheduled_date && todayLocalIso() < item.scheduled_date,
);

const courtTooEarlyMessage = (item) => (
    'Нельзя подтвердить проведение суда до даты заседания. '
    + `Дата суда: ${fmtDateNumeric(item.scheduled_date)}`
);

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
    const [address, setAddress] = useState('');
    const [savingBio, setSavingBio] = useState(false);
    const [outcomeDrafts, setOutcomeDrafts] = useState({});
    const [hoursDrafts, setHoursDrafts] = useState({});
    const [courtClients, setCourtClients] = useState([]);
    const [courtForm, setCourtForm] = useState({
        client: '',
        court_date: '',
        case_number: '',
        outcome: 'win',
        worked_hours: '',
        document: null,
    });
    const [recordingCase, setRecordingCase] = useState(false);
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
        setAddress(me.address || '');
        const [apps, slotList, courtClientList] = await Promise.all([
            api.getMyAppointments(),
            api.getMySlots(me.id),
            me.diploma_status === 'approved'
                ? api.getCourtClients()
                : Promise.resolve([]),
        ]);
        setAppointments(apps);
        setCourtClients(courtClientList);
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
    const today = todayLocalIso();

    // Бэкенд дополнительно проверяет это же условие по slot.start_time.
    const slotHasStarted = (item) => (
        !item.slot_start_time
        || new Date(item.slot_start_time).getTime() <= nowMs
    );

    const selectedService = useMemo(
        () => services.find((service) => String(service.id) === String(form.service)),
        [services, form.service],
    );

    // Слоты создаются только для консультации: суд занимает день целиком,
    // а составление документа не привязано ко времени.
    const slotServices = useMemo(
        () => services.filter((service) => (service.service_type || 'consultation') === 'consultation'),
        [services],
    );

    const winStats = useMemo(() => {
        // В статистику идут только подтверждённые судебные дела.
        // Консультации (даже со старым полем outcome) не учитываются.
        const decided = appointments.filter((item) => (
            (item.appointment_type === 'court_case' || item.is_court_case)
            && item.outcome
            && item.outcome_verified
        ));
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

    const handleSaveProfile = async () => {
        setSavingBio(true);
        setError('');
        setNotice('');
        try {
            await api.updateProfile({ bio, address: address.trim() });
            setNotice('Профиль сохранён.');
            await loadData();
        } catch (err) {
            setError(err.message || 'Не удалось сохранить профиль.');
        } finally {
            setSavingBio(false);
        }
    };

    const handleComplete = (id) => runAction(id, async () => {
        await api.completeAppointment(id);
        setNotice('Консультация проведена. Клиент может оставить отзыв.');
    });

    const handleCourtDone = (id) => {
        const item = appointments.find((row) => row.id === id);
        if (item && courtTooEarly(item)) {
            setNotice('');
            setError(courtTooEarlyMessage(item));
            return;
        }
        runAction(id, async () => {
            await api.courtDone(id);
            setNotice('Суд отмечен как проведённый. Укажите отработанные часы.');
        });
    };

    const handleSetHours = (id) => {
        const item = appointments.find((row) => row.id === id);
        if (item && courtTooEarly(item)) {
            setNotice('');
            setError(courtTooEarlyMessage(item));
            return;
        }
        const raw = String(hoursDrafts[id] ?? '').trim().replace(',', '.');
        if (!raw || Number(raw) <= 0) {
            setError('Укажите количество отработанных часов больше нуля.');
            return;
        }
        runAction(id, async () => {
            await api.setWorkedHours(id, raw);
            setNotice('Стоимость представительства рассчитана.');
            setHoursDrafts((prev) => ({ ...prev, [id]: '' }));
        });
    };

    const handleStartWork = (id) => runAction(id, async () => {
        await api.startWork(id);
        setNotice('Задача взята в работу.');
    });

    const handleMarkReady = (id) => runAction(id, async () => {
        await api.markReady(id);
        setNotice('Документ готов — клиент может оплатить заказ.');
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

    const handleRecordCourtCase = async (e) => {
        e.preventDefault();
        setError('');
        setNotice('');
        if (!courtForm.client || !courtForm.court_date || !courtForm.outcome) {
            setError('Выберите клиента, дату суда и исход дела.');
            return;
        }
        if (courtForm.court_date > today) {
            setError('Зафиксировать можно только прошедшее судебное дело: дата суда не может быть в будущем.');
            return;
        }
        if (!courtForm.document) {
            setError(
                'Приложите документ об исходе дела — без него администратор '
                + 'не подтвердит результат.',
            );
            return;
        }
        const hours = String(courtForm.worked_hours || '').trim().replace(',', '.');
        if (hours && Number(hours) <= 0) {
            setError('Количество отработанных часов должно быть больше нуля.');
            return;
        }
        const formData = new FormData();
        formData.append('client', courtForm.client);
        formData.append('court_date', courtForm.court_date);
        formData.append('case_number', courtForm.case_number.trim());
        formData.append('outcome', courtForm.outcome);
        if (hours) formData.append('worked_hours', hours);
        formData.append('outcome_document', courtForm.document);

        setRecordingCase(true);
        try {
            await api.recordCourtCase(formData);
            setNotice(
                'Судебное дело зафиксировано. Исход отправлен администратору '
                + 'на проверку по документу.',
            );
            setCourtForm({
                client: '',
                court_date: '',
                case_number: '',
                outcome: 'win',
                worked_hours: '',
                document: null,
            });
            await loadData();
        } catch (err) {
            setError(err.message);
        } finally {
            setRecordingCase(false);
        }
    };

    const handleDeleteSlot = (slot) => {
        const question = slot.is_past ? 'Удалить прошедший слот?' : 'Удалить свободный слот?';
        if (!window.confirm(question)) return;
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
    const newCount = (counts.pending || 0) + (counts.accepted || 0);
    const inWorkCount = (counts.confirmed || 0) + (counts.in_progress || 0)
        + (counts.awaiting_court || 0) + (counts.court_done || 0)
        + (counts.price_calculated || 0);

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

                {newCount > 0 && approved && (
                    <p className="alert alert-info">
                        Новых заявок: {newCount}. Подтвердите консультацию или возьмите
                        документ в работу.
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
                        <span className="stat-value">{newCount}</span>
                        <span className="stat-label">Новые заявки</span>
                    </div>
                    <div className="stat-card">
                        <span className="stat-value">{inWorkCount}</span>
                        <span className="stat-label">В работе</span>
                    </div>
                    <div className="stat-card">
                        <span className="stat-value">
                            {(counts.completed || 0) + (counts.paid || 0)}
                        </span>
                        <span className="stat-label">Завершено / оплачено</span>
                    </div>
                    <div className="stat-card">
                        <span className="stat-value">
                            {profile?.success_score != null ? `${Math.round(profile.success_score * 100)}%` : '—'}
                        </span>
                        <span className="stat-label">Индекс успеха</span>
                    </div>
                    <div className="stat-card">
                        <span className="stat-value">
                            {profile?.competence_score != null
                                ? `${Math.round(profile.competence_score * 100)}%`
                                : '—'}
                        </span>
                        <span className="stat-label">
                            Индекс компетентности
                            {profile?.competence_total_cases
                                ? ` (${profile.competence_wins} побед из ${profile.competence_total_cases})`
                                : ' (судебных дел пока нет)'}
                        </span>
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
                    <h2 className="section-title">Профиль юриста</h2>
                    <p className="muted">
                        Эти данные клиенты увидят в вашем публичном профиле.
                    </p>
                    <div className="field">
                        <label className="field-label" htmlFor="lawyer-address">
                            Адрес приёма
                        </label>
                        <input
                            id="lawyer-address"
                            className="input"
                            type="text"
                            maxLength={255}
                            placeholder="г. Киров, ул. Ленина, д. 102, оф. 305"
                            value={address}
                            onChange={(e) => setAddress(e.target.value)}
                        />
                        <span className="field-hint">
                            Город, улица, дом и офис — клиент увидит адрес в вашем профиле.
                        </span>
                    </div>
                    <div className="field" style={{ marginTop: 14 }}>
                        <label className="field-label" htmlFor="lawyer-bio">
                            О себе
                        </label>
                        <textarea
                            id="lawyer-bio"
                            className="input"
                            rows={4}
                            maxLength={1000}
                            placeholder="Опыт, специализация, подход к работе…"
                            value={bio}
                            onChange={(e) => setBio(e.target.value)}
                        />
                    </div>
                    <div className="actions-row" style={{ marginTop: 10 }}>
                        <button
                            type="button"
                            className="btn btn-primary"
                            onClick={handleSaveProfile}
                            disabled={
                                savingBio
                                || (
                                    bio === (profile?.bio || '')
                                    && address.trim() === (profile?.address || '')
                                )
                            }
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
                                        const isOverduePending = item.status === 'pending'
                                            && item.slot_start_time
                                            && new Date(item.slot_start_time).getTime() <= Date.now();
                                        if (isOverduePending) {
                                            status.text = 'Просрочена';
                                            status.className = 'status-expired';
                                        }
                                        const outcomeDraft = outcomeDrafts[item.id]
                                            || { outcome: 'win', document: null };
                                        const serviceType = item.service_type || 'consultation';
                                        const isCourt = serviceType === 'court';
                                        const isDocument = serviceType === 'document';
                                        let timeCell = fmtDateTime(item.slot_start_time);
                                        if (isCourt) timeCell = fmtDateOnly(item.scheduled_date);
                                        if (isDocument) timeCell = `Готово к ${fmtDateOnly(item.due_date)}`;
                                        let priceCell = item.estimated_price != null
                                            ? `${item.estimated_price} ₽` : '—';
                                        if (isCourt) {
                                            priceCell = item.final_price != null
                                                ? `Итого: ${item.final_price} ₽`
                                                : `Предварительно: от ${item.estimated_price} ₽`;
                                        }
                                        return (
                                            <tr key={item.id}>
                                                <td>{item.client_username}</td>
                                                <td>
                                                    {item.service_name}
                                                    {item.category_name && (
                                                        <div className="muted">
                                                            Категория: {item.category_name}
                                                        </div>
                                                    )}
                                                    {Array.isArray(item.documents) && item.documents.length > 0 && (
                                                        <div className="muted">
                                                            {item.documents.map((doc) => (
                                                                `${doc.name} (${doc.pages || 0} стр.)`
                                                            )).join(' · ')}
                                                        </div>
                                                    )}
                                                    {isCourt && (
                                                        <div className="muted">
                                                            От {item.estimated_price} ₽, итог — по факту
                                                        </div>
                                                    )}
                                                    {isCourt && item.case_number && (
                                                        <div className="muted">
                                                            Дело № {item.case_number}
                                                        </div>
                                                    )}
                                                </td>
                                                <td>{timeCell}</td>
                                                <td>
                                                    {priceCell}
                                                    {isCourt && item.worked_hours != null && (
                                                        <div className="muted">
                                                            Отработано: {item.worked_hours} ч
                                                        </div>
                                                    )}
                                                </td>
                                                <td>
                                                    <span className={`status-badge ${status.className}`}>
                                                        {status.text}
                                                    </span>
                                                </td>
                                                <td>
                                                    <div className="actions-row">
                                                        {item.status === 'pending' && approved && !isOverduePending && (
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
                                                        {isOverduePending && approved && (
                                                            <span className="muted">
                                                                Время консультации прошло — запись просрочена
                                                            </span>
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
                                                                            <option value="settled">Мировое соглашение</option>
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
                                                        {item.status === 'accepted' && approved && (
                                                            <>
                                                                <button className="btn btn-primary btn-sm"
                                                                    onClick={() => handleStartWork(item.id)}
                                                                    disabled={busyId === item.id}>
                                                                    Взять в работу
                                                                </button>
                                                                <button className="btn btn-ghost btn-sm"
                                                                    onClick={() => handleCancel(item.id, 'accepted')}
                                                                    disabled={busyId === item.id}>
                                                                    Отменить
                                                                </button>
                                                            </>
                                                        )}
                                                        {item.status === 'in_progress' && approved && (
                                                            <button className="btn btn-success btn-sm"
                                                                onClick={() => handleMarkReady(item.id)}
                                                                disabled={busyId === item.id}>
                                                                Документ готов
                                                            </button>
                                                        )}
                                                        {item.status === 'awaiting_court' && approved && (
                                                            <>
                                                                {courtTooEarly(item) ? (
                                                                    <span className="muted court-early-hint">
                                                                        {courtTooEarlyMessage(item)}
                                                                    </span>
                                                                ) : (
                                                                    <button className="btn btn-success btn-sm"
                                                                        onClick={() => handleCourtDone(item.id)}
                                                                        disabled={busyId === item.id}>
                                                                        Суд проведён
                                                                    </button>
                                                                )}
                                                                <button className="btn btn-ghost btn-sm"
                                                                    onClick={() => handleCancel(item.id, 'awaiting_court')}
                                                                    disabled={busyId === item.id}>
                                                                    Отменить
                                                                </button>
                                                            </>
                                                        )}
                                                        {item.status === 'court_done' && approved && (
                                                            courtTooEarly(item) ? (
                                                                <span className="muted court-early-hint">
                                                                    {courtTooEarlyMessage(item)}
                                                                </span>
                                                            ) : (
                                                                <div className="outcome-form">
                                                                    <input
                                                                        className="input input-compact"
                                                                        type="number"
                                                                        min="0.5"
                                                                        step="0.5"
                                                                        placeholder="Часов"
                                                                        value={hoursDrafts[item.id] ?? ''}
                                                                        onChange={(e) => setHoursDrafts((prev) => ({
                                                                            ...prev,
                                                                            [item.id]: e.target.value,
                                                                        }))}
                                                                    />
                                                                    <button className="btn btn-success btn-sm"
                                                                        onClick={() => handleSetHours(item.id)}
                                                                        disabled={busyId === item.id}>
                                                                        Рассчитать стоимость
                                                                    </button>
                                                                </div>
                                                            )
                                                        )}
                                                        {item.status === 'price_calculated' && (
                                                            <span className="muted">
                                                                Итого: {item.final_price} ₽ · ждём оплату клиента
                                                            </span>
                                                        )}
                                                        {item.status === 'ready' && (
                                                            <span className="muted">
                                                                Документ готов · ждём оплату клиента
                                                            </span>
                                                        )}
                                                        {item.status === 'paid' && (
                                                            <span className="muted">
                                                                Оплачено{item.final_price != null
                                                                    ? ` · ${item.final_price} ₽`
                                                                    : ''}
                                                            </span>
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
                                                        {!approved && ['pending', 'confirmed', 'accepted', 'in_progress', 'awaiting_court', 'court_done'].includes(item.status) && (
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
                    <h2 className="section-title">Зафиксировать прошедшее судебное дело</h2>
                    <p className="muted">
                        Если суд уже прошёл, зафиксируйте дело здесь: укажите клиента,
                        дату заседания, исход и приложите решение суда или иной судебный акт.
                        Исход попадёт в рейтинг и индекс компетентности только после проверки
                        администратором.
                    </p>
                    {!approved && (
                        <p className="alert alert-error">
                            Фиксация судебных дел станет доступна после одобрения диплома.
                        </p>
                    )}
                    <form className="form-grid" onSubmit={handleRecordCourtCase}>
                        <select
                            className="input"
                            value={courtForm.client}
                            disabled={!approved || recordingCase}
                            onChange={(e) => setCourtForm({ ...courtForm, client: e.target.value })}
                            required
                        >
                            <option value="">Клиент…</option>
                            {courtClients.map((client) => (
                                <option key={client.id} value={client.id}>
                                    {client.full_name || client.username}
                                    {client.full_name && client.full_name !== client.username
                                        ? ` (${client.username})`
                                        : ''}
                                </option>
                            ))}
                        </select>
                        <input
                            className="input"
                            type="date"
                            max={today}
                            value={courtForm.court_date}
                            disabled={!approved || recordingCase}
                            onChange={(e) => setCourtForm({ ...courtForm, court_date: e.target.value })}
                            required
                        />
                        <input
                            className="input"
                            type="text"
                            maxLength={100}
                            placeholder="Номер дела (необязательно)"
                            value={courtForm.case_number}
                            disabled={!approved || recordingCase}
                            onChange={(e) => setCourtForm({ ...courtForm, case_number: e.target.value })}
                        />
                        <select
                            className="input"
                            value={courtForm.outcome}
                            disabled={!approved || recordingCase}
                            onChange={(e) => setCourtForm({ ...courtForm, outcome: e.target.value })}
                            required
                        >
                            <option value="win">Выиграно</option>
                            <option value="loss">Проиграно</option>
                            <option value="settled">Мировое соглашение</option>
                        </select>
                        <input
                            className="input"
                            type="number"
                            min="0.5"
                            step="0.5"
                            placeholder="Отработано часов (необязательно)"
                            value={courtForm.worked_hours}
                            disabled={!approved || recordingCase}
                            onChange={(e) => setCourtForm({ ...courtForm, worked_hours: e.target.value })}
                        />
                        <div className="file-picker">
                            <label className="btn btn-ghost btn-sm file-picker-btn">
                                {courtForm.document ? 'Заменить файл' : 'Приложить решение суда'}
                                <input
                                    className="file-input-hidden"
                                    type="file"
                                    accept=".pdf,.jpg,.jpeg,.png,.doc,.docx"
                                    disabled={!approved || recordingCase}
                                    onChange={(e) => setCourtForm({
                                        ...courtForm,
                                        document: e.target.files?.[0] || null,
                                    })}
                                />
                            </label>
                            <span
                                className={`file-picker-name${courtForm.document ? ' has-file' : ''}`}
                                title={courtForm.document?.name || ''}
                            >
                                {courtForm.document ? courtForm.document.name : 'Файл не выбран'}
                            </span>
                        </div>
                        <button
                            type="submit"
                            className="btn btn-primary"
                            disabled={!approved || recordingCase}
                        >
                            {recordingCase ? 'Отправляем…' : 'Зафиксировать дело'}
                        </button>
                    </form>
                    {approved && courtClients.length === 0 && (
                        <p className="muted" style={{ marginTop: 10 }}>
                            Клиенты появятся в списке после первой записи или обращения через сервис.
                        </p>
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
                                        {(!slot.is_booked || slot.is_past) && approved && (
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
                    <p className="muted">
                        Слоты публикуете только вы — автоматической генерации расписания нет.
                        Слоты создаются только для услуги «Консультация»: представительство
                        в суде занимает день целиком, а составление документа не привязано ко времени.
                    </p>
                    {!approved && (
                        <p className="alert alert-error">
                            Создание слотов станет доступно после одобрения диплома администратором.
                        </p>
                    )}
                    <form className="form-grid" onSubmit={handleCreateSlot}>
                        <select className="input" value={form.service} disabled={!approved}
                            onChange={(e) => setForm({ ...form, service: e.target.value })} required>
                            <option value="">Услуга…</option>
                            {slotServices.map((service) => (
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
