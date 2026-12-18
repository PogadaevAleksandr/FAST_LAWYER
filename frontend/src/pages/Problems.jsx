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

// Показываем все документы проблемы, кроме тех, что по закону не нужны.
const docsForStage = (docs) => normalizeDocs(docs).filter(
    (doc) => doc.status !== 'not_required',
);

const DOCUMENT_TERM = 'от 1 до 7 рабочих дней (зависит от полноты документов и сложности дела)';

const PAGES_PER_HOUR = 5;
const MAX_DOC_SIZE = 20 * 1024 * 1024;
const MAX_DOC_PAGES = 50;
const ALLOWED_DOC_EXT = ['pdf', 'jpg', 'jpeg'];

// Понятные названия документов в чек-листе.
export const friendlyDocName = (name) => {
    const raw = String(name || '').trim();
    const lower = raw.toLowerCase();
    if (lower === 'инн' || lower === 'свидетельство инн') return 'Копия свидетельства ИНН';
    if (lower === 'паспорт') return 'Копия паспорта';
    if (lower === 'снилс') return 'Копия СНИЛС';
    if (lower === 'трудовая книжка') return 'Копия трудовой книжки';
    if (lower === 'свидетельство о браке') return 'Копия свидетельства о браке';
    if (lower === 'свидетельство о рождении') return 'Копия свидетельства о рождении';
    return raw;
};

const docExtension = (fileName) => {
    const parts = String(fileName || '').toLowerCase().split('.');
    return parts.length > 1 ? parts[parts.length - 1] : '';
};

const validateDocFile = (name, file) => {
    const errors = [];
    if (!file) return errors;
    const label = friendlyDocName(name);
    const ext = docExtension(file.name);
    if (!ALLOWED_DOC_EXT.includes(ext)) {
        errors.push(`«${label}»: недопустимый формат. Разрешены только PDF и JPG.`);
    }
    if (file.size > MAX_DOC_SIZE) {
        errors.push(`«${label}»: файл больше 20 МБ.`);
    }
    return errors;
};

const fmtDateOnly = (value) => {
    if (!value) return '—';
    const date = typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value)
        ? new Date(`${value}T00:00:00`)
        : new Date(value);
    if (Number.isNaN(date.getTime())) return value;
    return date.toLocaleDateString('ru-RU', {
        day: 'numeric', month: 'long', year: 'numeric',
    });
};

const fmtNum = (value) => {
    const number = Number(value);
    if (Number.isNaN(number)) return value;
    return Number.isInteger(number) ? String(number) : String(number).replace('.', ',');
};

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
    const [services, setServices] = useState([]);
    const [slots, setSlots] = useState([]);
    const [alternatives, setAlternatives] = useState([]);
    const [loadingAlternatives, setLoadingAlternatives] = useState(false);
    const [selLawyer, setSelLawyer] = useState(null);
    const [selService, setSelService] = useState(null);
    const [selSlot, setSelSlot] = useState(null);
    const [courtDate, setCourtDate] = useState('');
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
    const [docEntries, setDocEntries] = useState({});
    const [docErrors, setDocErrors] = useState([]);
    const slotsRef = useRef(null);

    // Онлайн-запись доступна только на консультацию. Представительство в суде
    // и составление документа остаются в карточке юриста как доп. услуги.
    const bookableServices = services.filter(
        (service) => (service.service_type || 'consultation') === 'consultation',
    );

    useEffect(() => {
        api.getCategories()
            .then((data) => setCategories(data))
            .catch(() => setCategories([]));
        api.getServices()
            .then((data) => setServices(data))
            .catch(() => setServices([]));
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
                setSelService(null);
                setSelSlot(null);
                setCourtDate('');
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

    // После выбора юриста сразу предлагаем услугу; онлайн-запись — только консультация.
    useEffect(() => {
        if (!selLawyer || selService || bookableServices.length === 0) return;
        const preferred = bookableServices.find(
            (item) => item.service_type === 'consultation',
        ) || bookableServices[0];
        setSelService(preferred || null);
    }, [selLawyer, selService, services]);

    useEffect(() => {
        if (!selLawyer) return undefined;
        if (!selService || selService.service_type !== 'consultation') {
            setSlots([]);
            setAlternatives([]);
            setLoadingSlots(false);
            return undefined;
        }
        let cancelled = false;

        const load = async () => {
            setLoadingSlots(true);
            setError('');
            setAlternatives([]);
            try {
                const data = await api.getSlots(selLawyer.id, { serviceId: selService.id });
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
    }, [selLawyer, selService, analysis?.category?.id]);

    const resetForm = () => {
        setAnalysis(null);
        setLawyers([]);
        setSlots([]);
        setAlternatives([]);
        setSelLawyer(null);
        setSelService(null);
        setSelSlot(null);
        setCourtDate('');
        setNeedAmount(false);
        setDocEntries({});
        setDocErrors([]);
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

    const applyCategory = (categoryId) => {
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
            manual_selection_required: false,
        }));
        setCheckedDocs({});
        setDocScore(null);
        setSelLawyer(null);
        setSelService(null);
        setSelSlot(null);
        setCourtDate('');
        setSlots([]);
        setAlternatives([]);
        setDocEntries({});
        setDocErrors([]);
        setError('');
        fetchLawyers(category.id);
    };

    const handleCategoryChange = (event) => {
        applyCategory(Number(event.target.value));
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
        const docs = docsForStage(analysisDocs);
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
            const manual = Boolean(data.manual_selection_required);
            setAnalysis({
                ...data,
                // При уверенности ниже 60% категория выбирается только вручную.
                category: data.category && !manual
                    ? {
                        ...data.category,
                        required_docs: normalizeDocs(data.category.required_docs),
                    }
                    : (manual ? null : data.category),
            });
            setCheckedDocs({});
            setDocScore(null);
            setDocEntries({});
            setDocErrors([]);
            if (data?.category?.id && !manual) {
                await fetchLawyers(data.category.id);
            } else {
                setLawyers([]);
                if (manual) {
                    setError('Уверенность в категории ниже 60% — выберите категорию права вручную.');
                } else {
                    setError(data.message || 'Не удалось определить категорию.');
                }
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
        setSelService(null);
        setSelSlot(null);
        setCourtDate('');
        setDocEntries({});
        setDocErrors([]);
        setError('');
        setTimeout(() => slotsRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 100);
    };

    const selectService = (service) => {
        setSelService(service);
        setSelSlot(null);
        setCourtDate('');
        setDocEntries({});
        setDocErrors([]);
        setError('');
        setSuccess('');
    };

    const documentChecklist = (() => {
        if (selService?.service_type !== 'document') return [];
        const serviceCategory = categories.find((c) => c.id === selService.category);
        const raw = serviceCategory?.required_docs
            || (analysis?.category?.id === selService.category
                ? analysis.category.required_docs
                : null)
            || analysis?.category?.required_docs
            || [];
        return normalizeDocs(raw).filter(
            (doc) => doc.status !== 'not_required' && doc.required,
        );
    })();

    const updateDocEntry = (name, patch) => {
        setDocEntries((prev) => ({
            ...prev,
            [name]: { ...(prev[name] || { pages: '', file: null }), ...patch },
        }));
    };

    const validateDocumentEntries = () => {
        const errors = [];
        documentChecklist.forEach((doc) => {
            const entry = docEntries[doc.name] || {};
            const label = friendlyDocName(doc.name);
            const pages = Number(entry.pages);
            if (!entry.file) {
                errors.push(`«${label}»: загрузите файл (PDF или JPG).`);
            }
            if (!Number.isFinite(pages) || pages < 1) {
                errors.push(`«${label}»: укажите количество страниц.`);
            } else if (pages > MAX_DOC_PAGES) {
                errors.push(`«${label}»: не более ${MAX_DOC_PAGES} страниц.`);
            }
            errors.push(...validateDocFile(doc.name, entry.file));
        });
        return errors;
    };

    const documentPreview = (() => {
        if (!selService || selService.service_type !== 'document') return null;
        const totalPages = documentChecklist.reduce(
            (sum, doc) => sum + Math.max(0, Number(docEntries[doc.name]?.pages) || 0),
            0,
        );
        const base = Number(selService.base_price ?? selService.price ?? 0);
        const rate = Number(selService.hourly_rate ?? 0);
        const minHours = Number(selService.min_hours ?? 0);
        const calcHours = totalPages / PAGES_PER_HOUR;
        const finalHours = Math.max(calcHours, minHours);
        const price = rate > 0 ? Math.max(base, finalHours * rate) : base;
        return { totalPages, price, calcHours, finalHours, base };
    })();

    const bookingPayload = () => {
        if (!selLawyer || !selService) return null;
        if (selService.service_type === 'court') {
            return {
                lawyer: selLawyer.id,
                service: selService.id,
                scheduled_date: courtDate,
            };
        }
        if (selService.service_type === 'document') {
            return {
                lawyer: selLawyer.id,
                service: selService.id,
                documents: documentChecklist.map((doc) => ({
                    name: doc.name,
                    pages: Math.max(0, Number(docEntries[doc.name]?.pages) || 0),
                })),
            };
        }
        return {
            lawyer: selLawyer.id,
            service: selSlot?.service || selService.id,
            slot: selSlot?.id,
        };
    };

    const finishBooking = async () => {
        if (selService?.service_type === 'document') {
            const payload = bookingPayload();
            const formData = new FormData();
            formData.append('lawyer', String(payload.lawyer));
            formData.append('service', String(payload.service));
            formData.append('documents', JSON.stringify(payload.documents));
            documentChecklist.forEach((doc) => {
                const file = docEntries[doc.name]?.file;
                if (file) formData.append('files', file, file.name);
            });
            await api.createAppointment(formData);
        } else {
            const payload = bookingPayload();
            await api.createAppointment(payload);
        }
        [
            'pending_booking', 'pending_lawyer_id', 'pending_slot_id',
            'pending_service_id', 'pending_problem',
        ].forEach((key) => localStorage.removeItem(key));
        navigate('/dashboard', { state: { booked: true } });
    };

    const reloadSlots = async () => {
        if (!selLawyer || selService?.service_type !== 'consultation') return;
        try {
            setSlots(await api.getSlots(selLawyer.id, { serviceId: selService.id }));
        } catch { /* ignore */ }
    };

    const validateBooking = () => {
        if (!selLawyer || !selService) {
            return 'Выберите юриста и услугу.';
        }
        if (selService.service_type === 'consultation' && !selSlot) {
            return 'Выберите свободное время консультации.';
        }
        if (selService.service_type === 'court' && !courtDate) {
            return 'Выберите дату судебного заседания.';
        }
        if (selService.service_type === 'document') {
            const errors = validateDocumentEntries();
            setDocErrors(errors);
            if (errors.length > 0) {
                return 'Исправьте ошибки в документах перед отправкой.';
            }
        }
        return '';
    };

    const handleBook = async () => {
        const validationError = validateBooking();
        if (validationError) {
            setError(validationError);
            return;
        }
        setError('');
        setSuccess('');

        if (!auth.isAuthenticated()) {
            // Сохраняем выбор — после входа запись создастся автоматически.
            const payload = bookingPayload();
            localStorage.setItem('pending_booking', JSON.stringify(payload));
            localStorage.setItem('pending_problem', text);
            localStorage.setItem('pending_lawyer_id', String(selLawyer.id));
            localStorage.setItem('pending_service_id', String(selService.id));
            if (selSlot) localStorage.setItem('pending_slot_id', String(selSlot.id));
            setAuthError('');
            setAuthOpen(true);
            return;
        }

        if (auth.role() !== 'client') {
            setError('Записываться к юристу может только клиент.');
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
    const visibleDocs = docsForStage(analysisDocs);
    const baseDocs = docsForStage(documentGroups?.base);
    const specificDocs = docsForStage(documentGroups?.specific);
    const requiredDocsCount = visibleDocs.filter((doc) => doc.required).length;
    const hasCategory = Boolean(analysis?.category?.id);
    const successRate = Math.max(
        0,
        Math.min(100, Math.round(Number(analysis?.success_rate) || 0)),
    );
    const now = new Date();
    const todayIso = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}-${String(now.getDate()).padStart(2, '0')}`;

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
                                {friendlyDocName(doc.name)}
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
                <section
                    className={`result${hasCategory ? '' : ' is-undetermined'}`}
                    aria-labelledby="result-title"
                >
                    <div className="result-top">
                        <div className="result-top-main">
                            <span className="result-icon" aria-hidden="true">
                                {hasCategory ? (
                                    <svg width="26" height="26" viewBox="0 0 24 24" fill="none"
                                        stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"
                                        strokeLinejoin="round">
                                        <path d="M12 3l7 4v5c0 4.5-3 7.5-7 9-4-1.5-7-4.5-7-9V7l7-4z" />
                                        <path d="M9 12l2 2 4-4" />
                                    </svg>
                                ) : (
                                    <svg width="26" height="26" viewBox="0 0 24 24" fill="none"
                                        stroke="currentColor" strokeWidth="1.8" strokeLinecap="round"
                                        strokeLinejoin="round">
                                        <circle cx="12" cy="12" r="9" />
                                        <path d="M9.5 9.5a2.5 2.5 0 1 1 4.1 1.9c-.9.7-1.6 1.2-1.6 2.1" />
                                        <path d="M12 17h.01" />
                                    </svg>
                                )}
                            </span>
                            <div>
                                <span className="result-kicker">Ваше решение</span>
                                <h2 id="result-title">
                                    {hasCategory
                                        ? analysis.category.name
                                        : 'Категория не определена'}
                                </h2>
                                <p className="result-subtitle">
                                    {hasCategory
                                        ? 'Мы определили область права и подготовили список документов.'
                                        : 'Опишите ситуацию чуть подробнее или выберите категорию права вручную — мы сразу подберём подходящих юристов.'}
                                </p>
                            </div>
                        </div>
                        {hasCategory && (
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
                        )}
                    </div>

                    <div className="result-body">
                        <div className="result-tags">
                            {hasCategory ? (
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

                        {analysis.top_categories?.length > 0 && (
                            <div className="result-keywords">
                                <span className="result-keywords-label">Топ-3 категории:</span>
                                {analysis.top_categories.map((item) => (
                                    <button
                                        type="button"
                                        key={item.id}
                                        className="keyword-chip"
                                        onClick={() => applyCategory(item.id)}
                                        title="Выбрать эту категорию"
                                    >
                                        {item.name} — {item.probability}%
                                    </button>
                                ))}
                            </div>
                        )}

                        {analysis.manual_selection_required && (
                            <p className="alert alert-error">
                                Максимальная вероятность ниже 60% — выберите категорию
                                права вручную из списка ниже.
                            </p>
                        )}

                        {analysis.message && (
                            <p className="result-message">{analysis.message}</p>
                        )}

                        {categories.length > 0 && (
                            <div className={`category-switch${hasCategory ? '' : ' is-emphasis'}`}>
                                <label htmlFor="category-select">
                                    Категория права{' '}
                                    <span>
                                        {hasCategory
                                            ? 'можно изменить'
                                            : 'выберите подходящую'}
                                    </span>
                                </label>
                                <div className="select-wrap">
                                    <select
                                        id="category-select"
                                        className="input"
                                        value={analysis.category?.id || ''}
                                        onChange={handleCategoryChange}
                                    >
                                        {!hasCategory && (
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
                                    {hasCategory
                                        ? 'Если категория определена неточно, выберите другую — список специалистов обновится.'
                                        : 'Без категории мы не сможем подобрать специалистов. Выберите область права — список юристов появится сразу.'}
                                </span>
                            </div>
                        )}

                        {requiredDocs.length > 0 && (
                            <div className="docs-panel">
                                <div className="docs-head">
                                    <div className="docs-head-main">
                                        <span className="docs-head-icon" aria-hidden="true">
                                            <svg width="22" height="22" viewBox="0 0 24 24"
                                                fill="none" stroke="currentColor" strokeWidth="1.8"
                                                strokeLinecap="round" strokeLinejoin="round">
                                                <path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z" />
                                                <path d="M14 3v5h5" />
                                                <path d="M9 13h6M9 17h4" />
                                            </svg>
                                        </span>
                                        <div>
                                            <h3>Какие документы подготовить</h3>
                                            {problemType ? (
                                                <>
                                                    <p className="problem-type">
                                                        Тип проблемы:{' '}
                                                        <strong>{problemType.title}</strong>
                                                    </p>
                                                    {problemType.hint && (
                                                        <p className="alert alert-info">
                                                            {problemType.hint}
                                                        </p>
                                                    )}
                                                </>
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
                                    </div>
                                    <span className="docs-count">
                                        {requiredDocsCount} обяз. из {visibleDocs.length}
                                    </span>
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
                                {hasCategory
                                    ? 'Это предварительная оценка. Точную позицию и стоимость подтвердит юрист на консультации.'
                                    : 'Это предварительный разбор. Выберите категорию права или уточните описание — юрист подтвердит позицию на консультации.'}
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
                        Запись к юристу: {selLawyer.username}
                    </h3>

                    {bookableServices.length === 0 && (
                        <p className="alert alert-info">
                            Онлайн-запись сейчас недоступна: нет активной услуги
                            «Консультация». Дополнительные услуги юриста указаны
                            в его карточке.
                        </p>
                    )}

                    {(selLawyer.services || []).some(
                        (service) => (service.service_type || 'consultation') !== 'consultation',
                    ) && (
                        <p className="alert alert-info">
                            Представительство в суде и составление документов
                            не бронируются онлайн — они указаны в карточке юриста
                            и согласуются напрямую. Записаться можно на консультацию.
                        </p>
                    )}

                    {!selService && (
                        <p className="muted" style={{ textAlign: 'center' }}>
                            Выберите тип услуги, чтобы перейти к записи.
                        </p>
                    )}

                    {selService?.service_type === 'consultation' && (
                        loadingSlots ? (
                            <p style={{ textAlign: 'center' }}>Загружаем слоты…</p>
                        ) : slots.length > 0 ? (
                            <SlotCalendar slots={slots} selectedId={selSlot?.id} onSelect={setSelSlot} />
                        ) : (
                            <div className="empty-state slot-fallback">
                                <p>
                                    <strong>
                                        У юриста {selLawyer.username} пока нет свободных слотов
                                        на консультацию.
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
                        )
                    )}

                    {selService?.service_type === 'court' && (
                        <div className="booking-box">
                            <p className="muted">
                                Представительство в суде занимает день целиком. Выберите дату
                                заседания без времени — обычные слоты на этот день не показываются.
                            </p>
                            <label className="field-label" htmlFor="court-date">Дата суда</label>
                            <input
                                id="court-date"
                                className="input"
                                type="date"
                                min={todayIso}
                                value={courtDate}
                                onChange={(e) => setCourtDate(e.target.value)}
                            />
                            <p className="alert alert-info" style={{ marginTop: 12 }}>
                                От {selService.base_price ?? selService.price} ₽ (минимум {fmtNum(selService.min_hours)} ч),
                                далее {fmtNum(selService.hourly_rate)} ₽/час.
                                Итоговая стоимость — по факту.
                            </p>
                        </div>
                    )}

                    {selService?.service_type === 'document' && (
                        <div className="booking-box">
                            <p className="alert alert-info">
                                Предварительная стоимость: {fmtNum(documentPreview.price)} ₽
                                {documentPreview.totalPages > 0
                                    ? ` · ${documentPreview.totalPages} стр. (${fmtNum(documentPreview.calcHours)} ч, минимум ${fmtNum(selService.min_hours)} ч)`
                                    : ''}
                                {' '}· Срок: {DOCUMENT_TERM}
                            </p>
                            <p className="muted">
                                Описывать задачу не нужно. Запись не занимает слоты и дни —
                                юрист готовит документ параллельно с консультациями и судами.
                            </p>

                            {documentChecklist.length > 0 ? (
                                <div className="doc-upload-list">
                                    <h4>Обязательные документы по чек-листу</h4>
                                    {documentChecklist.map((doc) => {
                                        const entry = docEntries[doc.name] || {};
                                        return (
                                            <div className="doc-upload-row" key={doc.name}>
                                                <label
                                                    className="field-label"
                                                    htmlFor={`doc-pages-${doc.name}`}
                                                >
                                                    {friendlyDocName(doc.name)}
                                                </label>
                                                <div style={{ display: 'flex', gap: 12, flexWrap: 'wrap' }}>
                                                    <input
                                                        id={`doc-pages-${doc.name}`}
                                                        className="input"
                                                        type="number"
                                                        min="1"
                                                        max={MAX_DOC_PAGES}
                                                        placeholder="Страниц"
                                                        style={{ maxWidth: 130 }}
                                                        value={entry.pages ?? ''}
                                                        onChange={(e) => updateDocEntry(doc.name, {
                                                            pages: e.target.value,
                                                        })}
                                                    />
                                                    <input
                                                        className="input"
                                                        type="file"
                                                        accept=".pdf,.jpg,.jpeg,application/pdf,image/jpeg"
                                                        style={{ maxWidth: 320 }}
                                                        onChange={(e) => {
                                                            const file = e.target.files?.[0] || null;
                                                            updateDocEntry(doc.name, { file });
                                                            setDocErrors(validateDocFile(doc.name, file));
                                                        }}
                                                    />
                                                </div>
                                            </div>
                                        );
                                    })}
                                    {docErrors.length > 0 && (
                                        <ul className="alert alert-error">
                                            {docErrors.map((item, index) => (
                                                <li key={index}>{item}</li>
                                            ))}
                                        </ul>
                                    )}
                                </div>
                            ) : (
                                <p className="muted">
                                    Для этой услуги обязательные документы не заданы —
                                    укажите объём ниже или сразу оформите заказ.
                                </p>
                            )}
                        </div>
                    )}
                </section>
            )}

            {selService?.service_type === 'consultation' && selSlot && (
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

            {selService?.service_type === 'court' && courtDate && (
                <section className="booking-summary">
                    <div>
                        <strong>{selService.name}</strong>
                        <div className="muted">
                            {fmtDateOnly(courtDate)} · От {selService.base_price ?? selService.price} ₽ (минимум{' '}
                            {fmtNum(selService.min_hours)} ч), далее{' '}
                            {fmtNum(selService.hourly_rate)} ₽/час. Итоговая стоимость — по факту.
                        </div>
                    </div>
                    <button className="btn btn-primary" onClick={handleBook} disabled={booking}>
                        {booking ? 'Создаём запись…' : 'Подтвердить запись'}
                    </button>
                </section>
            )}

            {selService?.service_type === 'document' && (
                <section className="booking-summary">
                    <div>
                        <strong>{selService.name}</strong>
                        <div className="muted">
                            {fmtNum(documentPreview.price)} ₽
                            {documentPreview.totalPages > 0
                                ? ` · ${documentPreview.totalPages} стр.`
                                : ''}
                            {' '}· Срок: {DOCUMENT_TERM}
                        </div>
                    </div>
                    <button
                        className="btn btn-primary"
                        onClick={handleBook}
                        disabled={booking}
                    >
                        {booking ? 'Создаём заказ…' : 'Подтвердить заказ'}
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
