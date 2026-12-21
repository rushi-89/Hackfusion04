import { useMemo } from "react";
import { Link } from "react-router-dom";
import {
    FileText,
    Clock,
    CheckCircle2,
    LoaderCircle,
    ShieldCheck,
    ArrowUpRight,
} from "lucide-react";
import Card from "../../components/common/Card";
import Button from "../../components/common/Button";
import { LoadingState } from "../../components/common/Loading";
import { EmptyState, ErrorState } from "../../components/common/States";
import { StatusBadge } from "../../components/common/StatusBadge";
import StatCard from "../../components/dashboard/StatCard";
import DonutChart from "../../components/charts/DonutChart";
import useGrievanceData from "../../hooks/useGrievanceData";
import { useAuth } from "../../context/AuthContext";
import { countByGroup, STATUS_GROUP_COLOR, STATUS_GROUP_LABEL } from "../../utils/status";
import { formatDate, formatGrievanceId } from "../../utils/format";

function CitizenDashboard() {
    const { user } = useAuth();
    const { grievances, loading, error, reload } = useGrievanceData();

    // The backend citizen_id references users.id, which AuthContext exposes as user.id.
    // Do not use backendCitizenId: that field is not part of the mapped account object.
    const mine = useMemo(
        () => grievances.filter((g) => Number(g.citizen_id) === Number(user?.id)),
        [grievances, user?.id]
    );
    const counts = useMemo(() => countByGroup(mine), [mine]);

    return (
        <div className="space-y-8">
            {/* Welcome banner */}
            <section className="relative overflow-hidden rounded-2xl bg-sage p-7 text-white shadow-sm sm:p-10">
                <div className="relative z-10 max-w-2xl">
                    <p className="mb-3 text-sm font-medium text-white/80">CITIZEN DASHBOARD</p>

                    <h1 className="text-3xl font-bold leading-tight sm:text-4xl">
                        Your Voice Matters.
                        <br />
                        We&apos;re Here to Help.
                    </h1>

                    <p className="mt-4 max-w-lg text-sm leading-6 text-white/80">
                        Report public issues, track your complaints and stay informed throughout the
                        resolution process.
                    </p>

                    <Link
                        to="/citizen/submit"
                        className="mt-7 inline-flex items-center gap-2 rounded-xl bg-white px-5 py-3 text-sm font-semibold text-sage transition hover:bg-cream"
                    >
                        Submit a Grievance
                        <ArrowUpRight size={17} />
                    </Link>
                </div>

                <div className="absolute -right-10 -top-16 h-64 w-64 rounded-full bg-white/10" />
                <div className="absolute -bottom-28 right-32 h-64 w-64 rounded-full bg-white/10" />
            </section>

            {error ? (
                <Card>
                    <ErrorState message={error} onRetry={reload} />
                </Card>
            ) : loading ? (
                <LoadingState message="Loading your grievances…" />
            ) : (
                <>
                    {/* Statistics */}
                    <section>
                        <div className="mb-5">
                            <h2 className="text-xl font-bold">Overview</h2>
                            <p className="mt-1 text-sm text-slate-500">A quick look at your grievance activity.</p>
                        </div>

                        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
                            <StatCard title="Total Grievances" value={mine.length} detail="All submitted complaints" icon={FileText} />
                            <StatCard title="Pending" value={counts.pending} detail="Awaiting action" icon={Clock} tone="amber" />
                            <StatCard title="In Progress" value={counts.in_progress} detail="Being worked on" icon={LoaderCircle} tone="blue" />
                            <StatCard title="Resolved" value={counts.resolved} detail="Successfully resolved" icon={CheckCircle2} />
                        </div>
                    </section>

                    <section className="grid gap-5 lg:grid-cols-5">
                        <Card
                            className="lg:col-span-3"
                            title="Recent Grievances"
                            subtitle="Your latest submissions"
                            action={
                                mine.length > 0 && (
                                    <Button to="/citizen/grievances" variant="ghost" size="sm">
                                        View all
                                    </Button>
                                )
                            }
                        >
                            {mine.length === 0 ? (
                                <EmptyState
                                    icon={FileText}
                                    title="No grievances yet"
                                    message="Submit your first grievance and it will show up here."
                                    action={<Button to="/citizen/submit">Submit a Grievance</Button>}
                                />
                            ) : (
                                <ul className="divide-y divide-beige/60">
                                    {mine.slice(0, 5).map((g) => (
                                        <li key={g.id}>
                                            <Link
                                                to={`/citizen/grievances/${g.id}`}
                                                className="flex items-center justify-between gap-3 rounded-lg px-2 py-3 transition hover:bg-cream/70"
                                            >
                                                <div className="min-w-0">
                                                    <p className="truncate text-sm font-semibold text-slate-800">{g.title}</p>
                                                    <p className="mt-0.5 text-xs text-slate-500">
                                                        {formatGrievanceId(g.id)} · {g.categoryName}
                                                        {g.created_at && ` · ${formatDate(g.created_at)}`}
                                                    </p>
                                                </div>
                                                <StatusBadge status={g.status} />
                                            </Link>
                                        </li>
                                    ))}
                                </ul>
                            )}
                        </Card>

                        <Card className="lg:col-span-2" title="Status Overview" subtitle="Where your grievances stand">
                            {mine.length === 0 ? (
                                <p className="py-6 text-center text-sm text-slate-500">
                                    The chart appears once you have submitted a grievance.
                                </p>
                            ) : (
                                <DonutChart
                                    centerValue={mine.length}
                                    data={Object.keys(STATUS_GROUP_LABEL).map((k) => ({
                                        label: STATUS_GROUP_LABEL[k],
                                        value: counts[k],
                                        color: STATUS_GROUP_COLOR[k],
                                    }))}
                                />
                            )}
                        </Card>
                    </section>
                </>
            )}

            <Card title="Your Grievance Rights" subtitle="Transparency and accountability matter.">
                <div className="grid gap-5 sm:grid-cols-3">
                    {[
                        { icon: ShieldCheck, title: "Secure Complaints", text: "Your complaint information is handled with care." },
                        { icon: Clock, title: "Transparent Tracking", text: "Follow the progress of your grievance." },
                        { icon: CheckCircle2, title: "Accountable Resolution", text: "Keep track of updates and resolution decisions." },
                    ].map(({ icon: Icon, title, text }) => (
                        <div key={title} className="flex gap-3">
                            <Icon className="shrink-0 text-sage" />
                            <div>
                                <p className="text-sm font-semibold">{title}</p>
                                <p className="mt-1 text-xs text-slate-500">{text}</p>
                            </div>
                        </div>
                    ))}
                </div>
            </Card>

            <footer className="border-t border-beige py-5 text-center text-xs text-slate-500">
                © 2026 GrievSathi · Smart Grievance Redressal Platform
            </footer>
        </div>
    );
}

export default CitizenDashboard;
