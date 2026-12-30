import { useCallback, useEffect, useMemo, useState } from "react";
import {
    ArrowDownRight, CheckCircle2, Clock3, GitBranch,
    Network, RefreshCw, ShieldAlert, Users,
} from "lucide-react";
import api from "../../services/api";
import PageHeader from "../../components/common/PageHeader";
import Button from "../../components/common/Button";
import Notice from "../../components/common/Notice";
import Card from "../../components/common/Card";
import { EmptyState, ErrorState } from "../../components/common/States";
import { LoadingState } from "../../components/common/Loading";
import { PriorityBadge } from "../../components/common/StatusBadge";
import { getErrorMessage } from "../../utils/errors";

const TASK_STATUS = {
    blocked: "bg-amber-50 text-amber-800",
    ready: "bg-blue-50 text-blue-800",
    in_progress: "bg-sky-50 text-sky-800",
    completed: "bg-emerald-50 text-emerald-800",
    cancelled: "bg-slate-100 text-slate-600",
};

const FILTERS = [
    { key: "all", label: "All" },
    { key: "blocked", label: "Blocked" },
    { key: "ready", label: "Ready" },
    { key: "in_progress", label: "In progress" },
    { key: "completed", label: "Completed" },
];

function statusLabel(value) {
    return String(value || "unknown").replaceAll("_", " ");
}

function defaultDeadline(recommendation) {
    const suggested = recommendation.sla_due_at ? new Date(recommendation.sla_due_at) : null;
    const date = suggested && suggested.getTime() > Date.now()
        ? suggested
        : new Date(Date.now() + 7 * 24 * 60 * 60 * 1000);
    return date.toISOString().slice(0, 10);
}

function dependencyKey(grievanceId, taskCode, prerequisiteCode) {
    return `${grievanceId}:${taskCode}:${prerequisiteCode}`;
}

function RecommendationCard({
    recommendation,
    selected,
    setSelected,
    confirmedDependencies,
    setConfirmedDependencies,
    deadline,
    setDeadline,
    busy,
    onCreate,
}) {
    const existingDepartmentIds = new Set(recommendation.existing_department_ids || []);
    const availableImpacts = recommendation.impacts.filter(
        (impact) => !existingDepartmentIds.has(impact.department_id),
    );
    const selectedCodes = new Set(selected || []);
    const existingTaskByDepartment = new Map();
    (recommendation.existing_tasks || []).forEach((task) => {
        const current = existingTaskByDepartment.get(task.department_id);
        if (!current || (current.status === "completed" && task.status !== "completed")) {
            existingTaskByDepartment.set(task.department_id, task);
        }
    });

    const toggleImpact = (code, checked) => {
        setSelected((current) => {
            const previous = current[recommendation.grievance_id] || [];
            const next = checked
                ? [...new Set([...previous, code])]
                : previous.filter((item) => item !== code);
            return { ...current, [recommendation.grievance_id]: next };
        });
    };

    const toggleDependency = (key, checked) => {
        setConfirmedDependencies((current) => ({ ...current, [key]: checked }));
    };

    const applicableDependencies = recommendation.suggested_dependencies.filter((edge) => {
        const waiting = recommendation.impacts.find((impact) => impact.department_code === edge.task_department_code);
        const prerequisite = recommendation.impacts.find((impact) => impact.department_code === edge.depends_on_department_code);
        if (!waiting || !prerequisite || !selectedCodes.has(edge.task_department_code)) return false;
        const prerequisiteAlreadyExists = existingTaskByDepartment.has(prerequisite.department_id);
        return selectedCodes.has(edge.depends_on_department_code) || prerequisiteAlreadyExists;
    });

    return (
        <article className="overflow-hidden rounded-2xl border border-beige bg-white shadow-sm">
            <div className="flex flex-wrap items-start justify-between gap-3 border-b border-beige bg-cream/50 px-5 py-4">
                <div className="min-w-0">
                    <p className="text-xs font-bold uppercase tracking-wide text-slate-500">
                        Grievance #{recommendation.grievance_id} · {recommendation.category_code || "Civic service"}
                    </p>
                    <h3 className="mt-1 text-lg font-bold text-slate-900">{recommendation.title}</h3>
                    <p className="mt-1 text-xs text-slate-500">{recommendation.location || "Location not provided"} · {statusLabel(recommendation.status)}</p>
                </div>
                <PriorityBadge priority={recommendation.priority} />
            </div>

            <div className="space-y-4 p-5">
                {!recommendation.can_create_tasks && (
                    <Notice tone="warn" title="Initial routing must be completed first">
                        {recommendation.eligibility_reason || "This grievance is not yet eligible for departmental task creation."}
                    </Notice>
                )}

                <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                        <p className="text-sm font-semibold text-slate-800">Detected department impacts</p>
                        <p className="text-xs text-slate-500">Select only the work items you approve. Existing department tasks are protected from duplicate creation.</p>
                    </div>
                    <span className="rounded-full bg-cyan-50 px-2.5 py-1 text-xs font-bold text-cyan-900">
                        {recommendation.impacts.length} departments
                    </span>
                </div>

                <div className="grid gap-3 md:grid-cols-2">
                    {recommendation.impacts.map((impact) => {
                        const alreadyExists = existingDepartmentIds.has(impact.department_id);
                        const checked = selectedCodes.has(impact.department_code);
                        return (
                            <label
                                key={impact.department_code}
                                className={`block rounded-xl border p-4 transition ${alreadyExists ? "border-emerald-200 bg-emerald-50/40" : checked ? "border-sage bg-sage/5" : "border-beige bg-white hover:border-sage/50"}`}
                            >
                                <span className="flex items-start gap-3">
                                    <input
                                        type="checkbox"
                                        checked={checked}
                                        disabled={!recommendation.can_create_tasks || alreadyExists || busy}
                                        onChange={(event) => toggleImpact(impact.department_code, event.target.checked)}
                                        className="mt-1 h-4 w-4 rounded border-slate-300 text-sage focus:ring-sage"
                                    />
                                    <span className="min-w-0 flex-1">
                                        <span className="flex flex-wrap items-center justify-between gap-2">
                                            <span className="text-sm font-bold text-slate-900">{impact.department_name}</span>
                                            {alreadyExists && <span className="rounded-full bg-emerald-100 px-2 py-0.5 text-[10px] font-bold text-emerald-800">Task already exists</span>}
                                        </span>
                                        <span className="mt-1 block text-xs font-medium text-slate-500">{impact.service || impact.department_code}</span>
                                        <span className="mt-2 block text-sm leading-5 text-slate-700">{impact.work_summary}</span>
                                        {impact.evidence ? (
                                            <span className="mt-3 block rounded-lg bg-slate-50 px-3 py-2 text-xs text-slate-600">
                                                Evidence: “{impact.evidence}”
                                            </span>
                                        ) : (
                                            <span className="mt-3 block rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">
                                                Official category basis · verify the exact work scope
                                            </span>
                                        )}
                                        <span className="mt-2 block text-[11px] text-slate-400">
                                            AI confidence: {typeof impact.confidence === "number" ? `${Math.round(impact.confidence * 100)}%` : "not available"}
                                        </span>
                                    </span>
                                </span>
                            </label>
                        );
                    })}
                </div>

                {recommendation.suggested_dependencies.length > 0 && (
                    <div className="rounded-xl border border-indigo-100 bg-indigo-50/40 p-4">
                        <div className="flex items-center gap-2">
                            <GitBranch size={16} className="text-indigo-700" />
                            <p className="text-sm font-semibold text-indigo-950">Suggested work order</p>
                        </div>
                        <p className="mt-1 text-xs leading-5 text-slate-600">
                            Dependencies are advisory. Confirm each relationship; independent tasks remain parallel.
                        </p>
                        <div className="mt-3 space-y-2">
                            {recommendation.suggested_dependencies.map((edge) => {
                                const waiting = recommendation.impacts.find((impact) => impact.department_code === edge.task_department_code);
                                const prerequisite = recommendation.impacts.find((impact) => impact.department_code === edge.depends_on_department_code);
                                const prerequisiteExists = prerequisite && existingTaskByDepartment.has(prerequisite.department_id);
                                const waitingSelected = selectedCodes.has(edge.task_department_code);
                                const prerequisiteSelected = selectedCodes.has(edge.depends_on_department_code) || prerequisiteExists;
                                const key = dependencyKey(recommendation.grievance_id, edge.task_department_code, edge.depends_on_department_code);
                                const checked = Boolean(confirmedDependencies[key]);
                                return (
                                    <label key={key} className={`flex items-start gap-3 rounded-lg border bg-white px-3 py-3 ${waitingSelected && prerequisiteSelected ? "border-indigo-200" : "border-beige opacity-60"}`}>
                                        <input
                                            type="checkbox"
                                            checked={checked}
                                            disabled={!waitingSelected || !prerequisiteSelected || busy}
                                            onChange={(event) => toggleDependency(key, event.target.checked)}
                                            className="mt-0.5 h-4 w-4 rounded border-slate-300 text-indigo-700 focus:ring-indigo-600"
                                        />
                                        <span className="min-w-0 text-xs leading-5 text-slate-700">
                                            <span className="flex flex-wrap items-center gap-1 font-semibold text-slate-900">
                                                {waiting?.department_name || edge.task_department_code}
                                                <ArrowDownRight size={13} className="text-indigo-600" />
                                                waits for {prerequisite?.department_name || edge.depends_on_department_code}
                                            </span>
                                            {edge.reason}
                                            <span className="mt-1 block text-[10px] text-slate-400">
                                                Dependency confidence: {typeof edge.confidence === "number" ? `${Math.round(edge.confidence * 100)}%` : "not available"}
                                            </span>
                                        </span>
                                    </label>
                                );
                            })}
                        </div>
                    </div>
                )}

                <div className="flex flex-wrap items-end justify-between gap-3 border-t border-beige pt-4">
                    <label className="block min-w-48">
                        <span className="text-xs font-semibold text-slate-600">Department task deadline</span>
                        <input
                            type="date"
                            value={deadline || defaultDeadline(recommendation)}
                            min={new Date().toISOString().slice(0, 10)}
                            disabled={!recommendation.can_create_tasks || busy}
                            onChange={(event) => setDeadline((current) => ({ ...current, [recommendation.grievance_id]: event.target.value }))}
                            className="mt-1 block w-full rounded-lg border border-beige bg-white px-3 py-2 text-sm text-slate-700"
                        />
                    </label>
                    <Button
                        icon={CheckCircle2}
                        loading={busy}
                        disabled={!recommendation.can_create_tasks || selectedCodes.size === 0 || busy}
                        onClick={() => onCreate(recommendation)}
                    >
                        Approve and create {selectedCodes.size || ""} task{selectedCodes.size === 1 ? "" : "s"}
                    </Button>
                </div>
            </div>
        </article>
    );
}

function DepartmentCoordination() {
    const [recommendations, setRecommendations] = useState([]);
    const [tasks, setTasks] = useState([]);
    const [escalations, setEscalations] = useState([]);
    const [departments, setDepartments] = useState([]);
    const [workload, setWorkload] = useState(null);
    const [scanningOverdue, setScanningOverdue] = useState(false);
    const [selected, setSelected] = useState({});
    const [confirmedDependencies, setConfirmedDependencies] = useState({});
    const [deadlines, setDeadlines] = useState({});
    const [decisionDepartments, setDecisionDepartments] = useState({});
    const [decisionReasons, setDecisionReasons] = useState({});
    const [filter, setFilter] = useState("all");
    const [loading, setLoading] = useState(true);
    const [busyId, setBusyId] = useState(null);
    const [error, setError] = useState("");
    const [message, setMessage] = useState("");

    const load = useCallback(async () => {
        setLoading(true);
        setError("");
        try {
            const [recommendationResponse, taskResponse, escalationResponse, departmentResponse, workloadResponse] = await Promise.all([
                api.get("/api/coordination/recommendations"),
                api.get("/api/coordination/tasks"),
                api.get("/api/coordination/escalations"),
                api.get("/api/departments/"),
                api.get("/api/coordination/workload/overview"),
            ]);
            setRecommendations(recommendationResponse.data || []);
            setTasks(taskResponse.data || []);
            setEscalations(escalationResponse.data || []);
            setDepartments(departmentResponse.data || []);
            setWorkload(workloadResponse.data || null);
        } catch (err) {
            setError(getErrorMessage(err));
        } finally {
            setLoading(false);
        }
    }, []);

    useEffect(() => { load(); }, [load]);

    const taskCounts = useMemo(() => ({
        total: tasks.length,
        blocked: tasks.filter((task) => task.status === "blocked").length,
        active: tasks.filter((task) => task.status === "in_progress").length,
        completed: tasks.filter((task) => task.status === "completed").length,
    }), [tasks]);

    const visibleTasks = useMemo(
        () => filter === "all" ? tasks : tasks.filter((task) => task.status === filter),
        [tasks, filter],
    );

    const createApprovedTasks = async (recommendation) => {
        const grievanceId = recommendation.grievance_id;
        const pickedCodes = selected[grievanceId] || [];
        const picked = recommendation.impacts.filter((impact) => pickedCodes.includes(impact.department_code));
        if (!picked.length) return;

        const confirmedEdges = recommendation.suggested_dependencies.filter((edge) => (
            Boolean(confirmedDependencies[dependencyKey(grievanceId, edge.task_department_code, edge.depends_on_department_code)])
            && pickedCodes.includes(edge.task_department_code)
        ));

        const existingTasksByDepartment = new Map();
        (recommendation.existing_tasks || []).forEach((task) => {
            const current = existingTasksByDepartment.get(task.department_id);
            if (!current || (current.status === "completed" && task.status !== "completed")) {
                existingTasksByDepartment.set(task.department_id, task);
            }
        });

        const pending = [...picked];
        const ordered = [];
        while (pending.length) {
            const pendingCodes = new Set(pending.map((impact) => impact.department_code));
            const nextIndex = pending.findIndex((impact) => confirmedEdges
                .filter((edge) => edge.task_department_code === impact.department_code)
                .every((edge) => !pendingCodes.has(edge.depends_on_department_code)));
            if (nextIndex < 0) {
                setError("The confirmed dependency selection contains a cycle. Remove one dependency and try again.");
                return;
            }
            ordered.push(pending.splice(nextIndex, 1)[0]);
        }

        const deadlineDate = deadlines[grievanceId] || defaultDeadline(recommendation);
        if (!deadlineDate || deadlineDate < new Date().toISOString().slice(0, 10)) {
            setError("Choose a task deadline today or later.");
            return;
        }

        setBusyId(grievanceId);
        setError("");
        setMessage("");
        const createdByCode = new Map();
        let createdCount = 0;
        try {
            for (const impact of ordered) {
                const prerequisiteCodes = confirmedEdges
                    .filter((edge) => edge.task_department_code === impact.department_code)
                    .map((edge) => edge.depends_on_department_code);
                const dependencyTaskIds = prerequisiteCodes.map((code) => {
                    const prerequisiteImpact = recommendation.impacts.find((item) => item.department_code === code);
                    const created = createdByCode.get(code);
                    if (created) return created.id;
                    const existing = prerequisiteImpact
                        ? existingTasksByDepartment.get(prerequisiteImpact.department_id)
                        : null;
                    return existing && existing.status !== "completed" ? existing.id : null;
                }).filter(Boolean);

                const descriptionParts = [
                    `Service: ${impact.service || impact.department_name}`,
                    `Proposed work: ${impact.work_summary}`,
                    impact.evidence ? `Citizen evidence: ${impact.evidence}` : "Basis: official category; confirm the precise work scope.",
                ];
                const taskResponse = await api.post(
                    `/api/coordination/grievances/${grievanceId}/tasks`,
                    {
                        title: (impact.work_summary || impact.service || impact.department_name).slice(0, 200),
                        description: descriptionParts.join("\n"),
                        department_id: impact.department_id,
                        deadline: new Date(`${deadlineDate}T23:59:00`).toISOString(),
                        priority: ["low", "medium", "high", "critical"].includes(recommendation.priority)
                            ? recommendation.priority : "medium",
                        required_for_closure: true,
                        dependency_task_ids: dependencyTaskIds,
                    },
                );
                createdByCode.set(impact.department_code, taskResponse.data);
                createdCount += 1;
            }

            setSelected((current) => ({ ...current, [grievanceId]: [] }));
            setMessage(`Created ${createdCount} approved departmental task${createdCount === 1 ? "" : "s"} for grievance #${grievanceId}.`);
            await load();
        } catch (err) {
            setError(createdCount
                ? `Created ${createdCount} task(s), but the next task failed: ${getErrorMessage(err)} Review the remaining recommendations before retrying.`
                : getErrorMessage(err));
            if (createdCount) {
                setSelected((current) => ({ ...current, [grievanceId]: [] }));
            }
            await load();
        } finally {
            setBusyId(null);
        }
    };

    const scanOverdueTasks = async () => {
        setScanningOverdue(true);
        setError("");
        setMessage("");
        try {
            const response = await api.post("/api/coordination/escalations/scan-overdue");
            const created = Number(response.data?.escalations_created || 0);
            setMessage(
                created
                    ? `Overdue scan completed. Created ${created} new SLA escalation(s).`
                    : "Overdue scan completed. No new SLA escalations were required.",
            );
            await load();
        } catch (err) {
            setError(getErrorMessage(err));
        } finally {
            setScanningOverdue(false);
        }
    };

    const resolveEscalation = async (escalation) => {
        const finalDepartmentId = Number(decisionDepartments[escalation.id]);
        const reason = (decisionReasons[escalation.id] || "").trim();
        if (!finalDepartmentId || reason.length < 10) {
            setError("Select the final owning department and enter a decision reason of at least 10 characters.");
            return;
        }
        setBusyId(`escalation-${escalation.id}`);
        setError("");
        setMessage("");
        try {
            await api.post(`/api/coordination/escalations/${escalation.id}/decision`, {
                final_department_id: finalDepartmentId,
                decision_reason: reason,
            });
            setMessage(`Ownership decision recorded for task #${escalation.task_id}.`);
            await load();
        } catch (err) {
            setError(getErrorMessage(err));
        } finally {
            setBusyId(null);
        }
    };

    return (
        <div className="space-y-7">
            <PageHeader
                title="Department Coordination"
                subtitle="Review AI-supported work breakdowns, approve departmental tasks, monitor delivery and resolve cross-department ownership escalations."
                actions={<Button variant="secondary" icon={RefreshCw} onClick={load} loading={loading}>Refresh</Button>}
            />

            {error && <Notice tone="error">{error}</Notice>}
            {message && <Notice tone="success">{message}</Notice>}

            {loading && !tasks.length && !recommendations.length ? (
                <LoadingState message="Loading department coordination…" />
            ) : (
                <>
                    <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                        <Card title="Department tasks" icon={Network}>
                            <p className="text-3xl font-extrabold tabular-nums text-slate-900">{taskCounts.total}</p>
                            <p className="mt-1 text-xs text-slate-500">Across all visible departments</p>
                        </Card>
                        <Card title="Blocked" icon={Clock3}>
                            <p className="text-3xl font-extrabold tabular-nums text-amber-700">{taskCounts.blocked}</p>
                            <p className="mt-1 text-xs text-slate-500">Waiting for prerequisites</p>
                        </Card>
                        <Card title="In progress" icon={Users}>
                            <p className="text-3xl font-extrabold tabular-nums text-sky-700">{taskCounts.active}</p>
                            <p className="mt-1 text-xs text-slate-500">Active officer work</p>
                        </Card>
                        <Card title="Completed" icon={CheckCircle2}>
                            <p className="text-3xl font-extrabold tabular-nums text-emerald-700">{taskCounts.completed}</p>
                            <p className="mt-1 text-xs text-slate-500">Departmental work items closed</p>
                        </Card>
                    </section>

                    {workload && (
                        <section className="space-y-4">
                            <div className="flex flex-wrap items-end justify-between gap-3">
                                <div>
                                    <h2 className="text-lg font-bold text-slate-900">Cross-department workload</h2>
                                    <p className="mt-1 text-sm text-slate-500">Live workload signals from persisted departmental tasks. Due-soon means the next {workload.due_soon_window_hours || 48} hours.</p>
                                </div>
                                <Button variant="secondary" size="sm" icon={ShieldAlert} loading={scanningOverdue} onClick={scanOverdueTasks}>Scan overdue tasks</Button>
                            </div>
                            <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
                                {[
                                    ["Active tasks", workload.totals?.active_tasks, "text-slate-900"],
                                    ["Overdue", workload.totals?.overdue_tasks, "text-red-700"],
                                    ["Due within 48 hours", workload.totals?.due_within_48_hours, "text-amber-700"],
                                    ["Blocked", workload.totals?.blocked_tasks, "text-orange-700"],
                                    ["Unassigned", workload.totals?.unassigned_active_tasks, "text-indigo-700"],
                                    ["Awaiting approval", workload.totals?.awaiting_department_approval, "text-sky-700"],
                                ].map(([label, value, tone]) => (
                                    <Card key={label}>
                                        <p className="text-xs font-semibold uppercase tracking-wide text-slate-500">{label}</p>
                                        <p className={`mt-2 text-3xl font-extrabold tabular-nums ${tone}`}>{value ?? 0}</p>
                                    </Card>
                                ))}
                            </div>
                            <div className="grid gap-3 lg:grid-cols-2">
                                {(workload.departments || []).map((department) => (
                                    <article key={department.department_id} className="rounded-2xl border border-beige bg-white p-4">
                                        <div className="flex items-start justify-between gap-3">
                                            <div>
                                                <h3 className="font-semibold text-slate-900">{department.department_name}</h3>
                                                <p className="mt-1 text-xs text-slate-500">{department.active_tasks} active · {department.total_tasks} total</p>
                                            </div>
                                            <span className="rounded-full bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-700">{department.overdue_tasks} overdue</span>
                                        </div>
                                        <div className="mt-3 grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
                                            <div className="rounded-lg bg-red-50 p-2"><strong className="block text-lg text-red-700">{department.overdue_tasks}</strong><span className="text-red-800">Overdue</span></div>
                                            <div className="rounded-lg bg-amber-50 p-2"><strong className="block text-lg text-amber-700">{department.blocked_tasks}</strong><span className="text-amber-800">Blocked</span></div>
                                            <div className="rounded-lg bg-indigo-50 p-2"><strong className="block text-lg text-indigo-700">{department.unassigned_active_tasks}</strong><span className="text-indigo-800">Unassigned</span></div>
                                            <div className="rounded-lg bg-sky-50 p-2"><strong className="block text-lg text-sky-700">{department.awaiting_department_approval}</strong><span className="text-sky-800">Approval</span></div>
                                        </div>
                                        {department.attention_tasks?.length > 0 && (
                                            <div className="mt-3 border-t border-beige pt-3">
                                                <p className="mb-2 text-xs font-semibold text-slate-600">Needs attention</p>
                                                <ul className="space-y-2">
                                                    {department.attention_tasks.slice(0, 4).map((task) => (
                                                        <li key={task.task_id} className="flex items-start justify-between gap-3 text-xs">
                                                            <span className="min-w-0 text-slate-700">#{task.task_id} · {task.title}</span>
                                                            <span className={`shrink-0 rounded-full px-2 py-0.5 font-semibold ${task.attention_reason === "overdue" ? "bg-red-100 text-red-800" : "bg-amber-100 text-amber-800"}`}>{statusLabel(task.attention_reason)}</span>
                                                        </li>
                                                    ))}
                                                </ul>
                                            </div>
                                        )}
                                    </article>
                                ))}
                            </div>
                        </section>
                    )}

                    <section className="space-y-4">
                        <div>
                            <h2 className="text-lg font-bold text-slate-900">AI impact recommendations</h2>
                            <p className="mt-1 text-sm text-slate-500">Only evidence-validated recommendations are shown. Human review and primary routing remain mandatory before task creation.</p>
                        </div>
                        {recommendations.length === 0 ? (
                            <Card><EmptyState icon={Network} title="No multi-department recommendations" message="Validated recommendations will appear here when a grievance affects more than one active department." /></Card>
                        ) : recommendations.map((recommendation) => (
                            <RecommendationCard
                                key={recommendation.grievance_id}
                                recommendation={recommendation}
                                selected={selected[recommendation.grievance_id] || []}
                                setSelected={setSelected}
                                confirmedDependencies={confirmedDependencies}
                                setConfirmedDependencies={setConfirmedDependencies}
                                deadline={deadlines[recommendation.grievance_id] || defaultDeadline(recommendation)}
                                setDeadline={setDeadlines}
                                busy={busyId === recommendation.grievance_id}
                                onCreate={createApprovedTasks}
                            />
                        ))}
                    </section>

                    <section className="space-y-4">
                        <div className="flex flex-wrap items-end justify-between gap-3">
                            <div>
                                <h2 className="text-lg font-bold text-slate-900">All departmental tasks</h2>
                                <p className="mt-1 text-sm text-slate-500">Live operational view of tasks, owners, prerequisites and deadlines.</p>
                            </div>
                            <div className="flex flex-wrap gap-1 rounded-xl border border-beige bg-white p-1">
                                {FILTERS.map((item) => (
                                    <button
                                        key={item.key}
                                        type="button"
                                        onClick={() => setFilter(item.key)}
                                        className={`rounded-lg px-3 py-2 text-xs font-semibold transition ${filter === item.key ? "bg-sage text-white" : "text-slate-600 hover:bg-cream"}`}
                                    >{item.label}</button>
                                ))}
                            </div>
                        </div>
                        {visibleTasks.length === 0 ? (
                            <Card><EmptyState icon={Network} title="No departmental tasks in this view" message="Approved and created tasks will be listed here." /></Card>
                        ) : (
                            <div className="space-y-3">
                                {visibleTasks.map((task) => (
                                    <article key={task.id} className="rounded-2xl border border-beige bg-white p-4 shadow-sm sm:p-5">
                                        <div className="flex flex-wrap items-start justify-between gap-3">
                                            <div className="min-w-0">
                                                <p className="text-xs font-bold text-sage">Task #{task.id} · Grievance #{task.grievance_id}</p>
                                                <h3 className="mt-1 font-semibold text-slate-900">{task.title}</h3>
                                                <p className="mt-1 text-xs text-slate-500">{task.department_name || `Department #${task.department_id}`} · {task.assigned_officer_name || "Unassigned"}</p>
                                            </div>
                                            <div className="flex flex-wrap items-center gap-2">
                                                <PriorityBadge priority={task.priority} />
                                                <span className={`rounded-full px-2.5 py-1 text-xs font-semibold capitalize ${TASK_STATUS[task.status] || TASK_STATUS.cancelled}`}>{statusLabel(task.status)}</span>
                                            </div>
                                        </div>
                                        {task.description && <p className="mt-3 whitespace-pre-wrap text-sm leading-6 text-slate-600">{task.description}</p>}
                                        <div className="mt-3 flex flex-wrap gap-x-5 gap-y-2 text-xs text-slate-500">
                                            <span>Deadline: {task.deadline ? new Date(task.deadline).toLocaleString() : "—"}</span>
                                            <span>Progress updates: {task.progress_revision}</span>
                                            {task.is_transfer_locked && <span className="inline-flex items-center gap-1 font-semibold text-red-700"><ShieldAlert size={13} /> Transfer locked</span>}
                                        </div>
                                        {task.dependencies?.length > 0 && (
                                            <div className="mt-3 rounded-lg bg-amber-50/70 px-3 py-2 text-xs text-amber-900">
                                                Waiting for: {task.dependencies.map((dependency) => `#${dependency.task_id} ${dependency.title} (${statusLabel(dependency.status)})`).join(" · ")}
                                            </div>
                                        )}
                                    </article>
                                ))}
                            </div>
                        )}
                    </section>

                    <section className="space-y-4">
                        <div>
                            <h2 className="text-lg font-bold text-slate-900">Ownership escalations</h2>
                            <p className="mt-1 text-sm text-slate-500">A senior decision is required when a task returns to a previous department without meaningful progress.</p>
                        </div>
                        {escalations.length === 0 ? (
                            <Card><EmptyState icon={CheckCircle2} title="No open ownership escalations" message="When a hand-off loop is detected, it will appear here for a system administrator's decision." /></Card>
                        ) : (
                            <div className="space-y-3">
                                {escalations.map((escalation) => (
                                    <article key={escalation.id} className="rounded-2xl border border-amber-200 bg-white p-5 shadow-sm">
                                        <div className="flex flex-wrap items-start justify-between gap-3">
                                            <div>
                                                <p className="text-xs font-bold uppercase tracking-wide text-amber-800">Escalation #{escalation.id} · Task #{escalation.task_id}</p>
                                                <h3 className="mt-1 font-semibold text-slate-900">{escalation.task?.title || "Department task ownership"}</h3>
                                            </div>
                                            <span className="rounded-full bg-amber-100 px-2.5 py-1 text-xs font-semibold text-amber-900">{statusLabel(escalation.escalation_type)}</span>
                                        </div>
                                        <p className="mt-3 text-sm leading-6 text-slate-600">{escalation.reason}</p>
                                        <div className="mt-3 rounded-lg bg-slate-50 p-3 text-xs text-slate-600">
                                            Transfer history: {(escalation.transfer_path || []).map((item) => `Dept #${item.from_department_id} → #${item.to_department_id}`).join(" · ") || "Not available"}
                                        </div>
                                        <div className="mt-4 grid gap-3 md:grid-cols-[minmax(0,1fr)_minmax(0,2fr)_auto]">
                                            <select
                                                value={decisionDepartments[escalation.id] || ""}
                                                onChange={(event) => setDecisionDepartments((current) => ({ ...current, [escalation.id]: event.target.value }))}
                                                className="rounded-lg border border-beige bg-white px-3 py-2 text-sm"
                                                aria-label="Final owning department"
                                            >
                                                <option value="">Choose final department</option>
                                                {departments.map((department) => <option key={department.id} value={department.id}>{department.name}</option>)}
                                            </select>
                                            <input
                                                value={decisionReasons[escalation.id] || ""}
                                                onChange={(event) => setDecisionReasons((current) => ({ ...current, [escalation.id]: event.target.value }))}
                                                placeholder="Explain why this department should own the remaining work (min. 10 characters)"
                                                className="rounded-lg border border-beige bg-white px-3 py-2 text-sm"
                                            />
                                            <Button
                                                size="sm"
                                                icon={CheckCircle2}
                                                loading={busyId === `escalation-${escalation.id}`}
                                                disabled={busyId !== null}
                                                onClick={() => resolveEscalation(escalation)}
                                            >Record decision</Button>
                                        </div>
                                    </article>
                                ))}
                            </div>
                        )}
                    </section>
                </>
            )}
        </div>
    );
}

export default DepartmentCoordination;
