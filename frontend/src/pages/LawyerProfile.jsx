import React, { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { api } from '../Api';

const stars = (rating) => {
    const full = Math.round(rating);
    return '★'.repeat(full) + '☆'.repeat(Math.max(0, 5 - full));
};

const fmtDate = (iso) => (iso ? new Date(iso).toLocaleDateString('ru-RU', {
    day: 'numeric', month: 'long', year: 'numeric',
}) : '—');

export default function LawyerProfile() {
    const { id } = useParams();
    const [lawyer, setLawyer] = useState(null);
    const [error, setError] = useState('');
    const [loading, setLoading] = useState(true);

    useEffect(() => {
        let cancelled = false;
        (async () => {
            try {
                const data = await api.getLawyer(id);
                if (!cancelled) setLawyer(data);
            } catch (err) {
                if (!cancelled) setError(err.message || 'Не удалось загрузить профиль юриста.');
            } finally {
                if (!cancelled) setLoading(false);
            }
        })();
        return () => { cancelled = true; };
    }, [id]);

    if (loading) {
        return <div className="page-shell"><div className="container"><p>Загружаем профиль…</p></div></div>;
    }

    if (error || !lawyer) {
        return (
            <div className="page-shell">
                <div className="container">
                    <p className="alert alert-error">{error || 'Юрист не найден.'}</p>
                    <Link to="/" className="btn btn-primary">На главную</Link>
                </div>
            </div>
        );
    }

    const displayName = lawyer.full_name || lawyer.username;

    return (
        <div className="page-shell">
            <div className="container">
                <p style={{ marginBottom: 12 }}>
                    <Link to="/" className="back-link">← Назад к поиску юриста</Link>
                </p>

                <section className="panel profile-card">
                    <div className="profile-head">
                        <div className="lawyer-avatar lawyer-avatar-lg" aria-hidden="true">
                            {lawyer.avatar
                                ? <img src={lawyer.avatar} alt="" />
                                : displayName.trim().charAt(0).toUpperCase()}
                        </div>
                        <div>
                            <h1>{displayName}</h1>
                            <p className="muted">
                                {lawyer.categories?.length
                                    ? lawyer.categories.map((cat) => cat.name).join(' · ')
                                    : 'Юрист платформы'}
                            </p>
                            {lawyer.address && (
                                <p className="profile-address">
                                    <svg width="16" height="16" viewBox="0 0 24 24" fill="none"
                                        stroke="currentColor" strokeWidth="1.9"
                                        strokeLinecap="round" strokeLinejoin="round"
                                        aria-hidden="true">
                                        <path d="M12 21s7-5.6 7-11a7 7 0 1 0-14 0c0 5.4 7 11 7 11z" />
                                        <circle cx="12" cy="10" r="2.5" />
                                    </svg>
                                    <span>{lawyer.address}</span>
                                </p>
                            )}
                            {lawyer.is_verified !== false && (
                                <span className="badge">✓ Диплом проверен</span>
                            )}
                        </div>
                    </div>

                    {lawyer.bio && <p className="profile-bio">{lawyer.bio}</p>}
                </section>

                <div className="stat-grid">
                    <div className="stat-card">
                        <span className="stat-value">{lawyer.cases_count ?? 0}</span>
                        <span className="stat-label">Дел с исходом</span>
                    </div>
                    <div className="stat-card">
                        <span className="stat-value">
                            {lawyer.is_new ? '—' : `${lawyer.win_rate ?? 0}%`}
                        </span>
                        <span className="stat-label">
                            {lawyer.is_new ? 'Новый юрист' : 'Процент побед'}
                        </span>
                    </div>
                    <div className="stat-card">
                        <span className="stat-value">
                            {lawyer.avg_rating != null ? lawyer.avg_rating : '—'}
                        </span>
                        <span className="stat-label">
                            Средняя оценка{lawyer.reviews_count ? ` (${lawyer.reviews_count})` : ''}
                        </span>
                    </div>
                    <div className="stat-card">
                        <span className="stat-value">
                            {lawyer.competence_percent ?? 50}%
                        </span>
                        <span className="stat-label">
                            Индекс компетентности
                            {' '}(на основе {lawyer.competence_total_cases ?? 0} подтверждённых дел)
                        </span>
                    </div>
                </div>

                {lawyer.services?.length > 0 && (
                    <section className="panel">
                        <h2 className="section-title">Услуги и стоимость</h2>
                        <ul className="lawyer-services">
                            {lawyer.services.map((service) => (
                                <li key={service.id}>
                                    <span>{service.name} · {service.duration_minutes} мин</span>
                                    {(service.service_type || 'consultation') === 'consultation' && (
                                        <strong>{service.price} ₽</strong>
                                    )}
                                </li>
                            ))}
                        </ul>
                    </section>
                )}

                <section className="panel">
                    <h2 className="section-title">Отзывы клиентов</h2>
                    {lawyer.reviews?.length ? (
                        <div className="review-list">
                            {lawyer.reviews.map((review) => (
                                <div key={review.id} className="review-item">
                                    <div>
                                        <span className="stars">{stars(review.rating)}</span>
                                        <strong className="muted"> {review.client_username}</strong>
                                        <span className="muted"> · {fmtDate(review.created_at)}</span>
                                    </div>
                                    <p>{review.comment || 'Без комментария'}</p>
                                </div>
                            ))}
                        </div>
                    ) : (
                        <div className="empty-state">
                            <p>Отзывов пока нет — станьте первым клиентом этого юриста.</p>
                            <Link to={`/?lawyer=${lawyer.id}`} className="btn btn-primary">
                                Записаться на консультацию
                            </Link>
                        </div>
                    )}
                </section>

                <p style={{ marginTop: 20 }}>
                    <Link to={`/?lawyer=${lawyer.id}`} className="btn btn-primary">
                        Записаться на консультацию
                    </Link>
                </p>
            </div>
        </div>
    );
}
