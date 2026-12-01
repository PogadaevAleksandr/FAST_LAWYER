import React, { useEffect, useRef, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { api, auth, normalizeRole } from '../Api';
import LawyerList from '../components/LawyerList';
import SlotCalendar from '../components/SlotCalendar';

function PersonIcon() {
    return (
        <svg width="44" height="44" viewBox="0 0 24 24" fill="none"
            stroke="var(--blue)" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
            <circle cx="12" cy="8" r="4" />
            <path d="M5 21c1.5-4 4-5.5 7-5.5S17.5 17 19 21" />
        </svg>
    );
}

const normalizeDocs = (docs) => (docs || []).map((doc) => (
    typeof doc === 'string'
        ? { name: doc, weight: 3, required: true }
        : {
            name: doc.name || doc.word || '',
            weight: doc.weight ?? 3,
            required: doc.required !== false,
        }
));

function BriefcaseIcon() {
    return (
        <svg width="44" height="44" viewBox="0 0 24 24" fill="none"
            stroke="var(--blue)" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
            <rect x="3" y="7" width="18" height="13" rx="2" />
            <path d="M9 7V5a2 2 0 0 1 2-2h2a2 2 0 0 1 2 2v2" />
            <path d="M3 13h18" />
        </svg>
    );
}

export default function Problems() {
    const navigate = useNavigate();
    const [searchParams] = useSearchParams();
    const deepLinkLawyerId = searchParams.get('lawyer');
    const [text, setText] = useState('');
    const [amount, setAmount] = useState('');
    const [needAmount, setNeedAmount] = useState(false);
    const [analysis, setAnalysis] = useState(null);
    const [categories, setCategories] = useState([]);
    const [lawyers, setLawyers] = useState([]);
    const [slots, setSlots] = useState([]);
    const [selLawyer, setSelLawyer] = useState(null);
    const [selSlot, setSelSlot] = useState(null);
    const [loading, setLoading] = useState(false);
    const [loadingLawyers, setLoadingLawyers] = useState(false);
    const [loadingSlots, setLoadingSlots] = useState(false);
    const [booking, setBooking] = useState(false);
    const [error, setError] = useState('');
    const [success, setSuccess] = useState('');
    const [authOpen, setAuthOpen] = useState(false);
    const [authForm, setAuthForm] = useState({ username: '', password: '' });
    const [authError, setAuthError] = useState('');
    const [authBusy, setAuthBusy] = useState(false);
    const [checkedDocs, setCheckedDocs] = useState({});
    const [docScore, setDocScore] = useState(null);
    const [docScoreBusy, setDocScoreBusy] = useState(false);
    const slotsRef = useRef(null);

    useEffect(() => {
        api.getCategories()
            .then((data) => setCategories(data))
            .catch(() => setCategories([]));
    }, []);

    useEffect(() => {
        const pendingProblem = localStorage.getItem('pending_problem');
        if (pendingProblem && auth.isAuthenticated() && auth.role() === 'client') {
            setText(pendingProblem);
        }
    }, []);

    // Переход из профиля юриста: /?lawyer=<id> сразу открывает его слоты,
    // чтобы кнопка «Записаться» не выбрасывала клиента на главную.
    useEffect(() => {
        if (!deepLinkLawyerId) return undefined;
        let cancelled = false;

        (async () => {
            try {
                const profile = await api.getLawyer(deepLinkLawyerId);
                if (cancelled) return;
                setSelLawyer({
                    ...profile,
                    username: profile.full_name || profile.username,
                });
                setSelSlot(null);
                setError('');
                setTimeout(
                    () => slotsRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }),
                    100,
                );
            } catch (err) {
                if (!cancelled) {
                    setError(err.message || 'Не удалось открыть профиль юриста для записи.');
                }
            }
        })();

        return () => { cancelled = true; };
    }, [deepLinkLawyerId]);

    useEffect(() => {
        if (!selLawyer) return;
        let cancelled = false;

        const load = async () => {
            setLoadingSlots(true);
            setError('');
            try {
                const data = await api.getSlots(selLawyer.id);
                if (!cancelled) setSlots(data);
            } catch (err) {
                if (!cancelled) setError(err.message || 'Не удалось получить свободное время.');
            } finally {
                if (!cancelled) setLoadingSlots(false);
            }
        };
        load();
        return () => { cancelled = true; };
    }, [selLawyer]);

    const resetForm = () => {
        setAnalysis(null);
        setLawyers([]);
        setSlots([]);
        setSelLawyer(null);
        setSelSlot(null);
        setNeedAmount(false);
        setError('');
        setSuccess('');
        setText('');
        setAmount('');
    };

    const fetchLawyers = async (categoryId) => {
        setLoadingLawyers(true);
        try {
            const data = await api.getLawyersByCategory(categoryId);
            setLawyers(data);
            if (data.length === 0) {
                setError('По этой категории пока нет проверенных специалистов.');
            }
        } catch (err) {
            setError(err.message || 'Не удалось найти специалистов.');
        } finally {
            setLoadingLawyers(false);
        }
    };

    const handleCategoryChange = (event) => {
        const categoryId = Number(event.target.value);
        const category = categories.find((item) => item.id === categoryId);
        if (!category) return;

        setAnalysis((prev) => ({
            ...(prev || {}),
            category: {
                id: category.id,
                name: category.name,
                required_docs: normalizeDocs(category.required_docs),
            },
            message: '',
        }));
        setCheckedDocs({});
        setDocScore(null);
        setSelLawyer(null);
        setSelSlot(null);
        setSlots([]);
        setError('');
        fetchLawyers(category.id);
    };

    const toggleDoc = (name) => setCheckedDocs((prev) => ({
        ...prev,
        [name]: !prev[name],
    }));

    const handleScoreDocs = async () => {
        const categoryId = analysis?.category?.id;
        if (!categoryId) return;
        const selected = normalizeDocs(analysis.category.required_docs)
            .filter((doc) => checkedDocs[doc.name])
            .map((doc) => doc.name);
        setDocScoreBusy(true);
        setError('');
        try {
            const result = await api.scoreDocuments(categoryId, selected);
            setDocScore(result);
        } catch (err) {
            setError(err.message || 'Не удалось оценить документы.');
        } finally {
            setDocScoreBusy(false);
        }
    };

    const runAnalyze = async (description) => {
        setLoading(true);
        setError('');
        setSuccess('');
        try {
            const data = await api.analyzeProblem(description);
            if (data.need_amount) {
                setNeedAmount(true);
                return;
            }
            setNeedAmount(false);
            setAnalysis({
                ...data,
                category: data.category
                    ? {
                        ...data.category,
                        required_docs: normalizeDocs(data.category.required_docs),
                    }
                    : data.category,
            });
            setCheckedDocs({});
            setDocScore(null);
            if (data?.category?.id) {
                await fetchLawyers(data.category.id);
            } else {
                setLawyers([]);
                setError(data.message || 'Не удалось определить категорию.');
            }
        } catch (err) {
            setError(err.message || 'Произошла ошибка при анализе проблемы.');
        } finally {
            setLoading(false);
        }
    };

    const handleScan = () => {
        if (!text.trim() || text.trim().length < 10) {
            setError('Опишите проблему хотя бы одним предложением.');
            return;
        }
        runAnalyze(text.trim());
    };

    const handleAmount = () => {
        if (!amount.trim() || Number(amount) <= 0) {
            setError('Укажите сумму в рублях');
            return;
        }
        runAnalyze(`${text}. Стоимость похищенного ${amount} рублей`);
    };

    const selectLawyer = (lawyer) => {
        setSelLawyer(lawyer);
        setSelSlot(null);
        setError('');
        setTimeout(() => slotsRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 100);
    };

    const finishBooking = async () => {
        await api.createAppointment({
            lawyer: selLawyer.id,
            service: selSlot.service,
            slot: selSlot.id,
        });
        ['pending_lawyer_id', 'pending_slot_id', 'pending_service_id', 'pending_problem']
            .forEach((key) => localStorage.removeItem(key));
        navigate('/dashboard', { state: { booked: true } });
    };

    const reloadSlots = async () => {
        if (!selLawyer) return;
        try { setSlots(await api.getSlots(selLawyer.id)); } catch { /* ignore */ }
    };

    const handleBook = async () => {
        if (!selLawyer || !selSlot) {
            setError('Выберите юриста и время.');
            return;
        }
        setError('');
        setSuccess('');

        if (!auth.isAuthenticated()) {
            // Сохраняем выбор — после входа запись создастся автоматически.
            localStorage.setItem('pending_lawyer_id', String(selLawyer.id));
            localStorage.setItem('pending_slot_id', String(selSlot.id));
            localStorage.setItem('pending_service_id', String(selSlot.service));
            localStorage.setItem('pending_problem', text);
            setAuthError('');
            setAuthOpen(true);
            return;
        }

        if (auth.role() !== 'client') {
            setError('Записываться на консультацию может только клиент.');
            return;
        }

        setBooking(true);
        try {
            await finishBooking();
        } catch (err) {
            setError(err.message || 'Не удалось создать запись.');
            await reloadSlots();
        } finally {
            setBooking(false);
        }
    };

    const handleAuthSubmit = async (e) => {
        e.preventDefault();
        setAuthError('');
        setAuthBusy(true);
        try {
            const data = await api.login(authForm);
            const role = normalizeRole(data.role, data.is_lawyer);
            if (role !== 'client') {
                setAuthError('Этот аккаунт не является клиентским. Войдите как клиент.');
                return;
            }
            auth.saveSession(data);
            setAuthOpen(false);
            setAuthForm({ username: '', password: '' });
            setBooking(true);
            try {
                await finishBooking();
            } catch (err) {
                setError(err.message || 'Не удалось создать запись.');
                await reloadSlots();
            } finally {
                setBooking(false);
            }
        } catch (err) {
            setAuthError(err.message || 'Неверный логин или пароль.');
        } finally {
            setAuthBusy(false);
        }
    };

    return (
        <div className="container">
            <section className="hero">
                <h1>Решим вашу юридическую задачу</h1>
                <p className="sub">
                    Опишите ситуацию обычными словами — мы определим категорию права
                    и покажем свободное время проверенных юристов
                </p>

                <textarea
                    value={text}
                    onChange={(e) => setText(e.target.value)}
                    placeholder="Например: муж подал на развод и хочет разделить квартиру…"
                    aria-label="Описание юридической проблемы"
                />

                {needAmount && !analysis && (
                    <div className="amount-box">
                        <p>
                            Уточните стоимость похищенного (в рублях) — от неё зависит,
                            будет ли это мелким хищением или уголовным делом.
                        </p>
                        <div className="amount-row">
                            <input
                                type="number"
                                min="0"
                                placeholder="Например, 1200"
                                value={amount}
                                onChange={(e) => setAmount(e.target.value)}
                            />
                            <button onClick={handleAmount} disabled={loading} className="btn btn-white">
                                {loading ? 'Анализ…' : 'Уточнить'}
                            </button>
                        </div>
                    </div>
                )}

                {error && <p className="hero-error">{error}</p>}
                {success && <p className="category-hint">{success}</p>}

                {!needAmount && (
                    <button className="btn btn-white" onClick={handleScan} disabled={loading}>
                        {loading ? 'Анализируем…' : 'Получить решение'}
                    </button>
                )}

                {analysis && (
                    <p className="category-hint" style={{ marginTop: 16 }}>
                        <button onClick={resetForm} className="link-button">
                            описать другую проблему
                        </button>
                    </p>
                )}
            </section>

            {analysis && (
                <section className="result">
                    <h2>Ваше решение: {analysis.category?.name}</h2>
                    <p className="success-rate">
                        Ориентировочная вероятность успеха: {analysis.success_rate}%
                    </p>

                    {categories.length > 0 && (
                        <div className="category-switch">
                            <label htmlFor="category-select">Категория права — можно изменить</label>
                            <select
                                id="category-select"
                                className="input"
                                value={analysis.category?.id || ''}
                                onChange={handleCategoryChange}
                            >
                                {!analysis.category?.id && <option value="">Выберите категорию</option>}
                                {categories.map((category) => (
                                    <option key={category.id} value={category.id}>
                                        {category.name}
                                    </option>
                                ))}
                            </select>
                        </div>
                    )}


                    {analysis.message && <p>{analysis.message}</p>}
                    {analysis.low_confidence && (
                        <p>
                            <span className="status-badge status-pending">
                                Категория определена приблизительно
                            </span>
                        </p>
                    )}
                    {analysis.matched_keywords?.length > 0 && (
                        <p className="muted">
                            Совпавшие слова: {analysis.matched_keywords.join(', ')}
                        </p>
                    )}

                    {analysis.category?.required_docs?.length > 0 && (
                        <>
                            <h3 style={{ marginTop: 24 }}>Какие документы подготовить</h3>
                            <p className="muted">
                                Отметьте документы, которые у вас уже есть, — платформа
                                оценит готовность с учётом важности каждого документа.
                            </p>
                            <ul className="doc-checklist">
                                {normalizeDocs(analysis.category.required_docs).map((doc) => (
                                    <li key={doc.name}>
                                        <label>
                                            <input
                                                type="checkbox"
                                                checked={Boolean(checkedDocs[doc.name])}
                                                onChange={() => toggleDoc(doc.name)}
                                            />
                                            <span>{doc.name}</span>
                                            <span className="doc-weight" title="Вес документа">
                                                {doc.weight}
                                            </span>
                                            {!doc.required && (
                                                <span className="muted">необязательный</span>
                                            )}
                                        </label>
                                    </li>
                                ))}
                            </ul>
                            <div className="actions-row" style={{ marginTop: 10 }}>
                                <button
                                    type="button"
                                    className="btn btn-primary btn-sm"
                                    onClick={handleScoreDocs}
                                    disabled={docScoreBusy}
                                >
                                    {docScoreBusy ? 'Считаем…' : 'Оценить готовность документов'}
                                </button>
                            </div>

                            {docScore && (
                                <div className="doc-score">
                                    <strong>Готовность: {docScore.score}%</strong>
                                    <span className="muted">
                                        {' '}· вес {docScore.matched_weight} из {docScore.total_weight}
                                    </span>
                                    {docScore.missing_required?.length > 0 && (
                                        <p className="alert alert-error">
                                            Не хватает обязательных документов:{' '}
                                            {docScore.missing_required.join(', ')}
                                        </p>
                                    )}
                                    {docScore.ready && (
                                        <p className="alert alert-success">
                                            Обязательные документы собраны — можно записываться к юристу.
                                        </p>
                                    )}
                                </div>
                            )}
                        </>
                    )}

                    <p className="result-note">
                        Это предварительная оценка. Точную позицию и стоимость подтвердит
                        юрист на консультации.
                    </p>
                </section>
            )}

            {analysis && (
                <section style={{ marginTop: 32 }}>
                    <h3 style={{ textAlign: 'center' }}>Доступные специалисты</h3>
                    {loadingLawyers ? (
                        <p style={{ textAlign: 'center' }}>Идёт поиск…</p>
                    ) : lawyers.length > 0 ? (
                        <LawyerList lawyers={lawyers} onSelect={selectLawyer} />
                    ) : (
                        <p style={{ textAlign: 'center', color: 'var(--muted)' }}>
                            Юристов по этой категории пока нет.
                        </p>
                    )}
                </section>
            )}

            {selLawyer && (
                <section style={{ marginTop: 32 }} ref={slotsRef}>
                    <h3 style={{ textAlign: 'center' }}>
                        Свободное время: {selLawyer.username}
                    </h3>
                    <p className="muted" style={{ textAlign: 'center', marginTop: -6 }}>
                        <Link to={`/lawyers/${selLawyer.id}`}>Вернуться в профиль юриста</Link>
                    </p>
                    {loadingSlots ? (
                        <p style={{ textAlign: 'center' }}>Загружаем слоты…</p>
                    ) : slots.length > 0 ? (
                        <SlotCalendar slots={slots} selectedId={selSlot?.id} onSelect={setSelSlot} />
                    ) : (
                        <p style={{ textAlign: 'center', color: 'var(--muted)' }}>
                            У юриста пока нет свободных слотов.{' '}
                            <Link to="/">Выбрать другого специалиста</Link>.
                        </p>
                    )}
                </section>
            )}

            {selSlot && (
                <section className="booking-summary">
                    <div>
                        <strong>{selSlot.service_name}</strong>
                        <div className="muted">
                            {new Date(selSlot.start_time).toLocaleString('ru-RU', {
                                day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit',
                            })}
                            {selSlot.price != null ? ` · ${selSlot.price} ₽` : ''}
                        </div>
                    </div>
                    <button className="btn btn-primary" onClick={handleBook} disabled={booking}>
                        {booking ? 'Создаём запись…' : 'Подтвердить запись'}
                    </button>
                </section>
            )}

            <section className="cards">
                <div className="card">
                    <PersonIcon />
                    <h2>Клиенту</h2>
                    <p>Опишите проблему бесплатно, получите разбор и запишитесь к юристу.</p>
                    <Link to="/register"><button className="btn btn-primary">Зарегистрироваться как клиент</button></Link>
                </div>
                <div className="card">
                    <BriefcaseIcon />
                    <h2>Юристу-партнёру</h2>
                    <p>Подключитесь к «Быстрому Юристу» и получайте новых клиентов.</p>
                    <Link to="/register-lawyer"><button className="btn btn-primary">Стать юристом-партнёром</button></Link>
                </div>
            </section>

            <section className="howto">
                <h2>Как это работает</h2>
                <div className="steps">
                    <div className="step">
                        <div className="step-num">1</div>
                        <h3>Опишите проблему</h3>
                        <p>Обычными словами, без юридических терминов</p>
                    </div>
                    <div className="step">
                        <div className="step-num">2</div>
                        <h3>Выберите юриста и время</h3>
                        <p>Только проверенные администратором специалисты</p>
                    </div>
                    <div className="step">
                        <div className="step-num">3</div>
                        <h3>Получите консультацию</h3>
                        <p>Юрист подтвердит запись и свяжется с вами</p>
                    </div>
                </div>
            </section>

            {authOpen && (
                <div className="modal-backdrop" role="dialog" aria-modal="true" aria-labelledby="auth-modal-title">
                    <div className="modal-card">
                        <button
                            type="button"
                            className="modal-close"
                            aria-label="Закрыть"
                            onClick={() => setAuthOpen(false)}
                        >
                            ×
                        </button>
                        <h2 id="auth-modal-title">Вход, чтобы записаться</h2>
                        <p className="modal-sub">
                            Ваш выбор сохранён. Войдите — и запись создастся автоматически.
                        </p>

                        <form onSubmit={handleAuthSubmit}>
                            <input
                                className="input"
                                type="text"
                                placeholder="Имя пользователя"
                                autoComplete="username"
                                value={authForm.username}
                                onChange={(e) => setAuthForm({ ...authForm, username: e.target.value })}
                                required
                            />
                            <input
                                className="input"
                                type="password"
                                placeholder="Пароль"
                                autoComplete="current-password"
                                value={authForm.password}
                                onChange={(e) => setAuthForm({ ...authForm, password: e.target.value })}
                                required
                            />
                            {authError && <p className="error">{authError}</p>}
                            <button type="submit" className="btn btn-primary" disabled={authBusy || booking}>
                                {authBusy || booking ? 'Записываем…' : 'Войти и записаться'}
                            </button>
                        </form>

                        <div className="modal-links">
                            <Link to="/register" onClick={() => setAuthOpen(false)}>
                                Нет аккаунта? Зарегистрироваться
                            </Link>
                            <Link to="/login" onClick={() => setAuthOpen(false)}>
                                Открыть страницу входа
                            </Link>
                        </div>
                    </div>
                </div>
            )}
        </div>
    );
}
