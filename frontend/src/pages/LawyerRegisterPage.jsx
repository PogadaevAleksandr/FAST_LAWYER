import React, { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../Api';

const MAX_FILE_SIZE = 5 * 1024 * 1024;

const formatFileSize = (bytes) => {
    if (!bytes) return '';
    if (bytes < 1024) return `${bytes} Б`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} КБ`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} МБ`;
};

export default function LawyerRegisterPage() {
    const [form, setForm] = useState({
        username: '',
        email: '',
        password: '',
        password2: '',
        category: '',
        extraCategories: [],
        bio: '',
        address: '',
    });
    const [categories, setCategories] = useState([]);
    const [diploma, setDiploma] = useState(null);
    const [error, setError] = useState('');
    const [loading, setLoading] = useState(false);
    const fileInputRef = useRef(null);
    const navigate = useNavigate();

    useEffect(() => {
        api.getCategories()
            .then((res) => setCategories(Array.isArray(res) ? res : []))
            .catch(() => setCategories([]));
    }, []);

    const handleFile = (e) => {
        const file = e.target.files[0];
        if (!file) return;
        if (file.size > MAX_FILE_SIZE) {
            setError('Файл больше 5 МБ — выберите другой.');
            e.target.value = '';
            return;
        }
        setDiploma(file);
        setError('');
    };

    const clearFile = () => {
        setDiploma(null);
        if (fileInputRef.current) fileInputRef.current.value = '';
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

        if (!form.username.trim()) {
            setError('Укажите имя пользователя');
            return;
        }
        if (!form.email.trim()) {
            setError('Укажите email');
            return;
        }
        if (form.password !== form.password2) {
            setError('Пароли не совпадают');
            return;
        }
        if (form.password.length < 6) {
            setError('Пароль должен быть не короче 6 символов');
            return;
        }
        if (!form.category) {
            setError('Выберите основную категорию специализации');
            return;
        }
        if (!diploma) {
            setError('Загрузите скан диплома — без него регистрация невозможна');
            return;
        }

        setLoading(true);
        try {
            const fd = new FormData();
            fd.append('username', form.username.trim());
            fd.append('email', form.email.trim());
            fd.append('password', form.password);
            fd.append('category', form.category);
            form.extraCategories
                .filter((value) => String(value) !== String(form.category))
                .forEach((value) => fd.append('categories', value));
            if (form.bio.trim()) fd.append('bio', form.bio.trim());
            if (form.address.trim()) fd.append('address', form.address.trim());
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
        <div className="auth-card auth-card-wide register-card">
            <header className="auth-head">
                <h2>Регистрация юриста</h2>
                <p className="auth-subtitle">
                    Присоединяйтесь к «Быстрому Юристу». После регистрации диплом
                    проверит администратор — до одобрения кабинет работает в режиме
                    просмотра.
                </p>
            </header>

            {error && <p className="alert alert-error">{error}</p>}

            <form className="auth-form" onSubmit={handleSubmit} noValidate>
                <section className="form-section">
                    <h3 className="form-section-title">Данные аккаунта</h3>

                    <div className="field-row">
                        <div className="field">
                            <label className="field-label" htmlFor="reg-username">
                                Имя пользователя
                            </label>
                            <input
                                id="reg-username"
                                className="input"
                                type="text"
                                autoComplete="username"
                                placeholder="ivan_petrov"
                                value={form.username}
                                onChange={(e) => setForm((prev) => ({ ...prev, username: e.target.value }))}
                            />
                        </div>
                        <div className="field">
                            <label className="field-label" htmlFor="reg-email">Email</label>
                            <input
                                id="reg-email"
                                className="input"
                                type="email"
                                autoComplete="email"
                                placeholder="you@example.ru"
                                value={form.email}
                                onChange={(e) => setForm((prev) => ({ ...prev, email: e.target.value }))}
                            />
                        </div>
                    </div>

                    <div className="field-row">
                        <div className="field">
                            <label className="field-label" htmlFor="reg-password">
                                Пароль
                            </label>
                            <input
                                id="reg-password"
                                className="input"
                                type="password"
                                autoComplete="new-password"
                                placeholder="Минимум 6 символов"
                                value={form.password}
                                onChange={(e) => setForm((prev) => ({ ...prev, password: e.target.value }))}
                            />
                        </div>
                        <div className="field">
                            <label className="field-label" htmlFor="reg-password2">
                                Повторите пароль
                            </label>
                            <input
                                id="reg-password2"
                                className="input"
                                type="password"
                                autoComplete="new-password"
                                placeholder="Ещё раз"
                                value={form.password2}
                                onChange={(e) => setForm((prev) => ({ ...prev, password2: e.target.value }))}
                            />
                        </div>
                    </div>
                </section>

                <section className="form-section">
                    <h3 className="form-section-title">Специализация</h3>

                    <div className="field">
                        <label className="field-label" htmlFor="reg-category">
                            Основная категория права
                        </label>
                        <select
                            id="reg-category"
                            className="input"
                            defaultValue={form.category}
                            onChange={(e) => handleCategoryChange(e.target.value)}
                        >
                            <option value="">Выберите категорию</option>
                            {categories.map((c) => (
                                <option key={c.id} value={c.id}>{c.name}</option>
                            ))}
                        </select>
                    </div>

                    <fieldset className="extra-categories">
                        <legend className="field-label">
                            Дополнительные категории
                            <span className="field-optional">необязательно</span>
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
                </section>

                <section className="form-section">
                    <h3 className="form-section-title">О себе</h3>
                    <div className="field">
                        <label className="field-label" htmlFor="reg-address">
                            Адрес приёма
                            <span className="field-optional">необязательно</span>
                        </label>
                        <input
                            id="reg-address"
                            className="input"
                            type="text"
                            maxLength={255}
                            placeholder="г. Киров, ул. Ленина, д. 102, оф. 305"
                            value={form.address}
                            onChange={(e) => setForm((prev) => ({ ...prev, address: e.target.value }))}
                        />
                        <span className="field-hint">
                            Клиенты увидят адрес в вашем публичном профиле
                        </span>
                    </div>
                    <div className="field" style={{ marginTop: 14 }}>
                        <label className="field-label" htmlFor="reg-bio">
                            Опыт и подход к работе
                            <span className="field-optional">необязательно</span>
                        </label>
                        <textarea
                            id="reg-bio"
                            className="input"
                            rows={2}
                            maxLength={1000}
                            placeholder="Расскажите клиентам о своём опыте и специализации"
                            value={form.bio}
                            onChange={(e) => setForm((prev) => ({ ...prev, bio: e.target.value }))}
                        />
                        <span className="field-hint">{form.bio.length} / 1000 символов</span>
                    </div>
                </section>

                <section className="form-section">
                    <h3 className="form-section-title">Документы</h3>
                    <div className={`file-drop${diploma ? ' has-file' : ''}`}>
                        <input
                            ref={fileInputRef}
                            id="reg-diploma"
                            className="file-input-hidden"
                            type="file"
                            accept=".pdf,.jpg,.jpeg,.png"
                            onChange={handleFile}
                        />
                        {diploma ? (
                            <>
                                <div className="file-drop-info">
                                    <strong>{diploma.name}</strong>
                                    <span className="muted">{formatFileSize(diploma.size)}</span>
                                </div>
                                <div className="actions-row">
                                    <button
                                        type="button"
                                        className="btn btn-ghost btn-sm"
                                        onClick={() => fileInputRef.current?.click()}
                                    >
                                        Заменить
                                    </button>
                                    <button
                                        type="button"
                                        className="btn btn-ghost btn-sm"
                                        onClick={clearFile}
                                    >
                                        Убрать
                                    </button>
                                </div>
                            </>
                        ) : (
                            <>
                                <div className="file-drop-info">
                                    <strong>Скан диплома</strong>
                                    <span className="muted">PDF, JPG или PNG · до 5 МБ</span>
                                </div>
                                <button
                                    type="button"
                                    className="btn btn-ghost btn-sm"
                                    onClick={() => fileInputRef.current?.click()}
                                >
                                    Выбрать файл
                                </button>
                            </>
                        )}
                    </div>
                    <p className="field-hint">
                        Диплом увидит только администратор при проверке.
                    </p>
                </section>

                <button type="submit" className="btn btn-primary auth-submit" disabled={loading}>
                    {loading ? 'Отправляем…' : 'Стать юристом-партнёром'}
                </button>
            </form>

            <p className="auth-links">
                Уже есть аккаунт? <Link to="/login">Войти</Link>
            </p>
        </div>
    );
}
