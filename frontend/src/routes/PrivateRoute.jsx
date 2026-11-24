import { Navigate, useLocation } from 'react-router-dom';

/**
 * Защищённый маршрут с проверкой роли.
 * roles — массив допустимых ролей: ['client'], ['lawyer'], ['admin'].
 */
export default function PrivateRoute({ children, roles }) {
    const location = useLocation();
    const token = localStorage.getItem('access_token');
    const role = localStorage.getItem('role') || 'client';

    if (!token) {
        return <Navigate to="/login" replace state={{ from: location.pathname }} />;
    }

    if (roles && !roles.includes(role)) {
        const fallback = role === 'admin'
            ? '/admin'
            : role === 'lawyer'
                ? '/lawyer-dashboard'
                : '/dashboard';
        return <Navigate to={fallback} replace />;
    }

    return children;
}
