const API_URL = 'http://localhost:8000/api';

// Получение заголовков для запроса
export const getAuthHeaders = () => {
    const token = localStorage.getItem('token');
    return {
        // Всегда отправляем тип контента
        'Content-Type': 'application/json',
        // Авторизация добавляется только если есть токен
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
    };
};

// Обработка ответа сервера
export const handleResponse = async (response) => {
    const data = await response.json();
    if (!response.ok) {
        const errorMessage =
            data.detail || data.error || 'Произошла ошибка при выполнении запроса.';
        throw new Error(errorMessage);
    }
    return data;
};

// Экспорт всего API через один фасад
export const api = {
    // Auth
    signup: (data) =>
        fetch(`${API_URL}/auth/users/`, {
            method: 'POST',
            headers: getAuthHeaders(),
            body: JSON.stringify(data),
        }).then(handleResponse),

    login: (data) =>
        fetch(`${API_URL}/auth/token/`, {
            method: 'POST',
            headers: getAuthHeaders(),
            body: JSON.stringify(data),
        }).then(handleResponse),

    refreshToken: (refresh) =>
        fetch(`${API_URL}/auth/token/refresh/`, {
            method: 'POST',
            headers: getAuthHeaders(),
            body: JSON.stringify({ refresh }),
        }).then(handleResponse),

    me: () =>
        fetch(`${API_URL}/auth/me/`, {
            headers: getAuthHeaders(),
        }).then(handleResponse),

    // Core / Analysis
    analyzeProblem: (text) =>
        fetch(`${API_URL}/analyze/`, { // Используй реальный эндпоинт анализа
            method: 'POST',
            headers: getAuthHeaders(),
            body: JSON.stringify({ text }),
        }).then(handleResponse),

    // FR-301: Поиск юристов
    getLawyersByCategory: (categoryId) =>
        fetch(
            `${API_URL}/users/?role=admin&is_lawyer=true&category=${categoryId}`,
            { headers: getAuthHeaders() }
        ).then((res) => res.json()), // Здесь нет обработки ошибок, т.к. это просто список

    // FR-402: Смарт‑фильтрация слотов
    getSlots: (lawyerId, serviceId) =>
        fetch(
            `${API_URL}/time-slots/?lawyer_id=${lawyerId}&service_id=${serviceId}&is_booked=false`,
            { headers: getAuthHeaders() }
        ).then((res) => res.json()),

    // Booking
    createAppointment: (data) =>
        fetch(`${API_URL}/appointments/`, {
            method: 'POST',
            headers: getAuthHeaders(),
            body: JSON.stringify(data),
        }).then(handleResponse),

    // FR-601: Просмотр своих дел
    getMyCases: (userRole, userId) => {
        let url;
        switch (userRole) {
            case 'client':
                url = `${API_URL}/appointments/?client=${userId}`;
                break;
            case 'admin':
                url = `${API_URL}/appointments/?lawyer=${userId}`;
                break;
            default:
                throw new Error('Invalid role for getMyCases');
        }
        return fetch(url, { headers: getAuthHeaders() }).then(handleResponse);
    },
};