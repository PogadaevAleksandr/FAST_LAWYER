import React, { useState } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { api, auth, normalizeRole } from '../Api';

export default function LoginPage() {
    const navigate = useNavigate();
    const location = useLocation();
    const [form, setForm] = useState({ username: '', password: '' });
    const [error, setError] = useState('');
    const [loading, setLoading] = useState(false);

    const registered = location.state?.registered;

    const handleSubmit = async (e) => {
        e.preventDefault();
        setError('');
        setLoading(true);

        try {
            const data = await api.login(form);
            auth.saveSession(data);

            const role = normalizeRole(data.role, data.is_lawyer);

            // Если гость выбрал слот до входа, кабинет клиента завершит запись
            if (role === 'client' && localStorage.getItem('pending_slot_id')) {
                navigate('/dashboard');
                return;
            }
            if (role !== 'client') {
                ['pending_lawyer_id', 'pending_slot_id', 'pending_service_id', 'pending_problem']
                    .forEach((key) => localStorage.removeItem(key));
            }

            const from = location.state?.from;
            if (from && role === 'client' && from !== '/login') {
                navigate(from);
                return;
            }
            navigate(auth.homeForRole(role));
        } catch (err) {
            setError(err.message || 'Неверный логин или пароль');
        } finally {
            setLoading(false);
        }
    };

    return (
        <div className="auth-card">
            <h1>Вход</h1>

            {registered && (
                <p className="alert alert-success">
                    Аккаунт создан. Войдите, чтобы продолжить.
                </p>
            )}

            <form onSubmit={handleSubmit}>
                <input
                    className="input"
                    type="text"
                    placeholder="Имя пользователя"
                    autoComplete="username"
                    value={form.username}
                    onChange={(e) => setForm({ ...form, username: e.target.value })}
                    required
                />
                <input
                    className="input"
                    type="password"
                    placeholder="Пароль"
                    autoComplete="current-password"
                    value={form.password}
                    onChange={(e) => setForm({ ...form, password: e.target.value })}
                    required
                />

                {error && <p className="error">{error}</p>}

                <button type="submit" className="btn btn-primary" disabled={loading}>
                    {loading ? 'Входим…' : 'Войти'}
                </button>
            </form>

            <p className="auth-links">
                Нет аккаунта? <Link to="/register">Зарегистрироваться</Link>
            </p>
            <p className="auth-links">
                Вы юрист? <Link to="/register-lawyer">Стать партнёром</Link>
            </p>
        </div>
    );
}
