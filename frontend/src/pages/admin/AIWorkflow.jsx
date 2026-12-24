import { useCallback, useEffect, useState } from "react";
import { ArrowRight, Workflow, Languages, Tags, GitMerge, Timer, Users, Activity, RefreshCw, ExternalLink, Clock3, CheckCircle2, AlertCircle } from "lucide-react";
import PageHeader from "../../components/common/PageHeader";
import { useLocale } from "../../context/LocaleContext";
import Card from "../../components/common/Card";
import Button from "../../components/common/Button";
import Notice from "../../components/common/Notice";
import api from "../../services/api";

const PIPELINE = [
    { title: "Multilingual grievance intake", description: "Accept citizen grievance details through the supported text and voice intake experience.", icon: Languages },
    { title: "Category and policy assessment", description: "Apply category matching, sensitivity checks and human-review rules before department routing.", icon: Tags },
    { title: "Duplicate and incident grouping", description: "Identify related reports while preserving every citizen's individual grievance reference.", icon: GitMerge },
    { title: "SLA and priority assessment", description: "Use live grievance deadlines and explainable rules to identify cases requiring attention.", icon: Timer },
    { title: "Department and officer workflow", description: "Route reviewed grievances to departments and let department administrators assign officers.", icon: Users },
];

function formatDuration(value) {
    if (typeof value !== "number" || !Number.isFinite(value)) return "—";
    return value < 1 ? `${Math.round(value * 1000)} ms` : `${value.toFixed(2)} s`;
}

function formatTimestamp(value) {
    if (!value) return "—";
    const date = new Date(value);
    return Number.isNaN(date.getTime()) ? "—" : date.toLocaleString();
}

function AIWorkflow() {
    const { t } = useLocale();
    const [data, setData] = useState(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState("");

    const loadTraces = useCallback(async () => {
        setLoading(true);
        setError("");
        try {
            const response = await api.get("/api/admin/observability/traces", { params: { limit: 25, page: 1 } });
            setData(response.data);
        } catch (err) {
            setError(err.response?.data?.detail || err.message || "Unable to load Langfuse traces.");
        } finally {
            setLoading(false);
        }
    }, []);

    useEffect(() => { loadTraces(); }, [loadTraces]);

    const metrics = data?.metrics || {};
    const traces = Array.isArray(data?.traces) ? data.traces : [];

    return (
        <>
            <PageHeader title={t("AI Workflow")} subtitle={t("Live workflow execution and observability from the GrievSathi system.")} />

            <Card title={t("Grievance processing")} icon={Workflow} className="mb-6">
                <ol className="space-y-3">
                    {PIPELINE.map((step, index) => {
                        const Icon = step.icon;
                        return (
                            <li key={step.title} className="flex items-start gap-3">
                                <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-sage-light/25 text-sage"><Icon size={18} /></span>
                                <div className="min-w-0 flex-1">
                                    <p className="text-sm font-semibold text-slate-800">{index + 1}. {t(step.title)}</p>
                                    <p className="mt-1 text-xs leading-5 text-slate-500">{t(step.description)}</p>
                                </div>
                                {index < PIPELINE.length - 1 && <ArrowRight size={15} className="mt-2 hidden text-slate-300 sm:block" />}
                            </li>
                        );
                    })}
                </ol>
            </Card>

            <section className="space-y-4" aria-labelledby="observability-heading">
                <div className="flex flex-wrap items-center justify-between gap-3">
                    <div>
                        <h2 id="observability-heading" className="text-lg font-bold text-slate-900">{t("AI Observability & Traces")}</h2>
                        <p className="mt-1 text-sm text-slate-500">{t("Live execution records retrieved from the connected Langfuse project.")}</p>
                    </div>
                    <Button variant="secondary" size="sm" onClick={loadTraces} disabled={loading}>
                        <RefreshCw size={15} className={loading ? "animate-spin" : ""} /> {t("Refresh")}
                    </Button>
                </div>

                {error && <Notice tone="warn">{error}</Notice>}
                {data && !data.available && <Notice tone="warn">{data.message || t("Langfuse is not configured.")}</Notice>}

                <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                    <MetricCard label={t("Traces loaded")} value={metrics.total ?? "—"} icon={Activity} />
                    <MetricCard label={t("Recorded")} value={metrics.successful ?? "—"} icon={CheckCircle2} />
                    <MetricCard label={t("Failed")} value={metrics.failed ?? "—"} icon={AlertCircle} />
                    <MetricCard label={t("Average latency")} value={formatDuration(metrics.average_latency_seconds)} icon={Clock3} />
                </div>

                <Card title={t("Recent execution traces")} subtitle={t("Latest records returned by Langfuse. Select a trace to inspect its full execution.")}>
                    {loading && !data ? (
                        <p className="py-8 text-center text-sm text-slate-500">{t("Loading live trace records…")}</p>
                    ) : traces.length === 0 ? (
                        <p className="py-8 text-center text-sm text-slate-500">{t("No trace records are available for this project yet.")}</p>
                    ) : (
                        <div className="overflow-x-auto">
                            <table className="min-w-full text-left text-sm">
                                <thead>
                                    <tr className="border-b border-beige text-xs uppercase tracking-wide text-slate-400">
                                        <th className="px-3 py-3 font-semibold">{t("Workflow")}</th>
                                        <th className="px-3 py-3 font-semibold">{t("Started")}</th>
                                        <th className="px-3 py-3 font-semibold">{t("Duration")}</th>
                                        <th className="px-3 py-3 font-semibold">{t("Status")}</th>
                                        <th className="px-3 py-3 text-right font-semibold">{t("Trace")}</th>
                                    </tr>
                                </thead>
                                <tbody className="divide-y divide-beige/60">
                                    {traces.map((trace) => (
                                        <tr key={trace.id} className="hover:bg-cream/40">
                                            <td className="px-3 py-3">
                                                <p className="font-semibold text-slate-800">{trace.name}</p>
                                                <p className="mt-1 max-w-xs truncate text-xs text-slate-400">{trace.id}</p>
                                            </td>
                                            <td className="whitespace-nowrap px-3 py-3 text-slate-600">{formatTimestamp(trace.timestamp)}</td>
                                            <td className="whitespace-nowrap px-3 py-3 text-slate-600">{formatDuration(trace.latency)}</td>
                                            <td className="px-3 py-3">
                                                <span className={`inline-flex rounded-full px-2.5 py-1 text-xs font-semibold ${trace.status === "failed" ? "bg-red-50 text-red-700" : "bg-emerald-50 text-emerald-700"}`}>
                                                    {trace.status === "failed" ? t("Failed") : t("Recorded")}
                                                </span>
                                            </td>
                                            <td className="px-3 py-3 text-right">
                                                {trace.trace_url ? (
                                                    <a href={trace.trace_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1.5 font-semibold text-sage hover:underline">
                                                        {t("Open")} <ExternalLink size={14} />
                                                    </a>
                                                ) : <span className="text-xs text-slate-400">—</span>}
                                            </td>
                                        </tr>
                                    ))}
                                </tbody>
                            </table>
                        </div>
                    )}
                    <p className="mt-3 text-xs text-slate-400">{t("Showing up to 25 real records from Langfuse. Trace links require authorized Langfuse project access.")}</p>
                </Card>
            </section>

            <div className="mt-6 flex items-start gap-3 rounded-2xl border border-sage/15 bg-sage-light/10 p-4">
                <Activity size={18} className="mt-0.5 shrink-0 text-sage" />
                <p className="text-xs leading-5 text-slate-600">{t("Metrics and trace rows are calculated from live Langfuse API responses. Complaint text, citizen contact details and other private data are not displayed here.")}</p>
            </div>
        </>
    );
}

function MetricCard({ label, value, icon: Icon }) {
    return (
        <div className="rounded-2xl border border-beige bg-white p-4 shadow-sm">
            <div className="flex items-center justify-between gap-3">
                <p className="text-xs font-semibold text-slate-500">{label}</p>
                <span className="flex h-8 w-8 items-center justify-center rounded-xl bg-sage-light/25 text-sage"><Icon size={16} /></span>
            </div>
            <p className="mt-3 text-2xl font-bold tabular-nums text-slate-900">{value}</p>
        </div>
    );
}

export default AIWorkflow;
