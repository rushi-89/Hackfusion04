import { useCallback, useEffect, useMemo, useState } from "react";
import { AlertCircle, ClipboardList, RefreshCw, Users, UserCheck, Clock3, CheckCircle2 } from "lucide-react";
import api from "../../services/api";
import Button from "../../components/common/Button";
import Card from "../../components/common/Card";
import Notice from "../../components/common/Notice";
import { LoadingState } from "../../components/common/Loading";
import { EmptyState, ErrorState } from "../../components/common/States";
import { PriorityBadge, StatusBadge } from "../../components/common/StatusBadge";
import { getCategories } from "../../services/categoryService";
import { getErrorMessage } from "../../utils/errors";
import { formatGrievanceId } from "../../utils/format";


function DepartmentAdminDashboard() {
    const [grievances, setGrievances] = useState([]);
    const [officers, setOfficers] = useState([]);
    const [categories, setCategories] = useState([]);
    const [selectedOfficer, setSelectedOfficer] = useState({});
    const [loading, setLoading] = useState(true);
    const [assigningId, setAssigningId] = useState(null);
    const [error, setError] = useState("");
    const [success, setSuccess] = useState("");

    const reload = useCallback(async () => {
        setLoading(true);
        setError("");
        try {
            const [grievanceResponse, officerResponse, categoryRows] = await Promise.all([
                api.get("/api/grievances/"),
                api.get("/api/workflow/officers"),
                getCategories(),
            ]);
            setGrievances(grievanceResponse.data);
            setOfficers(officerResponse.data);
            setCategories(categoryRows);
            setSelectedOfficer((current) => {
                const next = { ...current };
                const firstAvailable = officerResponse.data.find((officer) => officer.eligible_for_assignment);
                for (const grievance of grievanceResponse.data) {
                    if (!next[grievance.id] && firstAvailable) {
                        next[grievance.id] = String(firstAvailable.user_id);
                    }
                }
                return next;
            });
        } catch (err) {
            setError(getErrorMessage(err));
        } finally {
            setLoading(false);
        }
    }, []);

    useEffect(() => {
        reload();
        const interval = window.setInterval(reload, 20000);
        return () => window.clearInterval(interval);
    }, [reload]);

    const categoryMap = useMemo(
        () => Object.fromEntries(categories.map((category) => [category.category_code, category])),
        [categories]
    );
    const officerMap = useMemo(
        () => Object.fromEntries(officers.map((officer) => [officer.user_id, officer])),
        [officers]
    );
    const pending = grievances.filter((item) => item.status === "submitted");
    const assigned = grievances.filter((item) => item.status === "assigned");
    const active = grievances.filter((item) => item.status === "in_progress");
    const awaitingDepartment = grievances.filter((item) => item.status === "awaiting_department");
    const awaitingCitizen = grievances.filter((item) => item.status === "awaiting_citizen");
    const availableOfficers = officers.filter((item) => item.eligible_for_assignment);

    const assign = async (grievance) => {
        const officerId = Number(selectedOfficer[grievance.id]);
        if (!officerId) return;
        setAssigningId(grievance.id);
        setError("");
        setSuccess("");
        try {
            await api.post(`/api/workflow/grievances/${grievance.id}/assign`, {
                officer_id: officerId,
            });
            const officer = officerMap[officerId];
            setSuccess(`${formatGrievanceId(grievance.id)} assigned to ${officer?.full_name || "the selected officer"}.`);
            await reload();
        } catch (err) {
            setError(getErrorMessage(err));
        } finally {
            setAssigningId(null);
        }
    };

    const renderQueueCard = (grievance) => {
        const category = categoryMap[grievance.category_code];
        const assignedOfficer = officerMap[grievance.assigned_officer_id];
        const canAssign = ["submitted", "assigned"].includes(grievance.status);
        return (
            <article key={grievance.id} className="rounded-2xl border border-beige bg-white p-5 shadow-sm">
                <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="min-w-0">
                        <p className="text-xs font-semibold text-sage">{formatGrievanceId(grievance.id)} · {category?.category || grievance.category_code}</p>
                        <h3 className="mt-1 text-base font-semibold text-slate-800">{grievance.title}</h3>
                    </div>
                    <div className="flex gap-2">
                        <PriorityBadge priority={grievance.priority} />
                        <StatusBadge status={grievance.status} />
                    </div>
                </div>
                <p className="mt-3 whitespace-pre-wrap text-sm leading-6 text-slate-600">{grievance.description}</p>
                <div className="mt-4 grid gap-2 text-xs text-slate-500 sm:grid-cols-2">
                    <p><span className="font-semibold text-slate-700">Subcategory:</span> {category?.subcategory || "—"}</p>
                    <p><span className="font-semibold text-slate-700">Location:</span> {grievance.location || "—"}</p>
                    <p><span className="font-semibold text-slate-700">Submitted:</span> {grievance.created_at ? new Date(grievance.created_at).toLocaleString() : "—"}</p>
                    <p><span className="font-semibold text-slate-700">Officer:</span> {assignedOfficer?.full_name || (grievance.assigned_officer_id ? `Officer #${grievance.assigned_officer_id}` : "Not assigned")}</p>
                </div>

                {grievance.is_sensitive && (
                    <Notice tone="warn" className="mt-4">
                        Sensitive grievance — the category policy requires human handling and identity protection.
                    </Notice>
                )}

                {canAssign && (
                    <div className="mt-5 flex flex-col gap-3 border-t border-beige pt-4 sm:flex-row sm:items-end">
                        <div className="flex-1">
                            <label className="mb-2 block text-xs font-semibold text-slate-700">
                                Assign to an available officer (lowest active workload first)
                            </label>
                            <select
                                value={selectedOfficer[grievance.id] || ""}
                                onChange={(event) => setSelectedOfficer((current) => ({ ...current, [grievance.id]: event.target.value }))}
                                className="w-full rounded-xl border border-beige bg-white px-3 py-3 text-sm outline-none focus:border-sage"
                                disabled={availableOfficers.length === 0}
                            >
                                <option value="">Select available officer</option>
                                {availableOfficers.map((officer) => (
                                    <option key={officer.user_id} value={officer.user_id}>
                                        {officer.full_name} · {officer.active_task_count} active task(s)
                                    </option>
                                ))}
                            </select>
                        </div>
                        <Button
                            icon={UserCheck}
                            onClick={() => assign(grievance)}
                            loading={assigningId === grievance.id}
                            disabled={!selectedOfficer[grievance.id] || availableOfficers.length === 0}
                        >
                            {grievance.status === "assigned" ? "Reassign" : "Assign officer"}
                        </Button>
                    </div>
                )}
                {!canAssign && assignedOfficer && (
                    <p className="mt-4 rounded-xl bg-cream px-4 py-3 text-sm text-slate-700">
                        Assigned to <strong>{assignedOfficer.full_name}</strong>. Active workload: {assignedOfficer.active_task_count} task(s).
                    </p>
                )}
                {grievance.status === "awaiting_department" && (
                    <div className="mt-4 rounded-xl border border-amber-200 bg-amber-50 p-4">
                        <p className="text-sm font-semibold text-slate-800">Officer completion evidence submitted</p>
                        <p className="mt-1 text-xs text-slate-600">Open Resolution Approvals from the sidebar to review the completion details and any attached photos.</p>
                        <Button className="mt-3" to={"/department-admin/grievances/" + grievance.id}>
                            Open grievance details
                        </Button>
                    </div>
                )}
            </article>
        );
    };

    return (
        <div className="space-y-6">
            <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                    <p className="text-sm font-medium text-sage">Department workspace</p>
                    <h1 className="mt-1 text-2xl font-bold text-slate-800">Department Admin Dashboard</h1>
                    <p className="mt-2 text-sm text-slate-500">Review incoming grievances, monitor officer workload, and approve completed work before citizen confirmation.</p>
                </div>
                <Button variant="secondary" icon={RefreshCw} onClick={reload} loading={loading}>Refresh queue</Button>
            </div>

            {error && <ErrorState message={error} onRetry={reload} />}
            {success && <Notice tone="success">{success}</Notice>}

            {loading ? <LoadingState message="Loading your department queue…" /> : (
                <>
                    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
                        <Card><div className="flex items-center gap-3"><ClipboardList className="text-sage"/><div><p className="text-xs text-slate-500">New submissions</p><p className="text-2xl font-bold">{pending.length}</p></div></div></Card>
                        <Card><div className="flex items-center gap-3"><UserCheck className="text-sage"/><div><p className="text-xs text-slate-500">Assigned</p><p className="text-2xl font-bold">{assigned.length}</p></div></div></Card>
                        <Card><div className="flex items-center gap-3"><Clock3 className="text-sage"/><div><p className="text-xs text-slate-500">Work in progress</p><p className="text-2xl font-bold">{active.length}</p></div></div></Card>
                        <Card><div className="flex items-center gap-3"><Users className="text-sage"/><div><p className="text-xs text-slate-500">Available officers</p><p className="text-2xl font-bold">{availableOfficers.length} / {officers.length}</p></div></div></Card>
                        <Card>
                            <div className="flex items-center justify-between gap-3">
                                <div className="flex items-center gap-3">
                                    <CheckCircle2 className="shrink-0 text-sage"/>
                                    <div><p className="text-xs text-slate-500">Pending approvals</p><p className="text-2xl font-bold">{awaitingDepartment.length}</p></div>
                                </div>
                                <Button size="sm" to="/department-admin/approvals">Review</Button>
                            </div>
                        </Card>
                    </div>

                    <Card title="Officer availability and workload" subtitle="Available officers are ordered by the number of active tasks, lowest first.">
                        {officers.length === 0 ? (
                            <EmptyState icon={Users} title="No officers in this department" message="Ask the System Admin to invite officers and assign them to this department." />
                        ) : (
                            <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
                                {officers.map((officer) => (
                                    <div key={officer.user_id} className="rounded-xl border border-beige p-4">
                                        <div className="flex items-start justify-between gap-2">
                                            <p className="font-semibold text-slate-800">{officer.full_name}</p>
                                            <span className={`rounded-full px-2 py-1 text-[11px] font-semibold ${officer.eligible_for_assignment ? "bg-green-50 text-green-700" : "bg-amber-50 text-amber-700"}`}>
                                                {officer.availability_status.replace("_", " ")}
                                            </span>
                                        </div>
                                        <p className="mt-1 text-xs text-slate-500">{officer.designation || "Grievance Officer"}</p>
                                        <p className="mt-3 text-sm"><strong>{officer.active_task_count}</strong> active task(s)</p>
                                    </div>
                                ))}
                            </div>
                        )}
                    </Card>

                    <div className="space-y-4">
                        <div>
                            <h2 className="text-lg font-semibold text-slate-800">Incoming department queue</h2>
                            <p className="text-sm text-slate-500">New grievances appear here as soon as citizens submit them.</p>
                        </div>
                        {pending.length === 0 && assigned.length === 0 ? (
                            <EmptyState icon={AlertCircle} title="No grievances waiting for assignment" message="New grievances selected for your department will appear here." />
                        ) : (
                            [...pending, ...assigned].map(renderQueueCard)
                        )}
                    </div>

                    {active.length > 0 && (
                        <Card title="Work in progress">
                            <div className="space-y-3">{active.map(renderQueueCard)}</div>
                        </Card>
                    )}
                    {awaitingDepartment.length > 0 && (
                        <Card title="Department approval required" subtitle="Use the Resolution Approvals page to review completion evidence before citizen confirmation.">
                            <div className="space-y-3">{awaitingDepartment.map(renderQueueCard)}</div>
                        </Card>
                    )}
                    {awaitingCitizen.length > 0 && (
                        <Card title="Waiting for citizen confirmation" subtitle="The department approved the officer's completion; citizens have been notified to confirm.">
                            <div className="space-y-3">{awaitingCitizen.map(renderQueueCard)}</div>
                        </Card>
                    )}
                </>
            )}
        </div>
    );
}

export default DepartmentAdminDashboard;
