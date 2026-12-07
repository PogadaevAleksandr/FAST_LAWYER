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

const STAGES = [
    { key: 'pre_trial', label: 'Досудебный этап' },
    { key: 'trial', label: 'Судебный этап' },
    { key: 'post_trial', label: 'После суда' },
];

const stageRank = (stage) => {
    const index = STAGES.findIndex((item) => item.key === stage);
    return index === -1 ? 0 : index;
};

const normalizeDocs = (docs) => (docs || []).map((doc) => {
    if (typeof doc === 'string') {
        return {
            name: doc,
            weight: 3,
            required: true,
            status: 'required',
            stage: 'pre_trial',
            is_common: false,
            hint: '',
        };
    }
    const status = ['required', 'optional', 'not_required'].includes(doc.status)
        ? doc.status
        : (doc.required === false ? 'optional' : 'required');
    return {
        name: doc.name || doc.word || '',
        weight: doc.weight ?? 3,
        required: status === 'required',
        status,
        stage: doc.stage || 'pre_trial',
        is_common: Boolean(doc.is_common),
        hint: doc.hint || '',
    };
});

// Показываем документы текущего и всех пройденных этапов: на суде нужны
// и досудебные документы. Документы со статусом not_required не нужны.
const docsForStage = (docs, stage) => normalizeDocs(docs).filter(
    (doc) => doc.status !== 'not_required'
        && stageRank(doc.stage) <= stageRank(stage),
);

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
    const [alternatives, setAlternatives] = useState([]);
    const [loadingAlternatives, setLoadingAlternatives] = useState(false);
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
    const [stage, setStage] = useState('pre_trial');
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
        if (!selLawyer) return undefined;
        let cancelled = false;

        const load = async () => {
            setLoadingSlots(true);
            setError('');
            setAlternatives([]);
            try {
                const data = await api.getSlots(selLawyer.id);
                if (cancelled) return;
                setSlots(data);

                // Свободного времени нет — сразу подбираем других юристов
                // той же категории, чтобы клиенту не пришлось заново
                // описывать проблему и возвращаться к поиску.
                if (data.length === 0) {
                    const categoryId = selLawyer.category?.id
                        || selLawyer.categories?.[0]?.id
                        || analysis?.category?.id;
                    if (categoryId) {
                        setLoadingAlternatives(true);
                        try {
                            const sameCategory = await api.getLawyersByCategory(
                                categoryId,
                                { hasSlots: true },
                            );
                            if (!cancelled) {
                                setAlternatives(
                                    sameCategory.filter((item) => item.id !== selLawyer.id),
                                );
                            }
                        } catch {
                            if (!cancelled) setAlternatives([]);
                        } finally {
                            if (!cancelled) setLoadingAlternatives(false);
                        }
                    }
                }
            } catch (err) {
                if (!cancelled) setError(err.message || 'Не удалось получить свободное время.');
            } finally {
                if (!cancelled) setLoadingSlots(false);
            }
        };
        load();
        return () => { cancelled = true; };
    }, [selLawyer, analysis?.category?.id]);

    const resetForm = () => {
        setAnalysis(null);
        setLawyers([]);
        setSlots([]);
        setAlternatives([]);
        setSelLawyer(null);
        setSelSlot(null);
        setNeedAmount(false);
        setError('');
        setSuccess('');
        setText('');
        setAmount('');
        setStage('pre_trial');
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
            // При ручной смене категории процент успеха тоже меняем,
            // иначе остаётся значение от предыдущей категории.
            success_rate: Math.floor((Number(category.base_success_rate) || 0) * 100),
            // Старый тип проблемы и документы к нему больше не относятся
            // к выбранной категории — сбрасываем.
            problem_type: null,
            documents: null,
            message: '',
        }));
        setCheckedDocs({});
        setDocScore(null);
        setStage('pre_trial');
        setSelLawyer(null);
        setSelSlot(null);
        setSlots([]);
        setAlternatives([]);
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
        // Оцениваем только документы текущего этапа: судебные документы
        // не должны портить готовность на досудебном этапе.
        const docs = docsForStage(analysisDocs, stage);
        const selected = docs
            .filter((doc) => checkedDocs[doc.name])
            .map((doc) => doc.name);
        setDocScoreBusy(true);
        setError('');
        try {
            const result = await api.scoreDocuments(categoryId, selected, docs);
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
            setStage('pre_trial');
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

    const problemType = analysis?.problem_type;
    const documentGroups = analysis?.documents;
    const analysisDocs = analysis
        ? (documentGroups
            ? [...(documentGroups.base || []), ...(documentGroups.specific || [])]
            : analysis.category?.required_docs || [])
        : [];
    const requiredDocs = analysis ? normalizeDocs(analysis.category?.required_docs) : [];
    const visibleDocs = docsForStage(analysisDocs, stage);
    const baseDocs = docsForStage(documentGroups?.base, stage);
    const specificDocs = docsForStage(documentGroups?.specific, stage);
    const requiredDocsCount = visibleDocs.filter((doc) => doc.required).length;
    const successRate = Math.max(
        0,
        Math.min(100, Math.round(Number(analysis?.success_rate) || 0)),
    );

    const renderDocList = (docs) => {
        const items = Array.isArray(docs) ? docs : [];
        if (items.length === 0) {
            return <p className="muted">Документы не требуются.</p>;
        }
        return (
            <ul className="doc-checklist">
                {items.map((doc) => (
                    <li
                        key={doc.name}
                        className={checkedDocs[doc.name] ? 'is-checked' : ''}
                    >
                        <label>
                            <input
                                type="checkbox"
                                className="doc-check-input"
                                checked={Boolean(checkedDocs[doc.name])}
                                onChange={() => toggleDoc(doc.name)}
                            />
                            <span className="doc-check" aria-hidden="true">
                                <svg width="14" height="14"
                                    viewBox="0 0 24 24" fill="none"
                                    stroke="currentColor" strokeWidth="3"
                                    strokeLinecap="round" strokeLinejoin="round">
                                    <path d="M20 6L9 17l-5-5" />
                                </svg>
                            </span>
                            <span className="doc-name">
                                {doc.name}
                                {doc.hint && (
                                    <span className="doc-hint">{doc.hint}</span>
                                )}
                            </span>
                            <span
                                className={`doc-tag ${
                                    doc.status === 'not_required'
                                        ? 'is-not-required'
                                        : doc.required
                                            ? 'is-required'
                                            : 'is-optional'
                                }`}
                            >
                                {doc.status === 'not_required'
                                    ? 'не требуется'
                                    : doc.required
                                        ? 'обязательный'
                                        : 'по желанию'}
                            </span>
                            <span
                                className="doc-weight"
                                title={`Важность ${doc.weight} из 10`}
                            >
                                вес {doc.weight}
                            </span>
                        </label>
                    </li>
                ))}
            </ul>
        );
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
                <section className="result" aria-labelledby="result-title">
                    <div className="result-top">
                        <div className="result-top-main">
                            <span className="result-icon" aria-hidden="true">
                                <svg width="26" height="26" viewBox="0 0 24 24" fill="none"
                                    stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"
                                    strokeLinejoin="round">
                                    <path d="M12 3l7 4v5c0 4.5-3 7.5-7 9-4-1.5-7-4.5-7-9V7l7-4z" />
                                    <path d="M9 12l2 2 4-4" />
                                </svg>
                            </span>
                            <div>
                                <span className="result-kicker">Ваше решение</span>
                                <h2 id="result-title">
                                    {analysis.category?.name || 'Категория не определена'}
                                </h2>
                                <p className="result-subtitle">
                                    Мы подобрали подходящую область права и подготовили
                                    список документов.
                                </p>
                            </div>
                        </div>
                        <div
                            className="success-gauge"
                            style={{ '--success': `${successRate}%` }}
                            role="img"
                            aria-label={`Ориентировочная вероятность успеха: ${successRate} процентов`}
                        >
                            <div className="success-gauge-inner">
                                <strong>{successRate}%</strong>
                                <span>шанс успеха</span>
                            </div>
                        </div>
                    </div>

                    <div className="result-body">
                        <div className="result-tags">
                            {analysis.category?.id ? (
                                analysis.low_confidence ? (
                                    <span className="status-badge status-pending">
                                        Категория определена приблизительно
                                    </span>
                                ) : (
                                    <span className="status-badge status-confirmed">
                                        Категория определена
                                    </span>
                                )
                            ) : (
                                <span className="status-badge status-cancelled">
                                    Категория не определена
                                </span>
                            )}
                        </div>

                        {analysis.matched_keywords?.length > 0 && (
                            <div className="result-keywords">
                                <span className="result-keywords-label">Совпавшие слова:</span>
                                {analysis.matched_keywords.slice(0, 6).map((word) => (
                                    <span key={word} className="keyword-chip">{word}</span>
                                ))}
                                {analysis.matched_keywords.length > 6 && (
                                    <span className="keyword-chip">
                                        +{analysis.matched_keywords.length - 6}
                                    </span>
                                )}
                            </div>
                        )}

                        {analysis.message && (
                            <p className="result-message">{analysis.message}</p>
                        )}

                        {categories.length > 0 && (
                            <div className="category-switch">
                                <label htmlFor="category-select">
                                    Категория права <span>можно изменить</span>
                                </label>
                                <div className="select-wrap">
                                    <select
                                        id="category-select"
                                        className="input"
                                        value={analysis.category?.id || ''}
                                        onChange={handleCategoryChange}
                                    >
                                        {!analysis.category?.id && (
                                            <option value="">Выберите категорию</option>
                                        )}
                                        {categories.map((category) => (
                                            <option key={category.id} value={category.id}>
                                                {category.name}
                                            </option>
                                        ))}
                                    </select>
                                    <svg className="select-chevron" width="18" height="18"
                                        viewBox="0 0 24 24" fill="none" stroke="currentColor"
                                        strokeWidth="2" strokeLinecap="round"
                                        strokeLinejoin="round" aria-hidden="true">
                                        <path d="M6 9l6 6 6-6" />
                                    </svg>
                                </div>
                                <span className="field-hint">
                                    Если категория определена неточно, выберите другую —
                                    список специалистов обновится.
                                </span>
                            </div>
                        )}

                        {requiredDocs.length > 0 && (
                            <div className="docs-panel">
                                <div className="docs-head">
                                    <div>
                                        <h3>Какие документы подготовить</h3>
                                        {problemType ? (
                                            <p className="problem-type">
                                                Тип проблемы:{' '}
                                                <strong>{problemType.title}</strong>
                                            </p>
                                        ) : (
                                            documentGroups?.note && (
                                                <p className="alert alert-info">
                                                    {documentGroups.note}
                                                </p>
                                            )
                                        )}
                                        <p className="muted">
                                            Отметьте документы, которые у вас уже есть, —
                                            платформа оценит готовность с учётом важности
                                            каждого документа.
                                        </p>
                                        {analysis.category_note && (
                                            <p className="alert alert-info">
                                                {analysis.category_note}
                                            </p>
                                        )}
                                    </div>
                                    <span className="docs-count">
                                        {requiredDocsCount} обяз. из {visibleDocs.length}
                                    </span>
                                </div>

                                <div className="stage-switch">
                                    <span className="stage-switch-label">Этап дела:</span>
                                    <div className="stage-options" role="group" aria-label="Этап дела">
                                        {STAGES.map((item) => (
                                            <button
                                                key={item.key}
                                                type="button"
                                                className={`stage-option${
                                                    stage === item.key ? ' is-active' : ''
                                                }`}
                                                aria-pressed={stage === item.key}
                                                onClick={() => {
                                                    setStage(item.key);
                                                    setDocScore(null);
                                                }}
                                            >
                                                {item.label}
                                            </button>
                                        ))}
                                    </div>
                                    <p className="field-hint">
                                        Показаны документы текущего и пройденных этапов.
                                    </p>
                                </div>

                                {documentGroups ? (
                                    <>
                                        {baseDocs.length > 0 && (
                                            <div className="doc-group">
                                                <h4>Базовый пакет документов</h4>
                                                {renderDocList(baseDocs)}
                                            </div>
                                        )}
                                        <div className="doc-group">
                                            <h4>
                                                {problemType
                                                    ? `Документы по проблеме: ${problemType.title}`
                                                    : 'Документы по категории'}
                                            </h4>
                                            {renderDocList(specificDocs)}
                                        </div>
                                    </>
                                ) : (
                                    renderDocList(visibleDocs)
                                )}

                                <button
                                    type="button"
                                    className="btn btn-primary docs-score-btn"
                                    onClick={handleScoreDocs}
                                    disabled={docScoreBusy}
                                >
                                    <svg width="18" height="18" viewBox="0 0 24 24"
                                        fill="none" stroke="currentColor" strokeWidth="2"
                                        strokeLinecap="round" strokeLinejoin="round"
                                        aria-hidden="true">
                                        <path d="M9 11l3 3L22 4" />
                                        <path d="M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11" />
                                    </svg>
                                    {docScoreBusy ? 'Считаем…' : 'Оценить готовность документов'}
                                </button>

                                {docScore && (
                                    <div className="doc-score">
                                        <div className="doc-score-head">
                                            <strong>Готовность документов</strong>
                                            <span className="doc-score-value">
                                                {docScore.score}%
                                            </span>
                                        </div>
                                        <div
                                            className={`doc-progress ${
                                                docScore.score >= 80
                                                    ? 'is-high'
                                                    : docScore.score >= 50
                                                        ? 'is-mid'
                                                        : 'is-low'
                                            }`}
                                        >
                                            <span
                                                style={{
                                                    width: `${Math.max(
                                                        0,
                                                        Math.min(100, docScore.score),
                                                    )}%`,
                                                }}
                                            />
                                        </div>
                                        <p className="doc-score-meta">
                                            Учтён вес {docScore.matched_weight} из{' '}
                                            {docScore.total_weight}
                                        </p>
                                        {docScore.missing_required?.length > 0 && (
                                            <p className="alert alert-error">
                                                Не хватает обязательных документов:{' '}
                                                {docScore.missing_required.join(', ')}
                                            </p>
                                        )}
                                        {docScore.ready && (
                                            <p className="alert alert-success">
                                                Обязательные документы собраны — можно
                                                записываться к юристу.
                                            </p>
                                        )}
                                    </div>
                                )}
                            </div>
                        )}

                        <p className="result-note">
                            <svg width="16" height="16" viewBox="0 0 24 24" fill="none"
                                stroke="currentColor" strokeWidth="2" strokeLinecap="round"
                                strokeLinejoin="round" aria-hidden="true">
                                <circle cx="12" cy="12" r="10" />
                                <path d="M12 16v-4M12 8h.01" />
                            </svg>
                            <span>
                                Это предварительная оценка. Точную позицию и стоимость
                                подтвердит юрист на консультации.
                            </span>
                        </p>
                    </div>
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
                    <p className="slots-back">
                        <Link to={`/lawyers/${selLawyer.id}`} className="back-link">
                            <span aria-hidden="true">←</span> Вернуться в профиль юриста
                        </Link>
                    </p>
                    {loadingSlots ? (
                        <p style={{ textAlign: 'center' }}>Загружаем слоты…</p>
                    ) : slots.length > 0 ? (
                        <SlotCalendar slots={slots} selectedId={selSlot?.id} onSelect={setSelSlot} />
                    ) : (
                        <div className="empty-state slot-fallback">
                            <p>
                                <strong>
                                    У юриста {selLawyer.username} пока нет свободных слотов.
                                </strong>
                            </p>
                            <p className="muted">
                                Описывать проблему заново не нужно — вот другие проверенные
                                специалисты
                                {analysis?.category?.name
                                    ? ` категории «${analysis.category.name}»`
                                    : selLawyer.category?.name
                                        ? ` категории «${selLawyer.category.name}»`
                                        : ''}.
                            </p>

                            {loadingAlternatives ? (
                                <p className="muted">Ищем свободных юристов…</p>
                            ) : alternatives.length > 0 ? (
                                <LawyerList lawyers={alternatives} onSelect={selectLawyer} />
                            ) : (
                                <p className="muted">
                                    Других свободных специалистов этой категории сейчас нет.{' '}
                                    {analysis ? (
                                        <button
                                            type="button"
                                            className="btn btn-ghost"
                                            onClick={() => setSelLawyer(null)}
                                        >
                                            Вернуться к списку
                                        </button>
                                    ) : (
                                        <Link to="/" className="btn btn-ghost">
                                            Начать подбор
                                        </Link>
                                    )}
                                </p>
                            )}
                        </div>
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
