import { useMemo } from "react";
import { Link } from "react-router-dom";
import { ClipboardList, Clock, Flame, Timer, History } from "lucide-react";
import Card from "../../components/common/Card";
import Button from "../../components/common/Button";
import Notice from "../../components/common/Notice";
import { LoadingState } from "../../components/common/Loading";
import { EmptyState, ErrorState } from "../../components/common/States";
import { PriorityBadge, StatusBadge } from "../../components/common/StatusBadge";
import StatCard from "../../components/dashboard/StatCard";
import OfficerAvailabilityCard from "../../components/dashboard/OfficerAvailabilityCard";
import useOfficerQueue from "../../hooks/useOfficerQueue";
import { useAuth } from "../../context/AuthContext";
import { getSlaInfo } from "../../utils/sla";
import { getStatusMeta, normalizePriority } from "../../utils/status";
import { formatGrievanceId } from "../../utils/format";

function OfficerDashboard() {
    const { user } = useAuth();
    const { queue, loading, error, reload } = useOfficerQueue();

    const open = useMemo(
        () => queue.filter((g) => ["pending", "in_progress"].includes(getStatusMeta(g.status).group)),
        [queue]
    );
    const pending = useMemo(() => queue.filter((g) => getStatusMeta(g.status).group === "pending"), [queue]);
    const highPriority = useMemo(() => open.filter((g) => normalizePriority(g.priority) === "high"), [open]);
    const slaRows = useMemo(() => open.map((g) => ({ g, sla: getSlaInfo(g) })), [open]);
    const slaTracked = slaRows.some((row) => row.sla.available);
    const slaWarnings = slaRows.filter((row) => row.sla.available && ["breached", "at_risk"].includes(row.sla.state));

    return (
        <div className="space-y-6">
            <div>
                <h1 className="text-2xl font-bold">Welcome, {user.fullName}</h1>
                <p className="mt-1 text-sm text-slate-500">Here is what needs your attention.</p>
            </div>

            <OfficerAvailabilityCard />
            <Notice tone="info">This queue contains only grievances assigned to your officer account by your department administrator.</Notice>

            {error ? (
                <Card><ErrorState message={error} onRetry={reload} /></Card>
            ) : loading ? (
                <LoadingState message="Loading your queue…" />
            ) : (
                <>
                    <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
                        <StatCard title="Assigned Grievances" value={queue.length} detail="In your queue" icon={ClipboardList} />
                        <StatCard title="Pending" value={pending.length} detail="Awaiting action" icon={Clock} tone="amber" />
                        <StatCard title="High Priority" value={highPriority.length} detail="Open and high priority" icon={Flame} tone="red" />
                        <StatCard title="SLA Warnings" value={slaTracked ? slaWarnings.length : "—"} detail={slaTracked ? "Breached or due within a day" : "No SLA data available for these cases"} icon={Timer} tone="red" />
                    </div>

                    <div className="grid gap-6 lg:grid-cols-5">
                        <Card
                            className="lg:col-span-3"
                            title="High-Priority Grievances"
                            subtitle="Open items marked high priority"
                            action={<Button to="/officer/grievances" variant="ghost" size="sm">View queue</Button>}
                        >
                            {highPriority.length === 0 ? (
                                <EmptyState title="No high-priority items" message="Nothing urgent is waiting in your queue." />
                            ) : (
                                <ul className="divide-y divide-beige/60">
                                    {highPriority.slice(0, 6).map((g) => (
                                        <li key={g.id}>
                                            <Link to={`/officer/grievances/${g.id}`} className="flex items-center justify-between gap-3 rounded-lg px-2 py-3 transition hover:bg-cream/70">
                                                <div className="min-w-0">
                                                    <p className="truncate text-sm font-semibold">{g.title}</p>
                                                    <p className="mt-0.5 text-xs text-slate-500">{formatGrievanceId(g.id)} · {g.categoryName}</p>
                                                </div>
                                                <div className="flex shrink-0 items-center gap-2">
                                                    <PriorityBadge priority={g.priority} />
                                                    <StatusBadge status={g.status} />
                                                </div>
                                            </Link>
                                        </li>
                                    ))}
                                </ul>
                            )}
                        </Card>

                        <div className="space-y-6 lg:col-span-2">
                            <Card title="SLA Breach Warnings" icon={Timer}>
                                {!slaTracked ? (
                                    <Notice tone="warn">SLA countdowns are unavailable because one or more cases are missing a valid category SLA or creation timestamp.</Notice>
                                ) : slaWarnings.length === 0 ? (
                                    <p className="py-4 text-center text-sm text-slate-500">No SLA risks right now.</p>
                                ) : (
                                    <ul className="space-y-3">
                                        {slaWarnings.slice(0, 5).map(({ g, sla }) => (
                                            <li key={g.id}>
                                                <Link to={`/officer/grievances/${g.id}`} className="block rounded-lg px-2 py-1.5 hover:bg-cream/70">
                                                    <p className="truncate text-sm font-semibold">{g.title}</p>
                                                    <p className={`text-xs ${sla.state === "breached" ? "text-red-600" : "text-amber-600"}`}>
                                                        {sla.state === "breached" ? "SLA breached" : "Due within a day"}
                                                    </p>
                                                </Link>
                                            </li>
                                        ))}
                                    </ul>
                                )}
                            </Card>

                            <Card title="Your assigned workload" icon={History}>
                                <p className="py-4 text-sm leading-6 text-slate-600">
                                    Open Assigned Grievances to review case details, start work, upload before-and-after proof photos and submit completion for citizen verification.
                                </p>
                            </Card>
                        </div>
                    </div>
                </>
            )}
        </div>
    );
}

export default OfficerDashboard;
