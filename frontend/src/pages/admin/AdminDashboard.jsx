import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Users, FileText, CheckCircle2, Clock, Timer, History } from "lucide-react";
import Card from "../../components/common/Card";
import Button from "../../components/common/Button";
import Notice from "../../components/common/Notice";
import { LoadingState } from "../../components/common/Loading";
import { ErrorState } from "../../components/common/States";
import { StatusBadge } from "../../components/common/StatusBadge";
import StatCard from "../../components/dashboard/StatCard";
import BarChart from "../../components/charts/BarChart";
import DonutChart from "../../components/charts/DonutChart";
import useGrievanceData from "../../hooks/useGrievanceData";
import api from "../../services/api";
import { computeSlaSummary } from "../../utils/sla";
import { groupCount } from "../../utils/grievance";
import { countByGroup } from "../../utils/status";
import { formatGrievanceId } from "../../utils/format";

function AdminDashboard() {
    const { grievances, categories, loading, error, reload } = useGrievanceData();

    const [totalUsers, setTotalUsers] = useState(0);

    useEffect(() => {
        let cancelled = false;
        api.get("/api/admin/users")
            .then((response) => {
                if (!cancelled) setTotalUsers(response.data.length);
            })
            .catch(() => {
                if (!cancelled) setTotalUsers(0);
            });
        return () => { cancelled = true; };
    }, []);
    const counts = useMemo(() => countByGroup(grievances), [grievances]);
    const byDepartment = useMemo(() => groupCount(grievances, (g) => g.departmentName).slice(0, 8), [grievances]);
    const byCategory = useMemo(() => groupCount(grievances, (g) => g.categoryName).slice(0, 8), [grievances]);
    const sla = useMemo(() => computeSlaSummary(grievances), [grievances]);

    // Average SLA target per department — real policy data from /api/categories/.
    const slaTargets = useMemo(() => {
        const map = new Map();
        categories.forEach((c) => {
            const e = map.get(c.responsible_department) || { total: 0, n: 0 };
            e.total += c.sla_days;
            e.n += 1;
            map.set(c.responsible_department, e);
        });
        return [...map.entries()]
            .map(([label, e]) => ({ label, value: Math.round((e.total / e.n) * 10) / 10 }))
            .sort((a, b) => a.value - b.value)
            .slice(0, 8);
    }, [categories]);

    if (error) return <Card><ErrorState message={error} onRetry={reload} /></Card>;
    if (loading) return <LoadingState message="Loading dashboard…" />;

    const compliance = sla.available && sla.met + sla.breached > 0
        ? Math.round((sla.met / (sla.met + sla.breached)) * 100)
        : null;

    return (
        <div className="space-y-6">
            <div>
                <h1 className="text-2xl font-bold">Administrator Dashboard</h1>
                <p className="mt-1 text-sm text-slate-500">System-wide view of grievances and performance.</p>
            </div>

            <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
                <StatCard title="Total Users" value={totalUsers} detail="Accounts in the database" icon={Users} />
                <StatCard title="Total Grievances" value={grievances.length} detail="From the backend" icon={FileText} />
                <StatCard title="Resolved" value={counts.resolved} detail="Marked resolved" icon={CheckCircle2} />
                <StatCard title="Pending" value={counts.pending + counts.in_progress} detail="Open grievances" icon={Clock} tone="amber" />
            </div>

            <div className="grid gap-6 lg:grid-cols-2">
                <Card title="Grievances by Department" subtitle="Top departments by volume">
                    <BarChart data={byDepartment} emptyMessage="No grievances submitted yet." />
                </Card>
                <Card title="Grievances by Category" subtitle="Top categories by volume">
                    <BarChart data={byCategory} color="#A1BC98" emptyMessage="No grievances submitted yet." />
                </Card>
            </div>

            <div className="grid gap-6 lg:grid-cols-6">
                <Card className="lg:col-span-2" title="SLA Performance" icon={Timer}>
                    {sla.available ? (
                        <DonutChart
                            centerValue={compliance != null ? `${compliance}%` : "—"}
                            centerLabel="Within SLA"
                            data={[
                                { label: "Met", value: sla.met, color: "#778872" },
                                { label: "On track", value: sla.onTrack, color: "#A1BC98" },
                                { label: "At risk", value: sla.atRisk, color: "#D9A441" },
                                { label: "Breached", value: sla.breached, color: "#C46B5E" },
                            ]}
                        />
                    ) : (
                        <>
                            <Notice tone="warn" className="mb-4">
                                Compliance can&apos;t be calculated because one or more cases are missing a valid
                                creation timestamp or category SLA. Policy targets are shown instead.
                            </Notice>
                            <p className="mb-3 text-xs font-semibold uppercase tracking-wide text-slate-500">
                                Avg. SLA target (days)
                            </p>
                            <BarChart data={slaTargets} suffix=" d" color="#6B8FB5" />
                        </>
                    )}
                </Card>

                <Card className="lg:col-span-2" title="Status Distribution">
                    <DonutChart
                        centerValue={grievances.length}
                        data={[
                            { label: "Pending", value: counts.pending, color: "#D9A441" },
                            { label: "In Progress", value: counts.in_progress, color: "#6B8FB5" },
                            { label: "Resolved", value: counts.resolved, color: "#778872" },
                            { label: "Rejected", value: counts.rejected, color: "#C46B5E" },
                        ]}
                    />
                </Card>

                <Card className="lg:col-span-2" title="Recent Activity" icon={History} subtitle="Latest submissions">
                    {grievances.length === 0 ? (
                        <p className="py-4 text-center text-sm text-slate-500">No activity yet.</p>
                    ) : (
                        <ul className="space-y-3">
                            {grievances.slice(0, 5).map((g) => (
                                <li key={g.id}>
                                    <Link to={`/admin/grievances/${g.id}`} className="block rounded-lg px-1 py-1 hover:bg-cream/70">
                                        <p className="truncate text-sm font-medium">{g.title}</p>
                                        <div className="mt-1 flex items-center gap-2 text-xs text-slate-500">
                                            {formatGrievanceId(g.id)} <StatusBadge status={g.status} />
                                        </div>
                                    </Link>
                                </li>
                            ))}
                        </ul>
                    )}
                </Card>
            </div>

            <div className="flex flex-wrap items-center gap-3 text-xs text-slate-500">
                <Button to="/admin/analytics" variant="secondary" size="sm">Open full analytics</Button>
            </div>
        </div>
    );
}

export default AdminDashboard;
