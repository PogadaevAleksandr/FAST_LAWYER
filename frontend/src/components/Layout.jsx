import { Link, NavLink, Outlet, useNavigate } from 'react-router-dom';
import { auth } from '../Api';
import '../styles.css';

function ScalesIcon() {
    return (
        <svg width="30" height="30" viewBox="0 0 24 24" fill="none"
            stroke="#1565c0" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
            <path d="M12 3v18" />
            <path d="M5 21h14" />
            <path d="M12 6L6 8l-3 6h6l3-6" />
            <path d="M12 6l6 2 3 6h-6l-3-6" />
        </svg>
    );
}

const ROLE_LABELS = {
    client: 'Клиент',
    lawyer: 'Юрист',
    admin: 'Администратор',
};

export default function Layout() {
    const navigate = useNavigate();
    const token = auth.isAuthenticated();
    const role = auth.role();
    const username = auth.username();
    const cabinet = auth.homeForRole(role);

    const handleLogout = () => {
        auth.clearSession();
        navigate('/');
    };

    return (
        <>
            <header className="header">
                <Link to="/" className="logo">
                    <ScalesIcon /> Быстрый Юрист
                </Link>

                <nav className="nav">
                    <NavLink to="/" end>Главная</NavLink>
                    {token && role === 'client' && <NavLink to="/dashboard">Мои заявки</NavLink>}
                    {token && role === 'lawyer' && <NavLink to="/lawyer-dashboard">Кабинет юриста</NavLink>}
                    {token && role === 'admin' && <NavLink to="/admin">Админ-панель</NavLink>}
                    {!token && <NavLink to="/register">Регистрация</NavLink>}
                </nav>

                {token ? (
                    <div className="nav-user">
                        <span className="role-badge">{ROLE_LABELS[role] || role}</span>
                        <span className="nav-username" title={username}>{username}</span>
                        <Link to={cabinet} className="btn btn-blue">Кабинет</Link>
                        <button className="btn btn-ghost" onClick={handleLogout}>Выйти</button>
                    </div>
                ) : (
                    <Link to="/login">
                        <button className="btn btn-blue">Войти в кабинет</button>
                    </Link>
                )}
            </header>

            <main className="content">
                <Outlet />
            </main>

            <footer className="footer">
                <div className="container">
                    <div className="footer-grid">
                        <div>
                            <h4>Быстрый Юрист</h4>
                            <div className="brand-sub">Юридическая помощь онлайн</div>
                        </div>
                        <div>
                            <div>+7 (000) 000-00-00</div>
                            <div>info@bystry-yurist.ru</div>
                        </div>
                        <div>
                            <h4>Клиентам</h4>
                            <Link to="/register">Зарегистрироваться</Link>
                            <Link to="/login">Войти в кабинет</Link>
                        </div>
                        <div>
                            <h4>Юристам</h4>
                            <Link to="/register-lawyer">Стать партнёром</Link>
                        </div>
                    </div>
                    <div className="copyright">© 2026 Быстрый Юрист. Все права защищены.</div>
                </div>
            </footer>
        </>
    );
}
