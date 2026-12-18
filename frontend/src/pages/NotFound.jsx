import React from 'react';
import { Link } from 'react-router-dom';

export default function NotFound() {
    return (
        <div style={{ minHeight: '100vh', display: 'flex', flexDirection: 'column', justifyContent: 'center', alignItems: 'center', background: '#f8fafc', fontFamily: 'sans-serif' }}>
            <h1 style={{ fontSize: '4rem', color: '#1e3a8a', margin: 0 }}>404</h1>
            <p style={{ fontSize: '1.2rem', color: '#6b7280', margin: '16px 0 32px' }}>Страница не найдена</p>
            <Link to="/" style={{ padding: '12px 24px', background: '#2563eb', color: 'white', borderRadius: '8px', textDecoration: 'none', fontWeight: 'bold' }}>
                Вернуться на главную
            </Link>
        </div>
    );
}