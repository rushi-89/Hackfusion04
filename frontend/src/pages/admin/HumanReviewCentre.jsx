import { useCallback, useEffect, useMemo, useState } from "react";
import {
    AlertTriangle, CheckCircle2,
    Clock3, FileClock, Filter, History, RefreshCw, ShieldAlert,
    ShieldCheck, Siren, Users, XCircle,
} from "lucide-react";
import api from "../../services/api";
import { getCategories } from "../../services/categoryService";
import Button from "../../components/common/Button";
import Notice from "../../components/common/Notice";
import { useAuth } from "../../context/AuthContext";
import { formatDateTime, timeAgo } from "../../utils/format";
import { getErrorMessage } from "../../utils/errors";

const BAND_STYLES = {
    P0: { label: "P0 · Critical", pill: "bg-red-100 text-red-800 ring-red-200", bar: "bg-red-500", panel: "border-red-200 bg-red-50/40" },
    P1: { label: "P1 · Urgent", pill: "bg-orange-100 text-orange-800 ring-orange-200", bar: "bg-orange-500", panel: "border-orange-200 bg-orange-50/35" },
    P2: { label: "P2 · High", pill: "bg-amber-100 text-amber-800 ring-amber-200", bar: "bg-amber-500", panel: "border-amber-200 bg-amber-50/25" },
    P3: { label: "P3 · Normal", pill: "bg-blue-100 text-blue-800 ring-blue-200", bar: "bg-blue-500", panel: "border-blue-200 bg-blue-50/25" },
    P4: { label: "P4 · Low", pill: "bg-slate-100 text-slate-700 ring-slate-200", bar: "bg-slate-400", panel: "border-slate-200 bg-slate-50/60" },
};

const FILTERS = [
    { key: "all", label: "All cases" },
    { key: "P0", label: "P0 Critical" },
    { key: "P1", label: "P1 Urgent" },
    { key: "sensitive", label: "Protected" },
    { key: "sla", label: "SLA at risk" },
    { key: "review_overdue", label: "Review overdue" },
    { key: "unclaimed", label: "Unclaimed" },
];

function ReviewEvidencePhoto({ attachmentId, fileName }) {
    const [src, setSrc] = useState("");
    const [failed, setFailed] = useState(false);
    useEffect(() => {
        let active = true;
        let objectUrl = "";
        api.get("/api/workflow/attachments/" + attachmentId, { responseType: "blob" })
            .then((response) => {
                objectUrl = URL.createObjectURL(response.data);
                if (active) setSrc(objectUrl);
            })
            .catch(() => { if (active) setFailed(true); });
        return () => {
            active = false;
            if (objectUrl) URL.revokeObjectURL(objectUrl);
        };
    }, [attachmentId]);
    return (
        <div className="mt-3 rounded-lg border border-emerald-200 bg-white p-3">
            <p className="text-xs font-bold text-emerald-800">Citizen photo response · {fileName || "Evidence photo"}</p>
            {src ? <img src={src} alt="Photo submitted by the citizen" className="mt-2 max-h-64 w-full rounded-lg object-contain" /> : <p className="mt-2 text-xs text-slate-500">{failed ? "Photo preview is unavailable." : "Loading citizen photo…"}</p>}
        </div>
    );
}

function MetricCard({ label, value, detail, tone = "slate", icon: Icon }) {
    const styles = {
        red: "border-red-200 bg-red-50 text-red-700",
        amber: "border-amber-200 bg-amber-50 text-amber-800",
        blue: "border-blue-200 bg-blue-50 text-blue-800",
        green: "border-emerald-200 bg-emerald-50 text-emerald-800",
        slate: "border-beige bg-white text-slate-800",
    };
    return (
        <div className={`rounded-2xl border p-4 shadow-sm ${styles[tone]}`}>
            <div className="flex items-center justify-between gap-3">
                <span className="text-xs font-semibold">{label}</span>
                {Icon && <Icon size={17} className="opacity-75" />}
            </div>
            <p className="mt-2 text-3xl font-extrabold tabular-nums">{value}</p>
            <p className="mt-1 text-[11px] opacity-75">{detail}</p>
        </div>
    );
}

function formatHours(hours) {
    if (hours === null || hours === undefined) return "SLA not available";
    const absolute = Math.abs(hours);
    const value = absolute < 1 ? "<1 hour" : absolute < 24
        ? `${Math.round(absolute)} hour(s)`
        : `${(absolute / 24).toFixed(1)} day(s)`;
    return hours < 0 ? `${value} overdue` : `${value} remaining`;
}

function TriageBreakdown({ item }) {
    const factors = [
        ["Severity", item.score_breakdown?.severity ?? 0, 35, "bg-red-500"],
        ["Vulnerable impact", item.score_breakdown?.vulnerable_impact ?? 0, 15, "bg-orange-500"],
        ["SLA pressure", item.score_breakdown?.sla_pressure ?? 0, 25, "bg-amber-500"],
        ["Related reports", item.score_breakdown?.related_reports ?? 0, 10, "bg-blue-500"],
        ["Queue age", item.score_breakdown?.queue_age ?? 0, 15, "bg-slate-500"],
    ];
    return (
        <div className="rounded-xl border border-beige/70 bg-[#fffdfa] p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                    <p className="text-sm font-bold text-slate-800">Why this case is ranked here</p>
                    <p className="mt-0.5 text-xs text-slate-500">Explainable triage score · Not a probability of harm</p>
                </div>
                <span className="rounded-full bg-slate-900 px-3 py-1 text-sm font-extrabold text-white tabular-nums">
                    {item.triage_score ?? 0}/100
                </span>
            </div>
            <div className="mt-4 grid gap-3 sm:grid-cols-2">
                {factors.map(([label, score, max, color]) => (
                    <div key={label}>
                        <div className="mb-1 flex items-center justify-between gap-2 text-xs">
                            <span className="font-medium text-slate-600">{label}</span>
                            <span className="font-bold tabular-nums text-slate-800">{score}/{max}</span>
                        </div>
                        <div className="h-2 overflow-hidden rounded-full bg-slate-100">
                            <div className={`h-full rounded-full ${color}`} style={{ width: `${Math.min(100, (score / max) * 100)}%` }} />
                        </div>
                    </div>
                ))}
            </div>
            {item.priority_reasons?.length > 0 && (
                <ul className="mt-4 space-y-1.5 border-t border-beige/70 pt-3">
                    {item.priority_reasons.map((reason, index) => (
                        <li key={index} className="flex items-start gap-2 text-xs leading-5 text-slate-600">
                            <span className="mt-1.5 h-1.5 w-1.5 shrink-0 rounded-full bg-sage" />
                            {reason}
                        </li>
                    ))}
                </ul>
            )}
        </div>
    );
}

function HumanReviewCentre() {
    const { user } = useAuth();
    const [items, setItems] = useState([]);
    const [categories, setCategories] = useState([]);
    const [selections, setSelections] = useState({});
    const [priorities, setPriorities] = useState({});
    const [notes, setNotes] = useState({});
    const [overrideReasons, setOverrideReasons] = useState({});
    const [informationRequests, setInformationRequests] = useState({});
    const [photoRequirements, setPhotoRequirements] = useState({});
    const [filter, setFilter] = useState("all");
    const [sortBy, setSortBy] = useState("priority");
    const [loading, setLoading] = useState(true);
    const [busyId, setBusyId] = useState(null);
    const [error, setError] = useState("");
    const [message, setMessage] = useState("");

    const load = useCallback(async () => {
        setLoading(true);
        setError("");
        try {
            const [queueResponse, categoryList] = await Promise.all([
                api.get("/api/admin/grievances/review-queue"),
                getCategories(),
            ]);
            setItems(Array.isArray(queueResponse.data) ? queueResponse.data : []);
            setCategories(Array.isArray(categoryList) ? categoryList : []);
        } catch (err) {
            setError(getErrorMessage(err));
        } finally {
            setLoading(false);
        }
    }, []);

    useEffect(() => { load(); }, [load]);

    const update = (setter, id, value) => setter((current) => ({ ...current, [id]: value }));

    const counts = useMemo(() => ({
        all: items.length,
        critical: items.filter((item) => item.triage_band === "P0").length,
        urgent: items.filter((item) => item.triage_band === "P1").length,
        sensitive: items.filter((item) => item.sensitivity_level === "protected").length,
        sla: items.filter((item) => ["breached", "due_within_24h", "due_within_72h"].includes(item.sla_state)).length,
        reviewOverdue: items.filter((item) => item.review_overdue).length,
        unclaimed: items.filter((item) => !item.review_assigned_to_user_id).length,
    }), [items]);

    const shown = useMemo(() => {
        const filtered = items.filter((item) => {
            if (filter === "P0") return item.triage_band === "P0";
            if (filter === "P1") return item.triage_band === "P1";
            if (filter === "sensitive") return item.sensitivity_level === "protected";
            if (filter === "sla") return ["breached", "due_within_24h", "due_within_72h"].includes(item.sla_state);
            if (filter === "review_overdue") return item.review_overdue;
            if (filter === "unclaimed") return !item.review_assigned_to_user_id;
            return true;
        });
        const bandRank = { P0: 0, P1: 1, P2: 2, P3: 3, P4: 4 };
        return filtered.sort((left, right) => {
            if (sortBy === "oldest") return new Date(left.created_at || 0) - new Date(right.created_at || 0);
            if (sortBy === "newest") return new Date(right.created_at || 0) - new Date(left.created_at || 0);
            if (sortBy === "sla") {
                const leftHours = left.sla_remaining_hours ?? Number.POSITIVE_INFINITY;
                const rightHours = right.sla_remaining_hours ?? Number.POSITIVE_INFINITY;
                return leftHours - rightHours;
            }
            return (bandRank[left.triage_band] ?? 5) - (bandRank[right.triage_band] ?? 5)
                || (right.triage_score ?? 0) - (left.triage_score ?? 0)
                || (left.sla_remaining_hours ?? Number.POSITIVE_INFINITY) - (right.sla_remaining_hours ?? Number.POSITIVE_INFINITY)
                || new Date(left.created_at || 0) - new Date(right.created_at || 0);
        });
    }, [items, filter, sortBy]);

    const claim = async (item) => {
        setBusyId(item.id);
        setError("");
        setMessage("");
        try {
            await api.post(`/api/admin/grievances/${item.id}/claim-review`);
            setMessage(`You claimed grievance #${item.id} for review.`);
            await load();
        } catch (err) {
            setError(getErrorMessage(err));
            await load();
        } finally {
            setBusyId(null);
        }
    };

    const release = async (item) => {
        setBusyId(item.id);
        setError("");
        try {
            await api.post(`/api/admin/grievances/${item.id}/release-review`);
            setMessage(`Grievance #${item.id} was returned to the shared review queue.`);
            await load();
        } catch (err) {
            setError(getErrorMessage(err));
        } finally {
            setBusyId(null);
        }
    };

    const requestInformation = async (item) => {
        const note = (informationRequests[item.id] || "").trim();
        if (note.length < 10) {
            setError("Explain what information the citizen needs to provide (at least 10 characters).");
            return;
        }
        setBusyId(item.id);
        setError("");
        setMessage("");
        try {
            const response = await api.post(`/api/admin/grievances/${item.id}/request-information`, { note, require_photo: Boolean(photoRequirements[item.id]) });
            setMessage(response.data.message || "Information request sent to the citizen.");
            update(setInformationRequests, item.id, "");
            update(setPhotoRequirements, item.id, false);
            await load();
        } catch (err) {
            setError(getErrorMessage(err));
        } finally {
            setBusyId(null);
        }
    };

    const review = async (item, action) => {
        const categoryCode = selections[item.id] || item.category_code || "";
        const note = (notes[item.id] || "").trim();
        const selectedPriority = priorities[item.id] || item.recommended_priority || item.priority || "medium";
        const overrideReason = (overrideReasons[item.id] || "").trim();
        if (action === "approve" && !categoryCode) {
            setError("Select the correct official category before approving this grievance.");
            return;
        }
        if (action === "reject" && !note) {
            setError("Enter a reason before rejecting this grievance.");
            return;
        }
        if (action === "approve" && selectedPriority !== item.recommended_priority && !overrideReason) {
            setError("Explain why you are overriding the recommended priority.");
            return;
        }
        setBusyId(item.id);
        setError("");
        setMessage("");
        try {
            const response = await api.post(`/api/admin/grievances/${item.id}/review`, {
                action,
                category_code: action === "approve" ? categoryCode : null,
                priority: selectedPriority,
                priority_override_reason: overrideReason || null,
                note: note || null,
            });
            setMessage(response.data.message);
            await load();
        } catch (err) {
            setError(getErrorMessage(err));
        } finally {
            setBusyId(null);
        }
    };

    return (
        <div className="space-y-6">
            <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                    <div className="flex items-center gap-2">
                        <ShieldAlert size={21} className="text-sage" />
                        <h1 className="text-2xl font-bold text-slate-800">Human Review Centre</h1>
                    </div>
                    <p className="mt-1 text-sm text-slate-500">Risk-ranked review queue. Safety, SLA pressure, vulnerable impact, related reports and waiting time inform the order.</p>
                </div>
                <Button variant="secondary" icon={RefreshCw} onClick={load} loading={loading}>Refresh</Button>
            </div>

            <div className="flex items-start gap-3 rounded-xl border border-blue-200 bg-blue-50 p-4 text-blue-900">
                <ShieldCheck size={21} className="mt-0.5 shrink-0" />
                <p className="text-sm leading-6">
                    Only System Admins can access this queue. The triage score is a transparent operational aid, not an AI probability or an automatic approval/rejection. Sensitive cases receive protected handling separately from urgency.
                </p>
            </div>

            {error && <Notice tone="error">{error}</Notice>}
            {message && <Notice tone="success">{message}</Notice>}

            <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-6">
                <MetricCard label="Pending review" value={counts.all} detail="All cases in this queue" tone="slate" icon={FileClock} />
                <MetricCard label="P0 critical" value={counts.critical} detail="Highest attention first" tone="red" icon={Siren} />
                <MetricCard label="P1 urgent" value={counts.urgent} detail="Same-day review recommended" tone="amber" icon={AlertTriangle} />
                <MetricCard label="Protected cases" value={counts.sensitive} detail="Restricted information handling" tone="blue" icon={ShieldCheck} />
                <MetricCard label="SLA at risk" value={counts.sla} detail="Breached or due within 72 hours" tone="amber" icon={Clock3} />
                <MetricCard label="Review overdue" value={counts.reviewOverdue} detail="Waiting more than 24 hours" tone="red" icon={FileClock} />
            </section>

            <section className="overflow-hidden rounded-2xl border border-beige bg-white shadow-sm">
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-beige/70 p-4">
                    <div>
                        <h2 className="flex items-center gap-2 text-sm font-bold text-slate-900"><Filter size={16} /> Queue filters</h2>
                        <p className="mt-1 text-xs text-slate-500">Default order is highest risk first, then nearest SLA deadline and oldest submission.</p>
                    </div>
                    <label className="flex items-center gap-2 text-xs font-semibold text-slate-600">
                        Sort by
                        <select value={sortBy} onChange={(event) => setSortBy(event.target.value)} className="rounded-lg border border-beige bg-white px-3 py-2 text-xs">
                            <option value="priority">Recommended priority</option>
                            <option value="sla">Nearest SLA deadline</option>
                            <option value="oldest">Oldest submitted</option>
                            <option value="newest">Newest submitted</option>
                        </select>
                    </label>
                    <div className="flex w-full gap-2 overflow-x-auto pb-1">
                        {FILTERS.map((item) => {
                            const active = filter === item.key;
                            const count = item.key === "all" ? counts.all
                                : item.key === "P0" ? counts.critical
                                    : item.key === "P1" ? counts.urgent
                                        : item.key === "sensitive" ? counts.sensitive
                                            : item.key === "sla" ? counts.sla
                                                : item.key === "review_overdue" ? counts.reviewOverdue : counts.unclaimed;
                            return (
                                <button
                                    key={item.key}
                                    type="button"
                                    onClick={() => setFilter(item.key)}
                                    aria-pressed={active}
                                    className={`inline-flex shrink-0 items-center gap-2 rounded-full border px-3 py-2 text-xs font-semibold transition ${active ? "border-slate-800 bg-slate-800 text-white" : "border-beige bg-white text-slate-600 hover:border-sage hover:bg-sage-light/10"}`}
                                >
                                    {item.label}
                                    <span className={`rounded-full px-1.5 py-0.5 text-[10px] ${active ? "bg-white/15 text-white" : "bg-slate-100 text-slate-600"}`}>{count}</span>
                                </button>
                            );
                        })}
                    </div>
                </div>
                {loading ? (
                    <div className="p-8 text-center text-sm text-slate-500">Calculating the review queue…</div>
                ) : shown.length === 0 ? (
                    <div className="p-10 text-center">
                        <CheckCircle2 className="mx-auto text-emerald-600" size={32} />
                        <h3 className="mt-3 font-semibold text-slate-800">{items.length ? "No cases match this filter" : "No grievances waiting for review"}</h3>
                        <p className="mt-1 text-sm text-slate-500">{items.length ? "Choose another filter to see more of the review queue." : "New uncertain, sensitive or policy-flagged cases will appear here."}</p>
                        {items.length > 0 && <button type="button" onClick={() => setFilter("all")} className="mt-3 text-sm font-semibold text-sage">Show all cases</button>}
                    </div>
                ) : (
                    <div className="space-y-5 p-4 sm:p-5">
                        {shown.map((item) => {
                            const evidence = item.ai_review_data || {};
                            const multiDepartmentImpacts = Array.isArray(evidence.multi_department_impacts)
                                ? evidence.multi_department_impacts
                                : [];
                            const suggestedDependencies = Array.isArray(evidence.multi_department_suggested_dependencies)
                                ? evidence.multi_department_suggested_dependencies
                                : [];
                            const departmentNameByCode = Object.fromEntries(
                                multiDepartmentImpacts.map((impact) => [
                                    impact.department_code,
                                    impact.department_name || impact.department_code,
                                ]),
                            );
                            const band = BAND_STYLES[item.triage_band] || BAND_STYLES.P4;
                            const verifiedSimilarCases = (evidence.similar_grievances || [])
                                .filter((caseItem) => caseItem.verified_real_source === true);
                            const isMyCase = item.review_assigned_to_user_id === user?.id;
                            const assignedElsewhere = item.review_assigned_to_user_id && !isMyCase;
                            const activeInformationRequest = (item.review_history || [])
                                .slice()
                                .reverse()
                                .find((event) => event.action === "information_requested");
                            const selectedPriority = priorities[item.id] || item.recommended_priority || item.priority || "medium";
                            return (
                                <article key={item.id} className={`overflow-hidden rounded-2xl border bg-white shadow-sm ${band.panel}`}>
                                    <div className="flex flex-wrap items-start justify-between gap-3 border-b border-black/5 px-4 py-4 sm:px-5">
                                        <div className="min-w-0">
                                            <div className="flex flex-wrap items-center gap-2">
                                                <span className="text-xs font-bold uppercase tracking-wide text-slate-500">Grievance #{item.id}</span>
                                                <span className={`rounded-full px-2.5 py-1 text-[11px] font-extrabold ring-1 ${band.pill}`}>{band.label}</span>
                                                {item.sensitivity_level === "protected" && <span className="inline-flex items-center gap-1 rounded-full bg-violet-100 px-2.5 py-1 text-[10px] font-bold text-violet-800"><ShieldCheck size={12} /> Protected handling</span>}
                                                {item.sla_state === "breached" && <span className="rounded-full bg-red-100 px-2.5 py-1 text-[10px] font-bold text-red-800">Resolution SLA breached</span>}
                                                {item.review_overdue && <span className="rounded-full bg-rose-100 px-2.5 py-1 text-[10px] font-bold text-rose-800">Review overdue</span>}
                                            </div>
                                            <h2 className="mt-2 text-lg font-bold leading-snug text-slate-900">{item.title}</h2>
                                            <p className="mt-1 text-xs text-slate-500">{item.location || "Location not provided"}</p>
                                        </div>
                                        <div className="flex shrink-0 items-center gap-3 rounded-xl border border-white/80 bg-white/90 px-3 py-2 shadow-sm">
                                            <div className="text-right">
                                                <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-500">Triage score</p>
                                                <p className="text-2xl font-extrabold tabular-nums text-slate-900">{item.triage_score}<span className="text-xs font-semibold text-slate-400">/100</span></p>
                                            </div>
                                            <div className={`h-10 w-2 overflow-hidden rounded-full bg-slate-100 ${band.bar}`} />
                                        </div>
                                    </div>

                                    <div className="grid gap-3 border-b border-beige/60 bg-white/70 px-4 py-3 sm:grid-cols-2 xl:grid-cols-4 sm:px-5">
                                        <div>
                                            <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">Submitted</p>
                                            <p className="mt-1 text-xs font-semibold text-slate-800">{formatDateTime(item.created_at)}</p>
                                            <p className="text-[11px] text-slate-500">{timeAgo(item.created_at)}</p>
                                        </div>
                                        <div>
                                            <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">Resolution SLA</p>
                                            <p className={`mt-1 text-xs font-semibold ${item.sla_state === "breached" ? "text-red-700" : item.sla_state.startsWith("due_") ? "text-amber-700" : "text-slate-800"}`}>{formatHours(item.sla_remaining_hours)}</p>
                                            <p className="text-[11px] text-slate-500">{item.sla_due_at ? `Due ${formatDateTime(item.sla_due_at)}` : "No official deadline available"}</p>
                                        </div>
                                        <div>
                                            <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">Human review SLA</p>
                                            <p className={`mt-1 text-xs font-semibold ${item.review_overdue ? "text-red-700" : "text-slate-800"}`}>{item.review_overdue ? "Overdue" : "Within 24-hour target"}</p>
                                            <p className="text-[11px] text-slate-500">{item.review_due_at ? `Target ${formatDateTime(item.review_due_at)}` : "Target unavailable"}</p>
                                        </div>
                                        <div>
                                            <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">Review owner</p>
                                            <p className="mt-1 text-xs font-semibold text-slate-800">{item.review_assigned_to_name || "Unclaimed"}</p>
                                            <p className="text-[11px] text-slate-500">{item.review_stage === "claimed" ? "Being reviewed" : "Shared queue"}</p>
                                        </div>
                                    </div>

                                    <div className="space-y-4 p-4 sm:p-5">
                                        <p className="whitespace-pre-wrap text-sm leading-6 text-slate-700">{item.description}</p>

                                        <div className="grid gap-3 sm:grid-cols-2">
                                            <div className="rounded-xl border border-beige/70 bg-white p-3">
                                                <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">Classification confidence</p>
                                                <p className="mt-1 text-base font-bold text-slate-900">{typeof evidence.confidence === "number" ? `${Math.round(evidence.confidence * 100)}%` : "Not available"}</p>
                                                <p className="mt-0.5 text-xs text-slate-500">Category match: {evidence.category_match_status || "Not available"}</p>
                                            </div>
                                            <div className="rounded-xl border border-beige/70 bg-white p-3">
                                                <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">Privacy and policy handling</p>
                                                <p className="mt-1 text-sm font-bold text-slate-900">{item.sensitivity_level === "protected" ? "Protected case" : "Standard handling"}</p>
                                                <p className="mt-0.5 text-xs text-slate-500">{item.handling_reasons?.join(" · ") || (item.identity_protection_required ? "Identity protection required" : "No special handling flag")}</p>
                                            </div>
                                        </div>

                                        <TriageBreakdown item={item} />

                                        {Array.isArray(evidence.policy_flags) && evidence.policy_flags.length > 0 && (
                                            <div className="rounded-xl border border-violet-200 bg-violet-50/50 p-4">
                                                <p className="text-xs font-bold uppercase tracking-wide text-violet-900">Policy flags from the AI guardrail</p>
                                                <div className="mt-2 flex flex-wrap gap-2">
                                                    {evidence.policy_flags.map((flag) => (
                                                        <span key={flag} className="rounded-full border border-violet-200 bg-white px-2.5 py-1 text-[10px] font-semibold text-violet-800">{flag.replaceAll("_", " ")}</span>
                                                    ))}
                                                </div>
                                            </div>
                                        )}

                                        {evidence.multi_department_detection_status === "unavailable" && (
                                            <div className="rounded-xl border border-amber-200 bg-amber-50/60 p-4">
                                                <p className="text-xs font-bold uppercase tracking-wide text-amber-900">Multi-department analysis unavailable</p>
                                                <p className="mt-1 text-sm leading-6 text-slate-700">
                                                    GrievSathi could not validate all affected services. Do not assume this is a single-department case; verify the complaint manually before routing.
                                                </p>
                                            </div>
                                        )}

                                        {multiDepartmentImpacts.length > 0 && (
                                            <section className="rounded-xl border border-cyan-200 bg-cyan-50/40 p-4">
                                                <div className="flex flex-wrap items-start justify-between gap-2">
                                                    <div>
                                                        <p className="text-xs font-bold uppercase tracking-wide text-cyan-950">Multi-department impact analysis</p>
                                                        <p className="mt-1 text-xs leading-5 text-slate-600">
                                                            AI recommendations grounded in the citizen's wording. Verify department scope and work before creating tasks.
                                                        </p>
                                                    </div>
                                                    <span className="rounded-full border border-cyan-200 bg-white px-2.5 py-1 text-[10px] font-bold text-cyan-900">
                                                        {multiDepartmentImpacts.length} department{multiDepartmentImpacts.length === 1 ? "" : "s"} identified
                                                    </span>
                                                </div>

                                                <div className="mt-3 grid gap-3 md:grid-cols-2">
                                                    {multiDepartmentImpacts.map((impact) => (
                                                        <article key={impact.department_code} className="rounded-lg border border-cyan-100 bg-white p-3">
                                                            <div className="flex flex-wrap items-start justify-between gap-2">
                                                                <div>
                                                                    <p className="text-sm font-bold text-slate-900">{impact.department_name || impact.department_code}</p>
                                                                    <p className="mt-0.5 text-xs font-medium text-cyan-800">{impact.service}</p>
                                                                </div>
                                                                <span className="rounded-full bg-slate-100 px-2 py-1 text-[10px] font-semibold text-slate-700">
                                                                    {typeof impact.confidence === "number" ? `${Math.round(impact.confidence * 100)}% confidence` : "Confidence unavailable"}
                                                                </span>
                                                            </div>
                                                            {impact.source === "official_category" ? (
                                                                <div className="mt-3 rounded-md bg-slate-50 p-2.5">
                                                                    <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">Official category basis</p>
                                                                    <p className="mt-1 text-xs leading-5 text-slate-700">{impact.category_code || "Verified category"} · Primary service selected for this grievance</p>
                                                                </div>
                                                            ) : impact.evidence ? (
                                                                <div className="mt-3 rounded-md bg-slate-50 p-2.5">
                                                                    <p className="text-[10px] font-semibold uppercase tracking-wide text-slate-400">Evidence in complaint</p>
                                                                    <p className="mt-1 whitespace-pre-wrap text-xs leading-5 text-slate-700">“{impact.evidence}”</p>
                                                                </div>
                                                            ) : null}
                                                            <p className="mt-3 text-xs font-semibold text-slate-500">Suggested work</p>
                                                            <p className="mt-1 text-sm leading-5 text-slate-700">{impact.work_summary}</p>
                                                        </article>
                                                    ))}
                                                </div>

                                                {suggestedDependencies.length > 0 && (
                                                    <div className="mt-3 rounded-lg border border-cyan-100 bg-white p-3">
                                                        <p className="text-xs font-bold text-slate-800">Suggested work order · requires confirmation</p>
                                                        <div className="mt-2 space-y-2">
                                                            {suggestedDependencies.map((dependency) => (
                                                                <div
                                                                    key={`${dependency.task_department_code}-${dependency.depends_on_department_code}`}
                                                                    className="rounded-md bg-slate-50 p-2.5"
                                                                >
                                                                    <p className="text-xs font-semibold text-slate-800">
                                                                        {departmentNameByCode[dependency.task_department_code] || dependency.task_department_code}
                                                                        <span className="mx-1 text-slate-400">waits for</span>
                                                                        {departmentNameByCode[dependency.depends_on_department_code] || dependency.depends_on_department_code}
                                                                    </p>
                                                                    <p className="mt-1 text-xs leading-5 text-slate-600">{dependency.reason}</p>
                                                                    <p className="mt-1 text-[10px] text-slate-400">
                                                                        {typeof dependency.confidence === "number" ? `${Math.round(dependency.confidence * 100)}% confidence` : "Confidence unavailable"} · Human confirmation required
                                                                    </p>
                                                                </div>
                                                            ))}
                                                        </div>
                                                    </div>
                                                )}
                                            </section>
                                        )}

                                        {(item.review_reasons?.length > 0 || evidence.errors?.length > 0 || evidence.missing_fields?.length > 0) && (
                                            <div className="rounded-xl border border-amber-200 bg-amber-50/60 p-4">
                                                <p className="text-xs font-bold uppercase tracking-wide text-amber-900">Why human verification was requested</p>
                                                <p className="mt-1 text-sm leading-6 text-slate-700">{item.review_reasons?.[0] || evidence.errors?.join(" ") || evidence.category_match_details?.reason || "Additional human verification is required."}</p>
                                                {evidence.missing_fields?.length > 0 && <p className="mt-2 text-xs text-slate-600">Potentially missing: {evidence.missing_fields.join(", ")}</p>}
                                            </div>
                                        )}

                                        {verifiedSimilarCases.length > 0 && (
                                            <details className="rounded-xl border border-indigo-100 bg-indigo-50/50 p-4">
                                                <summary className="cursor-pointer text-sm font-semibold text-slate-800">Verified real case evidence ({verifiedSimilarCases.length})</summary>
                                                <p className="mt-2 text-xs text-slate-600">Privacy-eligible verified matches are supporting context only, not an automated decision.</p>
                                                <div className="mt-3 space-y-3">
                                                    {verifiedSimilarCases.map((caseItem) => (
                                                        <div key={caseItem.grievance_code} className="rounded-lg border border-indigo-100 bg-white p-3">
                                                            <p className="text-xs font-semibold text-slate-500">{caseItem.grievance_code || "Historical case"}</p>
                                                            <p className="mt-1 text-sm font-semibold text-slate-800">{caseItem.category || "Unclassified"}{caseItem.subcategory ? ` — ${caseItem.subcategory}` : ""}</p>
                                                            {caseItem.complaint_excerpt && <p className="mt-2 text-sm text-slate-700">{caseItem.complaint_excerpt}</p>}
                                                            {caseItem.resolution_text && <p className="mt-2 text-sm text-slate-700"><strong>Recorded resolution:</strong> {caseItem.resolution_text}</p>}
                                                            <p className="mt-2 text-xs text-slate-500">{caseItem.evidence_rationale}</p>
                                                        </div>
                                                    ))}
                                                </div>
                                            </details>
                                        )}

                                        {item.review_history?.length > 0 && (
                                            <details className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                                                <summary className="flex cursor-pointer items-center gap-2 text-sm font-semibold text-slate-700"><History size={15} /> Review audit trail</summary>
                                                <ol className="mt-3 space-y-2">
                                                    {item.review_history.map((event, index) => (
                                                        <li key={index} className="flex flex-wrap justify-between gap-2 text-xs text-slate-600">
                                                            <div className="min-w-0 flex-1">
                                                                <span><strong>{event.actor_name || "System Admin"}</strong> · {String(event.action || "").replaceAll("_", " ")}</span>
                                                                {event.metadata?.request_note && <p className="mt-1 whitespace-pre-wrap text-slate-600">Request: {event.metadata.request_note}</p>}
                                                                {event.metadata?.response && <p className="mt-1 whitespace-pre-wrap text-emerald-700">Citizen response: {event.metadata.response}</p>}
                                                            </div>
                                                            <time>{formatDateTime(event.occurred_at)}</time>
                                                        </li>
                                                    ))}
                                                </ol>
                                            </details>
                                        )}

                                        {!isMyCase ? (
                                            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-beige bg-white p-3">
                                                <div className="text-xs text-slate-600">
                                                    {assignedElsewhere
                                                        ? `This case is currently claimed by ${item.review_assigned_to_name || "another System Admin"}.`
                                                        : "Claim this case before making a review decision. Other administrators will see who owns it."}
                                                </div>
                                                {!assignedElsewhere && (
                                                    <Button size="sm" icon={Users} loading={busyId === item.id} disabled={busyId !== null} onClick={() => claim(item)}>
                                                        Claim review
                                                    </Button>
                                                )}
                                            </div>
                                        ) : (
                                            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-emerald-200 bg-emerald-50/70 p-3">
                                                <p className="text-xs font-semibold text-emerald-800">You own this review. Complete the decision or release it back to the shared queue.</p>
                                                <Button size="sm" variant="secondary" loading={busyId === item.id} disabled={busyId !== null} onClick={() => release(item)}>Release case</Button>
                                            </div>
                                        )}

                                        {isMyCase && activeInformationRequest?.metadata?.response_attachment_id && (
                                            <ReviewEvidencePhoto
                                                attachmentId={activeInformationRequest.metadata.response_attachment_id}
                                                fileName={activeInformationRequest.metadata.response_attachment_name}
                                            />
                                        )}

                                        {isMyCase && item.review_stage === "awaiting_citizen" && (
                                            <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-4">
                                                <p className="flex items-center gap-2 text-sm font-bold text-amber-900"><Clock3 size={16} /> Waiting for citizen response</p>
                                                <p className="mt-1 text-xs leading-5 text-amber-900/80">The review decision is paused until the citizen responds to this request.</p>
                                                {activeInformationRequest?.metadata?.request_note && (
                                                    <div className="mt-3 rounded-lg border border-amber-200 bg-white/80 p-3 text-sm text-slate-700">
                                                        {activeInformationRequest.metadata.request_note}
                                                    </div>
                                                )}
                                            </div>
                                        )}

                                        {isMyCase && item.review_stage !== "awaiting_citizen" && (
                                            <div className="rounded-xl border border-blue-200 bg-blue-50/60 p-4">
                                                <p className="text-sm font-bold text-blue-900">Request additional information</p>
                                                <p className="mt-1 text-xs leading-5 text-blue-900/75">Use this when evidence or location details are insufficient. The citizen will receive an in-app notification and can reply from the grievance details page.</p>
                                                <textarea
                                                    className="mt-3 min-h-16 w-full rounded-lg border border-blue-200 bg-white px-3 py-2 text-sm"
                                                    value={informationRequests[item.id] || ""}
                                                    onChange={(event) => update(setInformationRequests, item.id, event.target.value)}
                                                    minLength={10}
                                                    maxLength={2000}
                                                    placeholder="Ask a specific question, for example: Please share a nearby landmark and when the water discolouration was first noticed."
                                                />
                                                <label className="mt-3 flex items-start gap-2 text-xs font-medium text-blue-900">
                                                    <input type="checkbox" checked={Boolean(photoRequirements[item.id])} onChange={(event) => update(setPhotoRequirements, item.id, event.target.checked)} className="mt-0.5 rounded border-blue-300" />
                                                    Require the citizen to upload a photo
                                                </label>
                                                <div className="mt-2 flex justify-end">
                                                    <button
                                                        type="button"
                                                        onClick={() => requestInformation(item)}
                                                        disabled={busyId !== null || (informationRequests[item.id] || "").trim().length < 10}
                                                        className="rounded-lg border border-blue-200 bg-white px-3 py-2 text-xs font-bold text-blue-800 transition hover:bg-blue-100 disabled:cursor-not-allowed disabled:opacity-50"
                                                    >
                                                        Request from citizen
                                                    </button>
                                                </div>
                                            </div>
                                        )}

                                        {isMyCase && item.review_stage !== "awaiting_citizen" && (
                                            <>
                                                <div className="grid gap-3 sm:grid-cols-2">
                                                    <label className="text-sm font-semibold text-slate-700">
                                                        Official category
                                                        <select
                                                            className="mt-1 w-full rounded-lg border border-beige bg-white px-3 py-2.5 text-sm font-normal"
                                                            value={selections[item.id] ?? item.category_code ?? ""}
                                                            onChange={(event) => update(setSelections, item.id, event.target.value)}
                                                        >
                                                            <option value="">Select category</option>
                                                            {categories.map((category) => (
                                                                <option key={category.category_code} value={category.category_code}>
                                                                    {category.category} — {category.subcategory}
                                                                </option>
                                                            ))}
                                                        </select>
                                                    </label>
                                                    <label className="text-sm font-semibold text-slate-700">
                                                        Final priority
                                                        <select
                                                            className="mt-1 w-full rounded-lg border border-beige bg-white px-3 py-2.5 text-sm font-normal"
                                                            value={priorities[item.id] || item.recommended_priority || item.priority || "medium"}
                                                            onChange={(event) => update(setPriorities, item.id, event.target.value)}
                                                        >
                                                            <option value="low">Low</option>
                                                            <option value="medium">Medium</option>
                                                            <option value="high">High</option>
                                                            <option value="urgent">Urgent</option>
                                                            <option value="critical">Critical</option>
                                                        </select>
                                                    </label>
                                                </div>
                                                {(
                                                    <label className="block text-sm font-semibold text-amber-900">
                                                        Reason for priority override (required only when changing the recommendation)
                                                        <textarea
                                                            className="mt-1 min-h-16 w-full rounded-lg border border-amber-200 bg-amber-50/50 px-3 py-2 text-sm font-normal"
                                                            value={overrideReasons[item.id] || ""}
                                                            onChange={(event) => update(setOverrideReasons, item.id, event.target.value)}
                                                            placeholder="Explain why the recommended priority should be changed."
                                                        />
                                                    </label>
                                                )}
                                                <label className="block text-sm font-semibold text-slate-700">
                                                    Review note / rejection reason
                                                    <textarea
                                                        className="mt-1 min-h-20 w-full rounded-lg border border-beige bg-white px-3 py-2 text-sm font-normal"
                                                        value={notes[item.id] || ""}
                                                        onChange={(event) => update(setNotes, item.id, event.target.value)}
                                                        placeholder="Optional for approval; required if rejecting."
                                                    />
                                                </label>
                                                <div className="flex flex-wrap justify-end gap-3">
                                                    <Button
                                                        variant="danger"
                                                        icon={XCircle}
                                                        loading={busyId === item.id}
                                                        disabled={busyId !== null}
                                                        onClick={() => review(item, "reject")}
                                                    >Reject</Button>
                                                    <Button
                                                        icon={CheckCircle2}
                                                        loading={busyId === item.id}
                                                        disabled={busyId !== null}
                                                        onClick={() => review(item, "approve")}
                                                    >Approve and route</Button>
                                                </div>
                                            </>
                                        )}
                                    </div>
                                </article>
                            );
                        })}
                    </div>
                )}
            </section>
        </div>
    );
}

export default HumanReviewCentre;
