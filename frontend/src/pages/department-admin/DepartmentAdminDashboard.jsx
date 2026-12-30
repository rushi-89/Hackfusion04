import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { ClipboardList, Users, CheckCircle2, Clock3, ArrowRight, AlertTriangle, GitBranch } from "lucide-react";
import api from "../../services/api";
import Card from "../../components/common/Card";
import Button from "../../components/common/Button";
import { LoadingState } from "../../components/common/Loading";
import { ErrorState } from "../../components/common/States";
import StatCard from "../../components/dashboard/StatCard";
import { getErrorMessage } from "../../utils/errors";
import { useLocale } from "../../context/LocaleContext";

const SHORTCUTS = [
    { title: "Incoming Grievances", description: "Review new reports and assign them to officers.", to: "/department-admin/grievances", icon: ClipboardList },
    { title: "Officer Workload", description: "Check officer availability and active assignments.", to: "/department-admin/officers", icon: Users },
    { title: "Shared Incidents", description: "Coordinate reports linked to the same public issue.", to: "/department-admin/incidents", icon: AlertTriangle },
    { title: "AI & SLA Insights", description: "Review workload forecasts, priority signals and SLA risks.", to: "/department-admin/insights", icon: Clock3 },
    { title: "Resolution Approvals", description: "Verify officer evidence before citizen confirmation.", to: "/department-admin/approvals", icon: CheckCircle2 },
    { title: "Department Tasks", description: "Assign departmental work, transfer tasks and monitor dependencies.", to: "/department-admin/tasks", icon: GitBranch },
];

function DepartmentAdminDashboard() {
    const { t } = useLocale();
    const [summary, setSummary] = useState(null);
    const [error, setError] = useState("");
    const [loading, setLoading] = useState(true);

    const reload = useCallback(async () => {
        setLoading(true);
        setError("");
        try {
            const [grievanceResponse, officerResponse, incidentResponse, workloadResponse, recommendationResponse] = await Promise.all([
                api.get("/api/grievances/"),
                api.get("/api/workflow/officers"),
                api.get("/api/incidents/"),
                api.get("/api/coordination/workload/department"),
                api.get("/api/coordination/workload/officer-recommendations"),
            ]);
            const rows = grievanceResponse.data || [];
            setSummary({
                incoming: rows.filter((g) => ["submitted", "assigned"].includes(g.status)).length,
                active: rows.filter((g) => g.status === "in_progress").length,
                approvals: rows.filter((g) => g.status === "awaiting_department").length,
                officers: (officerResponse.data || []).length,
                incidents: (incidentResponse.data || []).length,
                workload: workloadResponse.data || null,
                officerRecommendations: recommendationResponse.data || null,
            });
        } catch (err) {
            setError(getErrorMessage(err));
        } finally {
            setLoading(false);
        }
    }, []);

    useEffect(() => {
        reload();
        const interval = window.setInterval(reload, 30000);
        return () => window.clearInterval(interval);
    }, [reload]);

    return (
        <div className="space-y-7">
            <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                    <p className="text-sm font-medium text-sage">{t("Department workspace")}</p>
                    <h1 className="mt-1 text-2xl font-bold text-slate-800">{t("Department Dashboard")}</h1>
                    <p className="mt-2 text-sm text-slate-500">{t("A quick overview of your department. Open a dedicated workspace to manage each activity.")}</p>
                </div>
                <Button variant="secondary" onClick={reload} loading={loading}>{t("Refresh overview")}</Button>
            </div>

            {error && <ErrorState message={error} onRetry={reload} />}
            {loading && !summary ? <LoadingState message={t("Loading department overview…")} /> : summary && (
                <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
                    <StatCard title={t("Incoming queue")} value={summary.incoming} detail={t("Waiting for assignment")} icon={ClipboardList} tone="amber" />
                    <StatCard title={t("Work in progress")} value={summary.active} detail={t("Officer tasks underway")} icon={Clock3} />
                    <StatCard title={t("Pending approvals")} value={summary.approvals} detail={t("Completion reviews required")} icon={CheckCircle2} tone="amber" />
                    <StatCard title={t("Department officers")} value={summary.officers} detail={t("Registered officers")} icon={Users} />
                </div>
            )}

            {summary?.workload && (
                <section className="space-y-4">
                    <div>
                        <h2 className="text-lg font-semibold text-slate-800">{t("Department task workload")}</h2>
                        <p className="mt-1 text-sm text-slate-500">{summary.workload.department_name} · {t("Live departmental task and officer allocation overview")}</p>
                    </div>
                    <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                        <StatCard title={t("Active tasks")} value={summary.workload.totals?.active_tasks ?? 0} detail={t("Currently open")} icon={GitBranch} />
                        <StatCard title={t("Overdue tasks")} value={summary.workload.totals?.overdue_tasks ?? 0} detail={t("Past their deadline")} icon={AlertTriangle} tone="amber" />
                        <StatCard title={t("Due within 48 hours")} value={summary.workload.totals?.due_within_48_hours ?? 0} detail={t("Approaching deadline")} icon={Clock3} tone="amber" />
                        <StatCard title={t("Blocked tasks")} value={summary.workload.totals?.blocked_tasks ?? 0} detail={t("Waiting for prerequisites")} icon={GitBranch} />
                        <StatCard title={t("Unassigned tasks")} value={summary.workload.totals?.unassigned_active_tasks ?? 0} detail={t("Need officer allocation")} icon={Users} />
                        <StatCard title={t("Awaiting approval")} value={summary.workload.totals?.awaiting_department_approval ?? 0} detail={t("Officer completion submitted")} icon={CheckCircle2} />
                    </div>
                    <div className="grid gap-4 lg:grid-cols-2">
                        <Card title={t("Officer task allocation")} subtitle={t("Active and completed task counts by officer.")}>
                            {summary.workload.officer_workload?.length ? (
                                <div className="space-y-3">
                                    {summary.workload.officer_workload.map((officer) => (
                                        <div key={officer.officer_id ?? "unassigned"} className="rounded-xl border border-beige p-3">
                                            <div className="flex flex-wrap items-center justify-between gap-2">
                                                <p className="text-sm font-semibold text-slate-800">{officer.officer_name}</p>
                                                <span className="text-xs text-slate-500">{officer.total_tasks} {t("total tasks")}</span>
                                            </div>
                                            <div className="mt-2 grid grid-cols-3 gap-2 text-xs">
                                                <div className="rounded-lg bg-slate-50 p-2"><strong className="block text-lg text-slate-900">{officer.active_tasks}</strong>{t("Active")}</div>
                                                <div className="rounded-lg bg-red-50 p-2"><strong className="block text-lg text-red-700">{officer.overdue_tasks}</strong>{t("Overdue")}</div>
                                                <div className="rounded-lg bg-emerald-50 p-2"><strong className="block text-lg text-emerald-700">{officer.completed_tasks}</strong>{t("Completed")}</div>
                                            </div>
                                        </div>
                                    ))}
                                </div>
                            ) : <p className="py-4 text-sm text-slate-500">{t("No departmental task allocation records yet.")}</p>}
                        </Card>
                        <Card title={t("Tasks needing attention")} subtitle={t("Prioritised operational follow-up for your department.")}>
                            {summary.workload.attention_tasks?.length ? (
                                <ul className="divide-y divide-beige">
                                    {summary.workload.attention_tasks.slice(0, 8).map((task) => (
                                        <li key={task.task_id} className="py-3">
                                            <div className="flex items-start justify-between gap-3">
                                                <div className="min-w-0">
                                                    <p className="text-sm font-semibold text-slate-800">#{task.task_id} · {task.title}</p>
                                                    <p className="mt-1 text-xs text-slate-500">{t("Grievance")} #{task.grievance_id} · {task.assigned_officer_name || t("Unassigned")}</p>
                                                </div>
                                                <span className={\`shrink-0 rounded-full px-2 py-1 text-[10px] font-semibold \${task.attention_reason === "overdue" ? "bg-red-100 text-red-800" : "bg-amber-100 text-amber-800"}\`}>{task.attention_reason.replaceAll("_", " ")}</span>
                                            </div>
                                            <p className="mt-1 text-[11px] text-slate-500">{t("Deadline")}: {task.deadline ? new Date(task.deadline).toLocaleString() : "—"}</p>
                                        </li>
                                    ))}
                                </ul>
                            ) : <p className="py-4 text-sm text-slate-500">{t("No tasks currently require special attention.")}</p>}
                            <div className="mt-3 flex justify-end">
                                <Button to="/department-admin/tasks" size="sm" variant="secondary">{t("Open task workspace")}</Button>
                            </div>
                        </Card>
                    </div>
                </section>
            )}

            {summary?.officerRecommendations && (
                <Card
                    title={t("Officer workload balance")}
                    subtitle={t("Suggested assignment order based on live workload. Recommendations do not assign or move tasks automatically.")}
                >
                    <div className="mb-3 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
                        <span>{summary.officerRecommendations.department_name}</span>
                        <span>{summary.officerRecommendations.unassigned_active_count} {t("unassigned active tasks")}</span>
                    </div>
                    <p className="mb-4 text-xs text-slate-500">{summary.officerRecommendations.ranking_method}</p>
                    {summary.officerRecommendations.eligible_officers?.length ? (
                        <div className="space-y-2">
                            {summary.officerRecommendations.eligible_officers.map((officer) => (
                                <div key={officer.officer_id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-beige p-3">
                                    <div>
                                        <p className="text-sm font-semibold text-slate-800">
                                            {officer.recommendation_rank}. {officer.officer_name}
                                        </p>
                                        <p className="mt-1 text-xs text-slate-500">
                                            {officer.designation || t("Officer")} · {t(officer.availability_status)} · {officer.active_tasks} {t("active")} · {officer.overdue_tasks} {t("overdue")} · {officer.due_within_48_hours} {t("due soon")}
                                        </p>
                                    </div>
                                    <span className="rounded-full bg-emerald-50 px-3 py-1 text-xs font-semibold text-emerald-700">
                                        {t("Recommended order")} #{officer.recommendation_rank}
                                    </span>
                                </div>
                            ))}
                        </div>
                    ) : (
                        <p className="py-3 text-sm text-slate-500">{t("No officers are currently eligible for new assignments.")}</p>
                    )}
                    {summary.officerRecommendations.unassigned_active_tasks?.length > 0 && (
                        <div className="mt-4 border-t border-beige pt-3">
                            <p className="mb-2 text-sm font-semibold text-slate-800">{t("Unassigned tasks to review")}</p>
                            <ul className="space-y-2">
                                {summary.officerRecommendations.unassigned_active_tasks.slice(0, 5).map((task) => (
                                    <li key={task.task_id} className="flex flex-wrap items-center justify-between gap-2 text-sm">
                                        <span className="text-slate-700">#{task.task_id} · {task.title}</span>
                                        <span className="text-xs text-slate-500">{task.status.replaceAll("_", " ")}</span>
                                    </li>
                                ))}
                            </ul>
                        </div>
                    )}
                    <div className="mt-4 flex justify-end">
                        <Button to="/department-admin/tasks" size="sm" variant="secondary">{t("Review assignments")}</Button>
                    </div>
                </Card>
            )}

            <section>
                <div className="mb-4">
                    <h2 className="text-lg font-semibold text-slate-800">{t("Department workspaces")}</h2>
                    <p className="mt-1 text-sm text-slate-500">{t("Each activity has its own page to keep this dashboard focused.")}</p>
                </div>
                <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
                    {SHORTCUTS.map(({ title, description, to, icon: Icon }) => (
                        <Link key={to} to={to} className="group rounded-2xl border border-beige bg-white p-5 shadow-sm transition hover:-translate-y-0.5 hover:border-sage/50 hover:shadow-md">
                            <div className="flex items-start justify-between gap-3">
                                <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-sage/10 text-sage"><Icon size={21} /></span>
                                <ArrowRight size={18} className="text-slate-400 transition group-hover:translate-x-1 group-hover:text-sage" />
                            </div>
                            <h3 className="mt-4 font-semibold text-slate-800">{t(title)}</h3>
                            <p className="mt-1 text-sm leading-6 text-slate-500">{t(description)}</p>
                        </Link>
                    ))}
                </div>
            </section>
        </div>
    );
}

export default DepartmentAdminDashboard;
