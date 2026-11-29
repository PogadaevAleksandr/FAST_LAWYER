import React from 'react';
import { Link } from 'react-router-dom';

const initials = (name) => (name || '?')
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0]?.toUpperCase())
    .join('');

export default function LawyerList({ lawyers, onSelect }) {
    if (!lawyers?.length) return <p>Юристов не найдено.</p>;

    const stars = (rating) => {
        if (rating === null || rating === undefined) return null;
        const full = Math.round(rating);
        return '★'.repeat(full) + '☆'.repeat(Math.max(0, 5 - full));
    };

    return (
        <div className="lawyers-grid">
            {lawyers.map((lawyer) => {
                const displayName = lawyer.full_name || lawyer.username;
                return (
                    <div key={lawyer.id} className="lawyer-item">
                        <div className="lawyer-main">
                            <div className="lawyer-head">
                                <div className="lawyer-avatar" aria-hidden="true">
                                    {lawyer.avatar
                                        ? <img src={lawyer.avatar} alt="" />
                                        : initials(displayName)}
                                </div>
                                <div className="lawyer-title">
                                    <strong>{displayName}</strong>
                                    {lawyer.is_verified !== false && (
                                        <span className="badge">✓ Проверен</span>
                                    )}
                                </div>
                            </div>

                            {(lawyer.categories?.length || lawyer.category?.name) && (
                                <p className="meta">
                                    {lawyer.categories?.length
                                        ? lawyer.categories.map((cat) => cat.name).join(' · ')
                                        : lawyer.category.name}
                                </p>
                            )}

                            <div className="lawyer-rating">
                                {lawyer.avg_rating ? (
                                    <span className="stars" title={`${lawyer.avg_rating} из 5`}>
                                        {stars(lawyer.avg_rating)}
                                    </span>
                                ) : (
                                    <span className="muted">Отзывов пока нет</span>
                                )}
                                <span className="muted">
                                    · дел: {lawyer.cases_count ?? 0}
                                    {lawyer.reviews_count ? ` · отзывов: ${lawyer.reviews_count}` : ''}
                                </span>
                            </div>

                            <div className="lawyer-score">
                                {lawyer.is_new ? (
                                    <span className="badge">Новый юрист</span>
                                ) : (
                                    <>Процент побед: <strong>{lawyer.win_rate ?? 0}%</strong>
                                        <span className="muted">
                                            {' '}({lawyer.wins_count ?? 0} из {lawyer.cases_count ?? 0})
                                        </span>
                                    </>
                                )}
                            </div>

                            {lawyer.services?.length > 0 && (
                                <ul className="lawyer-services">
                                    {lawyer.services.map((service) => (
                                        <li key={service.id}>
                                            <span>{service.name}</span>
                                            <strong>{service.price} ₽</strong>
                                        </li>
                                    ))}
                                </ul>
                            )}
                        </div>

                        <div className="lawyer-actions">
                            <Link to={`/lawyers/${lawyer.id}`} className="btn btn-ghost">
                                Профиль
                            </Link>
                            <button onClick={() => onSelect(lawyer)} className="btn btn-primary">
                                Выбрать
                            </button>
                        </div>
                    </div>
                );
            })}
        </div>
    );
}
