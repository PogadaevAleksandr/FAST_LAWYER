import React, { useEffect, useRef, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api, auth } from '../Api';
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
    const [text, setText] = useState('');
    const [amount, setAmount] = useState('');
    const [needAmount, setNeedAmount] = useState(false);
    const [analysis, setAnalysis] = useState(null);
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
    const slotsRef = useRef(null);

    useEffect(() => {
        const pendingProblem = localStorage.getItem('pending_problem');
        if (pendingProblem && auth.isAuthenticated() && auth.role() === 'client') {
            setText(pendingProblem);
        }
    }, []);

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
            setAnalysis(data);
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

    const handleBook = async () => {
        if (!selLawyer || !selSlot) {
            setError('Выберите юриста и время.');
            return;
        }
        setError('');
        setSuccess('');

        if (!auth.isAuthenticated()) {
            localStorage.setItem('pending_lawyer_id', String(selLawyer.id));
            localStorage.setItem('pending_slot_id', String(selSlot.id));
            localStorage.setItem('pending_service_id', String(selSlot.service));
            localStorage.setItem('pending_problem', text);
            navigate('/login');
            return;
        }

        if (auth.role() !== 'client') {
            setError('Записываться на консультацию может только клиент.');
            return;
        }

        setBooking(true);
        try {
            await api.createAppointment({
                lawyer: selLawyer.id,
                service: selSlot.service,
                slot: selSlot.id,
            });
            localStorage.removeItem('pending_problem');
            navigate('/dashboard', { state: { booked: true } });
        } catch (err) {
            setError(err.message || 'Не удалось создать запись.');
            // Слот мог занять кто-то другой — обновим список
            if (selLawyer) {
                try { setSlots(await api.getSlots(selLawyer.id)); } catch { /* ignore */ }
            }
        } finally {
            setBooking(false);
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

                    {analysis.message && <p>{analysis.message}</p>}

                    {analysis.category?.required_docs?.length > 0 && (
                        <>
                            <h3 style={{ marginTop: 24 }}>Какие документы подготовить</h3>
                            <ul>
                                {analysis.category.required_docs.map((doc, index) => (
                                    <li key={index}>{doc}</li>
                                ))}
                            </ul>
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
                    {loadingSlots ? (
                        <p style={{ textAlign: 'center' }}>Загружаем слоты…</p>
                    ) : slots.length > 0 ? (
                        <SlotCalendar slots={slots} selectedId={selSlot?.id} onSelect={setSelSlot} />
                    ) : (
                        <p style={{ textAlign: 'center', color: 'var(--muted)' }}>
                            У юриста пока нет свободных слотов. Попробуйте другого специалиста.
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
        </div>
    );
}
