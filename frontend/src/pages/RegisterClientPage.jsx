import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../Api';

export default function RegisterClientPage() {
    const [form, setForm] = useState({ username: '', email: '', password: '', password2: '' });
    const [error, setError] = useState('');
    const [loading, setLoading] = useState(false);
    const navigate = useNavigate();

    const handleSubmit = async (e) => {
        e.preventDefault();
        setError('');

        if (form.password !== form.password2) {
            setError('Пароли не совпадают.');
            return;
        }
        if (form.password.length < 6) {
            setError('Пароль должен быть не короче 6 символов.');
            return;
        }

        setLoading(true);
        try {
            await api.signup({
                username: form.username,
                email: form.email,
                password: form.password,
            });
            navigate('/login', { state: { registered: true } });
        } catch (err) {
            setError(err.message || 'Ошибка регистрации');
        } finally {
            setLoading(false);
        }
    };

    return (
        <div className="auth-card">
            <h2>Регистрация клиента</h2>
            <p className="auth-subtitle">
                Опишите проблему, получите разбор и запишитесь к проверенному юристу.
            </p>

            {error && <p className="alert alert-error">{error}</p>}

            <form onSubmit={handleSubmit}>
                <input className="input" type="text" placeholder="Имя пользователя"
                    autoComplete="username"
                    value={form.username}
                    onChange={(e) => setForm({ ...form, username: e.target.value })}
                    required />
                <input className="input" type="email" placeholder="Email"
                    autoComplete="email"
                    value={form.email}
                    onChange={(e) => setForm({ ...form, email: e.target.value })}
                    required />
                <input className="input" type="password" placeholder="Пароль (мин. 6 символов)"
                    autoComplete="new-password"
                    value={form.password}
                    onChange={(e) => setForm({ ...form, password: e.target.value })}
                    required minLength={6} />
                <input className="input" type="password" placeholder="Повторите пароль"
                    autoComplete="new-password"
                    value={form.password2}
                    onChange={(e) => setForm({ ...form, password2: e.target.value })}
                    required />
                <button type="submit" className="btn btn-primary" disabled={loading}>
                    {loading ? 'Создаём аккаунт…' : 'Зарегистрироваться'}
                </button>
            </form>

            <p className="auth-links">
                Уже есть аккаунт? <Link to="/login">Войти</Link>
            </p>
        </div>
    );
}
