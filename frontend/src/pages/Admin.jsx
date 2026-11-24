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

export default function Admin() {
    const [profile, setProfile] = useState(null);
    const [stats, setStats] = useState(null);
    const [lawyers, setLawyers] = useState([]);
    const [filter, setFilter] = useState('pending');
    const [error, setError] = useState('');
    const [notice, setNotice] = useState('');
    const [loading, setLoading] = useState(true);
    const [busyId, setBusyId] = useState(null);

    const load = useCallback(async (status = filter) => {
        const [pending, statsData] = await Promise.all([
            api.getPendingDiplomas(status),
            api.getAdminStats(),
        ]);
        setLawyers(pending);
        setStats(statsData);
    }, [filter]);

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
                        <p className="muted">Модерация дипломов и сводка по платформе</p>
                    </div>
                    <a className="btn btn-ghost" href="/admin/" target="_blank" rel="noreferrer">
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
            </div>
        </div>
    );
}
