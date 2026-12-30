import { useCallback, useEffect, useMemo, useState } from "react";
import {
    AlertTriangle, ArrowRightLeft, CheckCircle2, ClipboardList,
    Clock3, RefreshCw, ShieldAlert, UserCheck,
} from "lucide-react";
import { useAuth } from "../../context/AuthContext";
import api from "../../services/api";
import PageHeader from "../../components/common/PageHeader";
import Button from "../../components/common/Button";
import Notice from "../../components/common/Notice";
import Card from "../../components/common/Card";
import { EmptyState, ErrorState } from "../../components/common/States";
import { LoadingState } from "../../components/common/Loading";
import { PriorityBadge } from "../../components/common/StatusBadge";
import { getErrorMessage } from "../../utils/errors";

const FILTERS = [
    { key: "all", label: "All" },
    { key: "blocked", label: "Blocked" },
    { key: "ready", label: "Ready" },
    { key: "in_progress", label: "In progress" },
    { key: "awaiting_department", label: "Awaiting approval" },
    { key: "rework_required", label: "Rework required" },
    { key: "completed", label: "Completed" },
];

const TASK_STATUS = {
    blocked: "bg-amber-50 text-amber-800",
    ready: "bg-blue-50 text-blue-800",
    in_progress: "bg-sky-50 text-sky-800",
    awaiting_department: "bg-violet-50 text-violet-800",
    rework_required: "bg-amber-50 text-amber-800",
    completed: "bg-emerald-50 text-emerald-800",
    cancelled: "bg-slate-100 text-slate-600",
};

function statusLabel(value) {
    return String(value || "unknown").replaceAll("_", " ");
}

function DepartmentTaskCard({
    task,
    role,
    officers,
    departments,
    busy,
    onAssign,
    onTransfer,
    onProgress,
    onComplete,
    onApprove,
    onRequestRework,
    reviewNote,
    setReviewNote,
    assignedOfficer,
    setAssignedOfficer,
    transferDepartment,
    setTransferDepartment,
    transferReason,
    setTransferReason,
    progressNote,
    setProgressNote,
    completionNote,
    setCompletionNote,
}) {
    const isDepartmentAdmin = role === "department_admin";
    const isOfficer = role === "officer";
    const canWork = isOfficer && !task.is_transfer_locked && ["ready", "in_progress", "rework_required"].includes(task.status);
    const canManage = isDepartmentAdmin && !task.is_transfer_locked && ["ready", "in_progress", "rework_required"].includes(task.status);
    const awaitingDepartmentReview = isDepartmentAdmin && task.status === "awaiting_department";

    return (
        <article className="rounded-2xl border border-beige bg-white p-5 shadow-sm">
            <div className="flex flex-wrap items-start justify-between gap-3">
                <div className="min-w-0">
                    <p className="text-xs font-bold text-sage">Task #{task.id} · Grievance #{task.grievance_id}</p>
                    <h3 className="mt-1 text-base font-semibold text-slate-900">{task.title}</h3>
                    <p className="mt-1 text-xs text-slate-500">
                        {task.department_name || `Department #${task.department_id}`}
                        {task.assigned_officer_name ? ` · ${task.assigned_officer_name}` : " · Not assigned"}
                    </p>
                </div>
                <div className="flex flex-wrap items-center gap-2">
                    <PriorityBadge priority={task.priority} />
                    <span className={`rounded-full px-2.5 py-1 text-xs font-semibold capitalize ${TASK_STATUS[task.status] || TASK_STATUS.cancelled}`}>
                        {statusLabel(task.status)}
                    </span>
                </div>
            </div>

            {task.description && <p className="mt-3 whitespace-pre-wrap text-sm leading-6 text-slate-600">{task.description}</p>}

            <div className="mt-3 flex flex-wrap gap-x-5 gap-y-2 text-xs text-slate-500">
                <span>Deadline: {task.deadline ? new Date(task.deadline).toLocaleString() : "—"}</span>
                <span>Progress records: {task.progress_revision}</span>
                <span>{task.required_for_closure ? "Required for grievance closure" : "Supporting task"}</span>
                {task.is_transfer_locked && <span className="inline-flex items-center gap-1 font-semibold text-red-700"><ShieldAlert size={13} /> Transfer locked for senior review</span>}
            </div>

            {task.dependencies?.length > 0 && (
                <div className="mt-3 rounded-xl border border-amber-100 bg-amber-50/60 p-3">
                    <p className="text-xs font-semibold text-amber-900">Prerequisites</p>
                    <div className="mt-2 flex flex-wrap gap-2">
                        {task.dependencies.map((dependency) => (
                            <span key={dependency.task_id} className="rounded-lg border border-amber-100 bg-white px-2.5 py-1.5 text-xs text-slate-700">
                                #{dependency.task_id} · {dependency.title} · <strong className="capitalize">{statusLabel(dependency.status)}</strong>
                            </span>
                        ))}
                    </div>
                    {task.status === "blocked" && <p className="mt-2 text-xs text-amber-800">This task becomes available after all prerequisites are completed.</p>}
                </div>
            )}

            {task.is_transfer_locked && task.transfer_locked_reason && (
                <Notice tone="warn" className="mt-3">{task.transfer_locked_reason}</Notice>
            )}

            {isOfficer && task.department_review_note && ["rework_required", "in_progress"].includes(task.status) && (
                <Notice tone="warn" title="Department requested rework" className="mt-3">
                    {task.department_review_note}
                </Notice>
            )}

            {isDepartmentAdmin && task.status === "awaiting_department" && (
                <Notice tone="warn" title="Completion submitted for approval" className="mt-3">
                    The assigned officer has submitted this task. Review the completion summary and evidence before approving it or requesting rework.
                </Notice>
            )}

            {awaitingDepartmentReview && (
                <section className="mt-4 space-y-3 rounded-xl border border-violet-100 bg-violet-50/50 p-4">
                    <div>
                        <h4 className="text-sm font-semibold text-slate-900">Department completion review</h4>
                        <p className="mt-1 text-xs text-slate-500">
                            Submitted {task.completion_submitted_at ? new Date(task.completion_submitted_at).toLocaleString() : "recently"}
                            {task.assigned_officer_name ? " by " + task.assigned_officer_name : ""}.
                        </p>
                    </div>
                    <div className="rounded-lg border border-violet-100 bg-white p-3">
                        <p className="text-xs font-semibold text-slate-700">Officer completion summary</p>
                        <p className="mt-1 whitespace-pre-wrap text-sm leading-6 text-slate-700">{task.completion_note || "No completion summary was provided."}</p>
                        {task.completion_evidence?.length > 0 && (
                            <p className="mt-2 text-xs text-slate-500">{task.completion_evidence.length} evidence item(s) attached.</p>
                        )}
                    </div>
                    <label className="block text-sm font-medium text-slate-800">
                        Review note
                        <textarea
                            value={reviewNote || ""}
                            onChange={(event) => setReviewNote(task.id, event.target.value)}
                            rows={3}
                            maxLength={2000}
                            placeholder="Optional approval note; required rework reason (minimum 10 characters)."
                            className="mt-2 w-full rounded-lg border border-beige bg-white px-3 py-2 text-sm font-normal"
                        />
                    </label>
                    <div className="flex flex-wrap gap-2">
                        <Button size="sm" icon={CheckCircle2} disabled={busy} loading={busy} onClick={() => onApprove(task)}>
                            Approve completion
                        </Button>
                        <Button
                            size="sm"
                            variant="secondary"
                            disabled={(reviewNote || "").trim().length < 10 || busy}
                            loading={busy}
                            onClick={() => onRequestRework(task)}
                        >
                            Request rework
                        </Button>
                    </div>
                </section>
            )}

            {isDepartmentAdmin && (
                <div className="mt-4 grid gap-4 border-t border-beige pt-4 lg:grid-cols-2">
                    <div className="space-y-2">
                        <div className="flex items-center gap-2 text-sm font-semibold text-slate-800">
                            <UserCheck size={16} className="text-sage" /> Assign officer
                        </div>
                        <div className="flex flex-wrap gap-2">
                            <select
                                value={assignedOfficer || task.assigned_officer_id || ""}
                                disabled={!canManage || busy}
                                onChange={(event) => setAssignedOfficer(task.id, event.target.value)}
                                className="min-w-0 flex-1 rounded-lg border border-beige bg-white px-3 py-2 text-sm"
                                aria-label={`Officer for task ${task.id}`}
                            >
                                <option value="">Choose available officer</option>
                                {officers.filter((officer) => officer.eligible_for_assignment || officer.user_id === task.assigned_officer_id).map((officer) => (
                                    <option key={officer.user_id} value={officer.user_id}>
                                        {officer.full_name} · {officer.availability_status}
                                    </option>
                                ))}
                            </select>
                            <Button
                                size="sm"
                                variant="secondary"
                                disabled={!canManage || !Number(assignedOfficer || task.assigned_officer_id) || busy}
                                loading={busy}
                                onClick={() => onAssign(task)}
                            >Assign</Button>
                        </div>
                    </div>

                    <div className="space-y-2">
                        <div className="flex items-center gap-2 text-sm font-semibold text-slate-800">
                            <ArrowRightLeft size={16} className="text-sage" /> Transfer this task only
                        </div>
                        <select
                            value={transferDepartment || ""}
                            disabled={!canManage || busy}
                            onChange={(event) => setTransferDepartment(task.id, event.target.value)}
                            className="w-full rounded-lg border border-beige bg-white px-3 py-2 text-sm"
                            aria-label={`Transfer destination for task ${task.id}`}
                        >
                            <option value="">Choose destination department</option>
                            {departments.filter((department) => department.id !== task.department_id).map((department) => (
                                <option key={department.id} value={department.id}>{department.name}</option>
                            ))}
                        </select>
                        <input
                            value={transferReason || ""}
                            disabled={!canManage || busy}
                            onChange={(event) => setTransferReason(task.id, event.target.value)}
                            placeholder="Transfer reason (minimum 10 characters)"
                            className="w-full rounded-lg border border-beige bg-white px-3 py-2 text-sm"
                        />
                        <Button
                            size="sm"
                            variant="secondary"
                            icon={ArrowRightLeft}
                            disabled={!canManage || !Number(transferDepartment) || (transferReason || "").trim().length < 10 || busy}
                            loading={busy}
                            onClick={() => onTransfer(task)}
                        >Transfer task</Button>
                    </div>
                </div>
            )}

            {canWork && (
                <div className="mt-4 grid gap-4 border-t border-beige pt-4 lg:grid-cols-2">
                    <div className="space-y-2">
                        <label className="block text-sm font-semibold text-slate-800">
                            Record work progress
                            <textarea
                                value={progressNote || ""}
                                onChange={(event) => setProgressNote(task.id, event.target.value)}
                                rows={3}
                                maxLength={5000}
                                placeholder="Describe the inspection, action taken or current work (minimum 5 characters)."
                                className="mt-2 w-full rounded-lg border border-beige bg-white px-3 py-2 text-sm font-normal"
                            />
                        </label>
                        <Button
                            size="sm"
                            icon={Clock3}
                            variant="secondary"
                            disabled={(progressNote || "").trim().length < 5 || busy}
                            loading={busy}
                            onClick={() => onProgress(task)}
                        >Save progress</Button>
                    </div>

                    <div className="space-y-2">
                        <label className="block text-sm font-semibold text-slate-800">
                            Completion summary
                            <textarea
                                value={completionNote || ""}
                                onChange={(event) => setCompletionNote(task.id, event.target.value)}
                                rows={3}
                                maxLength={5000}
                                placeholder="Describe what was completed and verified (minimum 10 characters)."
                                className="mt-2 w-full rounded-lg border border-beige bg-white px-3 py-2 text-sm font-normal"
                            />
                        </label>
                        <Button
                            size="sm"
                            icon={CheckCircle2}
                            disabled={task.status !== "in_progress" || (completionNote || "").trim().length < 10 || busy}
                            loading={busy}
                            onClick={() => onComplete(task)}
                        >{task.status === "rework_required" ? "Resubmit for approval" : "Submit for department approval"}</Button>
                        {task.status !== "in_progress" && <p className="text-[11px] text-slate-500">Record progress before submitting completion.</p>}
                    </div>
                </div>
            )}
        </article>
    );
}

function DepartmentTaskWorkspace() {
    const { user } = useAuth();
    const isDepartmentAdmin = user?.role === "department_admin";
    const isSystemAdmin = user?.role === "system_admin";

    const [tasks, setTasks] = useState([]);
    const [officers, setOfficers] = useState([]);
    const [departments, setDepartments] = useState([]);
    const [escalations, setEscalations] = useState([]);
    const [filter, setFilter] = useState("all");
    const [assignedOfficer, setAssignedOfficer] = useState({});
    const [transferDepartment, setTransferDepartment] = useState({});
    const [transferReason, setTransferReason] = useState({});
    const [grievanceTransferId, setGrievanceTransferId] = useState("");
    const [grievanceTransferDepartment, setGrievanceTransferDepartment] = useState("");
    const [grievanceTransferReason, setGrievanceTransferReason] = useState("");
    const [progressNotes, setProgressNotes] = useState({});
    const [completionNotes, setCompletionNotes] = useState({});
    const [reviewNotes, setReviewNotes] = useState({});
    const [loading, setLoading] = useState(true);
    const [busyId, setBusyId] = useState(null);
    const [error, setError] = useState("");
    const [message, setMessage] = useState("");

    const load = useCallback(async () => {
        setLoading(true);
        setError("");
        try {
            const requests = [api.get("/api/coordination/tasks")];
            if (isDepartmentAdmin) {
                requests.push(
                    api.get("/api/workflow/officers"),
                    api.get("/api/departments/"),
                    api.get("/api/coordination/escalations"),
                );
            } else if (isSystemAdmin) {
                requests.push(api.get("/api/departments/"));
            }
            const responses = await Promise.all(requests);
            setTasks(responses[0].data || []);
            if (isDepartmentAdmin) {
                setOfficers(responses[1].data || []);
                setDepartments(responses[2].data || []);
                setEscalations(responses[3].data || []);
            } else if (isSystemAdmin) {
                setDepartments(responses[1].data || []);
            }
        } catch (err) {
            setError(getErrorMessage(err));
        } finally {
            setLoading(false);
        }
    }, [isDepartmentAdmin, isSystemAdmin]);

    useEffect(() => { load(); }, [load]);

    const visibleTasks = useMemo(
        () => filter === "all" ? tasks : tasks.filter((task) => task.status === filter),
        [tasks, filter],
    );

    const updateTaskValue = (setter, taskId, value) => setter((current) => ({ ...current, [taskId]: value }));

    const assign = async (task) => {
        const officerId = Number(assignedOfficer[task.id] || task.assigned_officer_id);
        if (!officerId) return;
        setBusyId(task.id);
        setError("");
        setMessage("");
        try {
            await api.post(`/api/coordination/tasks/${task.id}/assign`, { officer_id: officerId });
            setMessage(`Task #${task.id} assigned successfully.`);
            await load();
        } catch (err) {
            setError(getErrorMessage(err));
        } finally {
            setBusyId(null);
        }
    };

    const transfer = async (task) => {
        const destinationId = Number(transferDepartment[task.id]);
        const reason = (transferReason[task.id] || "").trim();
        if (!destinationId || reason.length < 10) return;
        setBusyId(task.id);
        setError("");
        setMessage("");
        try {
            const response = await api.post(`/api/coordination/tasks/${task.id}/transfer`, {
                to_department_id: destinationId,
                reason,
            });
            setTransferDepartment((current) => ({ ...current, [task.id]: "" }));
            setTransferReason((current) => ({ ...current, [task.id]: "" }));
            setMessage(response.data.handoff_loop_detected
                ? `Task #${task.id} was transferred and locked for senior ownership review.`
                : `Task #${task.id} transferred successfully.`);
            await load();
        } catch (err) {
            setError(getErrorMessage(err));
        } finally {
            setBusyId(null);
        }
    };

    const transferGrievance = async () => {
        const grievanceId = Number(grievanceTransferId);
        const destinationId = Number(grievanceTransferDepartment);
        const reason = grievanceTransferReason.trim();
        if (!grievanceId || !destinationId || reason.length < 10) return;

        setBusyId("grievance-transfer");
        setError("");
        setMessage("");
        try {
            const response = await api.post(
                `/api/coordination/grievances/${grievanceId}/transfer`,
                { to_department_id: destinationId, reason },
            );
            setMessage(response.data.message || `Grievance #${grievanceId} transferred successfully.`);
            setGrievanceTransferId("");
            setGrievanceTransferDepartment("");
            setGrievanceTransferReason("");
            await load();
        } catch (err) {
            setError(getErrorMessage(err));
        } finally {
            setBusyId(null);
        }
    };

    const recordProgress = async (task) => {
        const note = (progressNotes[task.id] || "").trim();
        if (note.length < 5) return;
        setBusyId(task.id);
        setError("");
        setMessage("");
        try {
            await api.post(`/api/coordination/tasks/${task.id}/progress`, { note });
            updateTaskValue(setProgressNotes, task.id, "");
            setMessage(`Progress recorded for task #${task.id}.`);
            await load();
        } catch (err) {
            const message = getErrorMessage(err);
            await load();
            setError(message);
        } finally {
            setBusyId(null);
        }
    };

    const complete = async (task) => {
        const completionNote = (completionNotes[task.id] || "").trim();
        if (completionNote.length < 10) return;
        setBusyId(task.id);
        setError("");
        setMessage("");
        try {
            await api.post(`/api/coordination/tasks/${task.id}/complete`, {
                completion_note: completionNote,
                evidence: [],
            });
            updateTaskValue(setCompletionNotes, task.id, "");
            setMessage(`Task #${task.id} was submitted for department approval. Dependent tasks unlock only after approval.`);
            await load();
        } catch (err) {
            const message = getErrorMessage(err);
            await load();
            setError(message);
        } finally {
            setBusyId(null);
        }
    };

    const approveTask = async (task) => {
        setBusyId(task.id);
        setError("");
        setMessage("");
        try {
            await api.post("/api/coordination/tasks/" + task.id + "/approve", {
                review_note: (reviewNotes[task.id] || "").trim() || null,
            });
            updateTaskValue(setReviewNotes, task.id, "");
            setMessage("Task #" + task.id + " approved. Dependent tasks are released only after approval.");
            await load();
        } catch (err) {
            const message = getErrorMessage(err);
            await load();
            setError(message);
        } finally {
            setBusyId(null);
        }
    };

    const requestRework = async (task) => {
        const reviewNote = (reviewNotes[task.id] || "").trim();
        if (reviewNote.length < 10) return;
        setBusyId(task.id);
        setError("");
        setMessage("");
        try {
            await api.post("/api/coordination/tasks/" + task.id + "/request-rework", {
                review_note: reviewNote,
            });
            updateTaskValue(setReviewNotes, task.id, "");
            setMessage("Rework requested for task #" + task.id + ". The assigned officer has been notified.");
            await load();
        } catch (err) {
            const message = getErrorMessage(err);
            await load();
            setError(message);
        } finally {
            setBusyId(null);
        }
    };

    const heading = isDepartmentAdmin ? "Departmental Tasks" : "My Department Tasks";
    const subtitle = isDepartmentAdmin
        ? "Assign officers, review submitted work, approve completion or request rework, and monitor dependencies."
        : "Record work progress, respond to department feedback, and submit completion evidence for approval.";

    return (
        <div className="space-y-6">
            <PageHeader
                title={heading}
                subtitle={subtitle}
                actions={<Button variant="secondary" icon={RefreshCw} onClick={load} loading={loading}>Refresh</Button>}
            />

            {error && <Notice tone="error">{error}</Notice>}
            {message && <Notice tone="success">{message}</Notice>}

            {isDepartmentAdmin && escalations.length > 0 && (
                <Notice tone="warn" title="Ownership escalations require attention">
                    {escalations.length} open escalation(s) involve your department. The task remains with its current operational owner until a system administrator records the final decision.
                </Notice>
            )}

            {(isDepartmentAdmin || isSystemAdmin) && (
                <Card>
                    <div className="space-y-3">
                        <div>
                            <h2 className="text-base font-bold text-slate-900">Transfer an entire grievance</h2>
                            <p className="mt-1 text-sm text-slate-500">
                                Changes the parent grievance's department owner. Existing linked departmental tasks keep their individual department owners.
                            </p>
                        </div>
                        <div className="grid gap-3 md:grid-cols-3">
                            <label className="block text-xs font-semibold text-slate-700">
                                Grievance ID
                                <input
                                    type="number"
                                    min="1"
                                    value={grievanceTransferId}
                                    onChange={(event) => setGrievanceTransferId(event.target.value)}
                                    placeholder="Enter grievance ID"
                                    className="mt-1 w-full rounded-lg border border-beige bg-white px-3 py-2 text-sm font-normal"
                                />
                            </label>
                            <label className="block text-xs font-semibold text-slate-700">
                                Destination department
                                <select
                                    value={grievanceTransferDepartment}
                                    onChange={(event) => setGrievanceTransferDepartment(event.target.value)}
                                    className="mt-1 w-full rounded-lg border border-beige bg-white px-3 py-2 text-sm font-normal"
                                >
                                    <option value="">Choose destination department</option>
                                    {departments.map((department) => (
                                        <option key={department.id} value={department.id}>{department.name}</option>
                                    ))}
                                </select>
                            </label>
                            <label className="block text-xs font-semibold text-slate-700">
                                Transfer reason
                                <input
                                    value={grievanceTransferReason}
                                    onChange={(event) => setGrievanceTransferReason(event.target.value)}
                                    maxLength={2000}
                                    placeholder="Reason (minimum 10 characters)"
                                    className="mt-1 w-full rounded-lg border border-beige bg-white px-3 py-2 text-sm font-normal"
                                />
                            </label>
                        </div>
                        <Button
                            size="sm"
                            icon={ArrowRightLeft}
                            disabled={!Number(grievanceTransferId) || !Number(grievanceTransferDepartment) || grievanceTransferReason.trim().length < 10 || busyId === "grievance-transfer"}
                            loading={busyId === "grievance-transfer"}
                            onClick={transferGrievance}
                        >
                            Transfer entire grievance
                        </Button>
                    </div>
                </Card>
            )}

            {loading && !tasks.length ? (
                <LoadingState message="Loading departmental tasks…" />
            ) : error && !tasks.length ? (
                <ErrorState message={error} onRetry={load} />
            ) : (
                <>
                    <div className="flex flex-wrap items-center justify-between gap-3">
                        <div>
                            <h2 className="text-lg font-bold text-slate-900">Work queue</h2>
                            <p className="mt-1 text-sm text-slate-500">{tasks.length} task(s) are visible to your account.</p>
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
                        <Card><EmptyState icon={ClipboardList} title="No departmental tasks in this view" message="When work is assigned to your department or to you, it will appear here." /></Card>
                    ) : (
                        <div className="space-y-4">
                            {visibleTasks.map((task) => (
                                <DepartmentTaskCard
                                    key={task.id}
                                    task={task}
                                    role={user.role}
                                    officers={officers}
                                    departments={departments}
                                    busy={busyId === task.id}
                                    onAssign={assign}
                                    onTransfer={transfer}
                                    onProgress={recordProgress}
                                    onComplete={complete}
                                    onApprove={approveTask}
                                    onRequestRework={requestRework}
                                    reviewNote={reviewNotes[task.id]}
                                    setReviewNote={(id, value) => updateTaskValue(setReviewNotes, id, value)}
                                    assignedOfficer={assignedOfficer[task.id]}
                                    setAssignedOfficer={(id, value) => updateTaskValue(setAssignedOfficer, id, value)}
                                    transferDepartment={transferDepartment[task.id]}
                                    setTransferDepartment={(id, value) => updateTaskValue(setTransferDepartment, id, value)}
                                    transferReason={transferReason[task.id]}
                                    setTransferReason={(id, value) => updateTaskValue(setTransferReason, id, value)}
                                    progressNote={progressNotes[task.id]}
                                    setProgressNote={(id, value) => updateTaskValue(setProgressNotes, id, value)}
                                    completionNote={completionNotes[task.id]}
                                    setCompletionNote={(id, value) => updateTaskValue(setCompletionNotes, id, value)}
                                />
                            ))}
                        </div>
                    )}

                    {isDepartmentAdmin && escalations.length > 0 && (
                        <section className="space-y-3">
                            <div>
                                <h2 className="text-lg font-bold text-slate-900">Ownership escalations</h2>
                                <p className="mt-1 text-sm text-slate-500">These are visible for awareness. Final ownership decisions are restricted to the system administrator.</p>
                            </div>
                            {escalations.map((item) => (
                                <article key={item.id} className="rounded-xl border border-amber-200 bg-white p-4">
                                    <div className="flex items-start gap-3">
                                        <AlertTriangle size={18} className="mt-0.5 text-amber-700" />
                                        <div>
                                            <p className="text-sm font-semibold text-slate-900">Task #{item.task_id} · {statusLabel(item.escalation_type)}</p>
                                            <p className="mt-1 text-sm leading-6 text-slate-600">{item.reason}</p>
                                        </div>
                                    </div>
                                </article>
                            ))}
                        </section>
                    )}
                </>
            )}
        </div>
    );
}

export default DepartmentTaskWorkspace;
