import React from 'react';

export default function LawyerList({ lawyers, onSelect }) {
    if (!lawyers?.length) return <p>Юристов не найдено.</p>;

    const stars = (rating) => {
        if (rating === null || rating === undefined) return null;
        const full = Math.round(rating);
        return '★'.repeat(full) + '☆'.repeat(Math.max(0, 5 - full));
    };

    return (
        <div className="lawyers-grid">
            {lawyers.map((lawyer) => (
                <div key={lawyer.id} className="lawyer-item">
                    <div>
                        <div className="lawyer-head">
                            <strong>{lawyer.full_name || lawyer.username}</strong>
                            {lawyer.is_verified !== false && (
                                <span className="badge">✓ Проверен</span>
                            )}
                        </div>

                        {lawyer.category?.name && (
                            <p className="meta">{lawyer.category.name}</p>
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
                                <>Индекс успеха: <strong>
                                    {Math.round((lawyer.success_score ?? 0.5) * 100)}%
                                </strong></>
                            )}
                        </div>
                    </div>

                    <button onClick={() => onSelect(lawyer)} className="btn btn-primary">
                        Выбрать
                    </button>
                </div>
            ))}
        </div>
    );
}
