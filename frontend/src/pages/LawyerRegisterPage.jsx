import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../Api';

export default function LawyerRegisterPage() {
    const [form, setForm] = useState({
        username: '',
        email: '',
        password: '',
        password2: '',
        category: '',
        extraCategories: [],
        bio: '',
    });
    const [categories, setCategories] = useState([]);
    const [diploma, setDiploma] = useState(null);
    const [error, setError] = useState('');
    const [loading, setLoading] = useState(false);
    const navigate = useNavigate();

    useEffect(() => {
        api.getCategories()
            .then((res) => setCategories(Array.isArray(res) ? res : []))
            .catch(() => setCategories([]));
    }, []);

    const handleFile = (e) => {
        const file = e.target.files[0];
        if (!file) return;
        if (file.size > 5 * 1024 * 1024) {
            setError('Файл больше 5 МБ — выберите другой.');
            e.target.value = '';
            return;
        }
        setDiploma(file);
        setError('');
    };

    // Основную категорию храним в состоянии, но сам <select> оставляем
    // неконтролируемым: если перерисовывать открытый нативный список при
    // каждом изменении, браузер может «залипнуть» с раскрытым дропдауном.
    const handleCategoryChange = (value) => {
        setForm((prev) => ({
            ...prev,
            category: value,
            extraCategories: prev.extraCategories.filter(
                (item) => String(item) !== String(value),
            ),
        }));
    };

    const toggleExtraCategory = (value, checked) => {
        setForm((prev) => {
            const rest = prev.extraCategories.filter(
                (item) => String(item) !== String(value),
            );
            return {
                ...prev,
                extraCategories: checked ? [...rest, value] : rest,
            };
        });
    };

    const handleSubmit = async (e) => {
        e.preventDefault();
        setError('');

        if (form.password !== form.password2) {
            setError('Пароли не совпадают');
            return;
        }
        if (form.password.length < 6) {
            setError('Пароль должен быть не короче 6 символов');
            return;
        }
        if (!form.category) {
            setError('Выберите категорию специализации');
            return;
        }
        if (!diploma) {
            setError('Загрузите скан диплома — без него регистрация невозможна');
            return;
        }

        setLoading(true);
        try {
            const fd = new FormData();
            fd.append('username', form.username);
            fd.append('email', form.email);
            fd.append('password', form.password);
            fd.append('category', form.category);
            form.extraCategories
                .filter((value) => String(value) !== String(form.category))
                .forEach((value) => fd.append('categories', value));
            if (form.bio.trim()) fd.append('bio', form.bio.trim());
            fd.append('diploma_file', diploma);

            await api.registerLawyer(fd);
            navigate('/login', { state: { registered: true } });
        } catch (err) {
            setError(err.message || 'Ошибка регистрации');
        } finally {
            setLoading(false);
        }
    };

    return (
        <div className="auth-card auth-card-wide">
            <h2>Регистрация юриста</h2>
            <p className="auth-subtitle">
                Присоединяйтесь к «Быстрому Юристу». После регистрации диплом проверит
                администратор — до одобрения кабинет работает в режиме просмотра.
            </p>

            {error && <p className="alert alert-error">{error}</p>}

            <form onSubmit={handleSubmit}>
                <input className="input" type="text" placeholder="Имя пользователя"
                    value={form.username} onChange={(e) => setForm((prev) => ({ ...prev, username: e.target.value }))}
                    required />
                <input className="input" type="email" placeholder="Email"
                    value={form.email} onChange={(e) => setForm((prev) => ({ ...prev, email: e.target.value }))}
                    required />
                <input className="input" type="password" placeholder="Пароль (мин. 6 символов)"
                    value={form.password} onChange={(e) => setForm((prev) => ({ ...prev, password: e.target.value }))}
                    required minLength={6} />
                <input className="input" type="password" placeholder="Повторите пароль"
                    value={form.password2} onChange={(e) => setForm((prev) => ({ ...prev, password2: e.target.value }))}
                    required />

                <select className="input" defaultValue={form.category}
                    onChange={(e) => handleCategoryChange(e.target.value)} required>
                    <option value="">Основная категория права</option>
                    {categories.map((c) => (
                        <option key={c.id} value={c.id}>{c.name}</option>
                    ))}
                </select>

                <fieldset className="extra-categories">
                    <legend className="file-label">
                        Дополнительные категории (необязательно)
                    </legend>
                    {categories.length === 0 ? (
                        <p className="muted">Загружаем категории…</p>
                    ) : (
                        <div className="category-checks">
                            {categories.map((c) => {
                                const value = String(c.id);
                                const isPrimary = value === String(form.category);
                                return (
                                    <label
                                        key={c.id}
                                        className={`category-check${isPrimary ? ' is-disabled' : ''}`}
                                    >
                                        <input
                                            type="checkbox"
                                            value={value}
                                            checked={form.extraCategories
                                                .some((item) => String(item) === value)}
                                            disabled={isPrimary}
                                            onChange={(e) => toggleExtraCategory(value, e.target.checked)}
                                        />
                                        <span>{c.name}</span>
                                        {isPrimary && (
                                            <span className="muted">основная</span>
                                        )}
                                    </label>
                                );
                            })}
                        </div>
                    )}
                </fieldset>

                <textarea
                    className="input"
                    rows={3}
                    maxLength={1000}
                    placeholder="О себе (необязательно): опыт, подход к работе"
                    value={form.bio}
                    onChange={(e) => setForm((prev) => ({ ...prev, bio: e.target.value }))}
                />

                <label className="file-label">
                    Скан диплома (PDF, JPG или PNG, до 5 МБ):
                    <input type="file" accept=".pdf,.jpg,.jpeg,.png" onChange={handleFile} required />
                </label>
                {diploma && <p className="file-label">Выбран: {diploma.name}</p>}

                <button type="submit" className="btn btn-primary" disabled={loading}>
                    {loading ? 'Отправляем…' : 'Стать юристом-партнёром'}
                </button>
            </form>

            <p className="auth-links">
                Уже есть аккаунт? <Link to="/login">Войти</Link>
            </p>
        </div>
    );
}
