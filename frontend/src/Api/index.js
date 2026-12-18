const API_URL = import.meta.env.VITE_API_URL || '/api';

const ACCESS_KEY = 'access_token';
const REFRESH_KEY = 'refresh_token';

export class ApiError extends Error {
    constructor(message, data = null, status = 0) {
        super(message);
        this.name = 'ApiError';
        this.data = data;
        this.status = status;
    }
}

const FIELD_LABELS = {
    start_time: 'Время начала',
    end_time: 'Время окончания',
    service: 'Услуга',
    slot: 'Слот',
    scheduled_date: 'Дата суда',
    court_date: 'Дата суда',
    case_number: 'Номер дела',
    outcome: 'Исход дела',
    outcome_document: 'Документ об исходе',
    client: 'Клиент',
    task_description: 'Описание задачи',
    worked_hours: 'Отработано часов',
    documents: 'Документы',
    final_price: 'Итоговая стоимость',
    comment: 'Комментарий',
    decision: 'Решение',
    detail: 'Ошибка',
};

const readError = (data) => {
    if (!data) return 'Произошла ошибка. Попробуйте ещё раз.';
    if (typeof data === 'string') return data;
    if (data.detail) return data.detail;
    if (Array.isArray(data)) return data.join(' ');
    if (typeof data === 'object') {
        const parts = Object.entries(data).map(([field, value]) => {
            const text = Array.isArray(value) ? value.join(', ') : String(value);
            return `${FIELD_LABELS[field] || field}: ${text}`;
        });
        return parts.join(' · ');
    }
    return 'Произошла ошибка. Попробуйте ещё раз.';
};

const authHeaders = () => {
    const token = localStorage.getItem(ACCESS_KEY);
    return token ? { Authorization: `Bearer ${token}` } : {};
};

const refreshAccessToken = async () => {
    const refresh = localStorage.getItem(REFRESH_KEY);
    if (!refresh) return false;
    const response = await fetch(`${API_URL}/auth/token/refresh/`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ refresh }),
    });
    if (!response.ok) return false;
    const data = await response.json();
    localStorage.setItem(ACCESS_KEY, data.access);
    return true;
};

const handleResponse = async (response) => {
    if (response.status === 204) return null;

    const text = await response.text();
    let data = null;
    if (text) {
        try { data = JSON.parse(text); } catch { data = text; }
    }

    if (!response.ok) {
        throw new ApiError(readError(data), data, response.status);
    }
    return data;
};

/**
 * Единая точка запросов к API.
 * При 401 один раз пробуем обновить access-токен и повторяем запрос.
 */
const request = async (path, { method = 'GET', body, auth = true, retry = true } = {}) => {
    const headers = {};
    const isFormData = typeof FormData !== 'undefined' && body instanceof FormData;
    if (!isFormData && body !== undefined) headers['Content-Type'] = 'application/json';
    if (auth) Object.assign(headers, authHeaders());

    const response = await fetch(`${API_URL}${path}`, {
        method,
        headers,
        body: body === undefined ? undefined : (isFormData ? body : JSON.stringify(body)),
    });

    if (response.status === 401 && auth && retry) {
        const refreshed = await refreshAccessToken();
        if (refreshed) {
            return request(path, { method, body, auth, retry: false });
        }
        localStorage.removeItem(ACCESS_KEY);
        localStorage.removeItem(REFRESH_KEY);
    }

    return handleResponse(response);
};

// DRF пагинирует списки: { count, next, previous, results }
const listed = (data) => (data && data.results !== undefined ? data.results : (data || []));

export const api = {
    // --- Авторизация ---
    signup: (data) => request('/auth/users/', { method: 'POST', body: data, auth: false }),

    login: (data) => request('/auth/token/', { method: 'POST', body: data, auth: false }),

    registerLawyer: (formData) =>
        request('/auth/register-lawyer/', { method: 'POST', body: formData, auth: false }),

    getProfile: () => request('/auth/me/'),

    updateProfile: (formData) =>
        request('/auth/me/', { method: 'PATCH', body: formData }),

    uploadDiploma: (file) => {
        const formData = new FormData();
        formData.append('diploma_file', file);
        return request('/auth/me/', { method: 'PATCH', body: formData });
    },

    // --- Справочники ---
    getCategories: () => request('/categories/', { auth: false }).then(listed),

    getServices: () => request('/services/', { auth: false }).then(listed),

    analyzeProblem: (text) =>
        request('/analyze/', { method: 'POST', body: { text }, auth: false }),

    scoreDocuments: (categoryId, documents, checklist = null) =>
        request('/analyze/documents/', {
            method: 'POST',
            body: { category: categoryId, documents, checklist },
            auth: false,
        }),

    // --- Каталог юристов ---
    getLawyersByCategory: (categoryId, { hasSlots = false } = {}) => {
        const params = new URLSearchParams();
        if (categoryId) params.set('category', categoryId);
        if (hasSlots) params.set('has_slots', '1');
        const query = params.toString();
        return request(`/lawyers/${query ? `?${query}` : ''}`, { auth: false }).then(listed);
    },

    getLawyer: (id) => request(`/lawyers/${id}/`, { auth: false }),

    // --- Слоты ---
    getSlots: (lawyerId, { serviceId, upcoming = true } = {}) => {
        const params = new URLSearchParams({ lawyer: lawyerId, is_booked: 'false' });
        if (serviceId) params.set('service', serviceId);
        if (upcoming) params.set('upcoming', 'true');
        return request(`/time-slots/?${params.toString()}`, { auth: false }).then(listed);
    },

    getMySlots: (lawyerId) =>
        request(`/time-slots/?lawyer=${lawyerId}`).then(listed),

    createSlot: (data) => request('/time-slots/', { method: 'POST', body: data }),

    deleteSlot: (id) => request(`/time-slots/${id}/`, { method: 'DELETE' }),

    validateDocuments: (formData) =>
        request('/appointments/validate-documents/', {
            method: 'POST',
            body: formData,
            auth: false,
        }),

    // --- Записи ---
    createAppointment: (data) =>
        request('/appointments/', { method: 'POST', body: data }),

    updateAppointmentDocuments: (id, formData) =>
        request(`/appointments/${id}/documents/`, {
            method: 'POST',
            body: formData,
        }),

    overrideAppointmentPrice: (id, payload) =>
        request(`/appointments/${id}/override-price/`, {
            method: 'POST',
            body: payload,
        }),

    getPendingReviews: () =>
        request('/appointments/pending-reviews/').then(listed),

    moderateReview: (appointmentId, decision) =>
        request(`/appointments/${appointmentId}/moderate-review/`, {
            method: 'POST',
            body: { decision },
        }),

    getMyAppointments: (status) =>
        request(`/appointments/${status ? `?status=${status}` : ''}`).then(listed),

    cancelAppointment: (id, reason = '') =>
        request(`/appointments/${id}/cancel/`, {
            method: 'POST',
            body: reason ? { reason } : {},
        }),

    confirmAppointment: (id) =>
        request(`/appointments/${id}/confirm/`, { method: 'POST' }),

    completeAppointment: (id, outcome = null, document = null) => {
        if (document) {
            const formData = new FormData();
            if (outcome) formData.append('outcome', outcome);
            formData.append('outcome_document', document);
            return request(`/appointments/${id}/complete/`, {
                method: 'POST',
                body: formData,
            });
        }
        return request(`/appointments/${id}/complete/`, {
            method: 'POST',
            body: outcome ? { outcome } : {},
        });
    },

    reviewAppointment: (id, payload) =>
        request(`/appointments/${id}/review/`, { method: 'POST', body: payload }),

    // --- Сценарии трёх типов услуг ---
    getCourtClients: () =>
        request('/appointments/court-clients/').then(listed),

    recordCourtCase: (formData) =>
        request('/appointments/record-court-case/', {
            method: 'POST',
            body: formData,
        }),

    courtDone: (id) =>
        request(`/appointments/${id}/court-done/`, { method: 'POST' }),

    setWorkedHours: (id, workedHours) =>
        request(`/appointments/${id}/set-hours/`, {
            method: 'POST',
            body: { worked_hours: workedHours },
        }),

    startWork: (id) =>
        request(`/appointments/${id}/start-work/`, { method: 'POST' }),

    markReady: (id) =>
        request(`/appointments/${id}/mark-ready/`, { method: 'POST' }),

    payAppointment: (id) =>
        request(`/appointments/${id}/pay/`, { method: 'POST' }),

    // --- Администрирование ---
    getPendingDiplomas: (status = 'pending') =>
        request(`/auth/users/pending-diplomas/?status=${status}`).then(listed),

    verifyLawyer: (id, status) =>
        request(`/auth/users/${id}/verify-diploma/`, {
            method: 'POST',
            body: { status },
        }),

    getOutcomeReview: (verification = 'pending') =>
        request(
            verification && verification !== 'all'
                ? `/appointments/outcome-review/?verification=${verification}`
                : '/appointments/outcome-review/',
        ).then(listed),

    verifyOutcome: (id, payload) =>
        request(`/appointments/${id}/verify-outcome/`, {
            method: 'POST',
            body: payload,
        }),

    getAdminStats: () => request('/admin/stats/'),
};

/**
 * У старых аккаунтов role мог остаться 'client' при is_lawyer=true.
 * Флаг is_lawyer считается главным, кроме администратора.
 */
export const normalizeRole = (role, isLawyer) => {
    if (role === 'admin') return 'admin';
    if (isLawyer) return 'lawyer';
    return role || 'client';
};

export const auth = {
    saveSession: (data) => {
        localStorage.setItem(ACCESS_KEY, data.access);
        if (data.refresh) localStorage.setItem(REFRESH_KEY, data.refresh);
        localStorage.setItem('role', normalizeRole(data.role, data.is_lawyer));
        if (data.username) localStorage.setItem('username', data.username);
        localStorage.setItem('is_lawyer', String(Boolean(data.is_lawyer)));
    },
    clearSession: () => {
        localStorage.removeItem(ACCESS_KEY);
        localStorage.removeItem(REFRESH_KEY);
        localStorage.removeItem('role');
        localStorage.removeItem('username');
        localStorage.removeItem('is_lawyer');
    },
    isAuthenticated: () => Boolean(localStorage.getItem(ACCESS_KEY)),
    role: () => normalizeRole(
        localStorage.getItem('role'),
        localStorage.getItem('is_lawyer') === 'true',
    ),
    username: () => localStorage.getItem('username') || '',
    homeForRole: (role = auth.role()) => {
        if (role === 'admin') return '/admin';
        if (role === 'lawyer') return '/lawyer-dashboard';
        return '/dashboard';
    },
};
