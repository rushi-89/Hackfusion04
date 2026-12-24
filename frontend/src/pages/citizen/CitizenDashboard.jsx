import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
    FileText,
    Clock,
    CheckCircle2,
    LoaderCircle,
    ShieldCheck,
    ArrowUpRight,
    X,
    FilePlus2,
    ClipboardCheck,
    BellRing,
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
import { useLocale } from "../../context/LocaleContext";
import { countByGroup, STATUS_GROUP_COLOR, STATUS_GROUP_LABEL } from "../../utils/status";
import { formatDate, formatGrievanceId } from "../../utils/format";


const CITIZEN_GUIDE = {
    en: {
        title: "New to GrievSathi?",
        intro: "A simple guide to help you report an issue and follow it until resolution.",
        steps: [
            { title: "Tell us what happened", description: "Describe the public-service problem in your own words. Add the area or a nearby landmark; a photo is optional." },
            { title: "Review and submit", description: "Check your answers before submitting. You will receive a unique grievance number—keep it for reference." },
            { title: "Track every update", description: "Open My Grievances to see the status, department updates and resolution. You can share feedback when asked." },
        ],
        submit: "Submit a grievance",
        track: "Track my grievances",
        dismiss: "Got it — hide this guide",
        reopen: "Show getting-started guide",
        close: "Hide getting-started guide",
    },
    hi: {
        title: "GrievSathi पर पहली बार आए हैं?",
        intro: "समस्या दर्ज करने और समाधान तक उसकी स्थिति देखने के लिए यह आसान मार्गदर्शिका है।",
        steps: [
            { title: "बताएं क्या हुआ", description: "सार्वजनिक सेवा की समस्या अपने शब्दों में बताएं। इलाका या नजदीकी पहचान लिखें; फोटो देना वैकल्पिक है।" },
            { title: "जांचें और जमा करें", description: "जमा करने से पहले अपने जवाब जांच लें। आपको एक अलग शिकायत नंबर मिलेगा—इसे संभालकर रखें।" },
            { title: "हर अपडेट देखें", description: "स्थिति, विभाग के अपडेट और समाधान देखने के लिए 'मेरी शिकायतें' खोलें। मांगे जाने पर प्रतिक्रिया भी दें।" },
        ],
        submit: "शिकायत दर्ज करें",
        track: "मेरी शिकायतें देखें",
        dismiss: "समझ गया — मार्गदर्शिका छिपाएं",
        reopen: "शुरुआती मार्गदर्शिका दिखाएं",
        close: "मार्गदर्शिका छिपाएं",
    },
    mr: {
        title: "GrievSathi वर पहिल्यांदाच आला आहात?",
        intro: "समस्या नोंदवण्यासाठी आणि तिच्या निराकरणापर्यंत स्थिती पाहण्यासाठी ही सोपी मार्गदर्शिका आहे.",
        steps: [
            { title: "काय घडले ते सांगा", description: "सार्वजनिक सेवेची समस्या तुमच्या शब्दांत सांगा. परिसर किंवा जवळची खूण द्या; फोटो देणे ऐच्छिक आहे." },
            { title: "तपासा आणि सबमिट करा", description: "सबमिट करण्यापूर्वी उत्तरे तपासा. तुम्हाला स्वतंत्र तक्रार क्रमांक मिळेल—तो जतन करून ठेवा." },
            { title: "प्रत्येक अपडेट पाहा", description: "स्थिती, विभागाचे अपडेट आणि निराकरण पाहण्यासाठी 'माझ्या तक्रारी' उघडा. विचारल्यास अभिप्राय द्या." },
        ],
        submit: "तक्रार नोंदवा",
        track: "माझ्या तक्रारी पाहा",
        dismiss: "समजले — मार्गदर्शिका लपवा",
        reopen: "प्रारंभिक मार्गदर्शिका दाखवा",
        close: "मार्गदर्शिका लपवा",
    },
};

function CitizenDashboard() {
    const { user } = useAuth();
    const { t, language } = useLocale();
    const { grievances, loading, error, reload } = useGrievanceData();

    // The backend citizen_id references users.id, which AuthContext exposes as user.id.
    // Do not use backendCitizenId: that field is not part of the mapped account object.
    const mine = useMemo(
        () => grievances.filter((g) => Number(g.citizen_id) === Number(user?.id)),
        [grievances, user?.id]
    );
    const counts = useMemo(() => countByGroup(mine), [mine]);
    const guideCopy = CITIZEN_GUIDE[language] || CITIZEN_GUIDE.en;
    const guideStorageKey = `grievsathi-citizen-guide-v1:${user?.id ?? "guest"}`;
    const [guideVisible, setGuideVisible] = useState(() => {
        try {
            return window.localStorage.getItem(guideStorageKey) !== "dismissed";
        } catch {
            return true;
        }
    });

    const dismissGuide = () => {
        setGuideVisible(false);
        try {
            window.localStorage.setItem(guideStorageKey, "dismissed");
        } catch {
            // The guide remains dismissible for this session when storage is unavailable.
        }
    };

    const reopenGuide = () => {
        setGuideVisible(true);
        try {
            window.localStorage.removeItem(guideStorageKey);
        } catch {
            // Reopening still works for the current session.
        }
    };

    return (
        <div className="space-y-8">
            {/* Welcome banner */}
            <section className="relative overflow-hidden rounded-2xl bg-sage p-7 text-white shadow-sm sm:p-10">
                <div className="relative z-10 max-w-2xl">
                    <p className="mb-3 text-sm font-medium text-white/80">{t("CITIZEN DASHBOARD")}</p>

                    <h1 className="text-3xl font-bold leading-tight sm:text-4xl">
                        {t("Your Voice Matters.")}
                        <br />
                        {t("We're here to help.")}
                    </h1>

                    <p className="mt-4 max-w-lg text-sm leading-6 text-white/80">
                        {t("Report public issues, track your complaints and stay informed throughout the resolution process.")}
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


            {/* First-visit help is shown until the citizen dismisses it; it can be reopened later. */}
            <section aria-label={guideCopy.title}>
                {guideVisible ? (
                    <Card
                        title={guideCopy.title}
                        subtitle={guideCopy.intro}
                        action={
                            <button
                                type="button"
                                onClick={dismissGuide}
                                aria-label={guideCopy.close}
                                className="rounded-lg p-2 text-slate-500 transition hover:bg-cream hover:text-sage focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sage focus-visible:ring-offset-2 active:scale-95"
                            >
                                <X size={18} />
                            </button>
                        }
                    >
                        <div className="grid gap-4 md:grid-cols-3">
                            {guideCopy.steps.map((step, index) => {
                                const StepIcon = [FilePlus2, ClipboardCheck, BellRing][index];
                                return (
                                    <div key={step.title} className="flex gap-3 rounded-xl border border-beige/70 bg-cream/45 p-4 transition duration-200 hover:-translate-y-0.5 hover:border-sage/35 hover:shadow-sm motion-reduce:transition-none">
                                        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-sage-light/25 text-sage">
                                            <StepIcon size={19} />
                                        </span>
                                        <div className="min-w-0">
                                            <p className="text-sm font-semibold text-slate-800">{step.title}</p>
                                            <p className="mt-1 text-xs leading-5 text-slate-500">{step.description}</p>
                                        </div>
                                    </div>
                                );
                            })}
                        </div>
                        <div className="mt-5 flex flex-wrap items-center gap-3">
                            <Button to="/citizen/submit" icon={FilePlus2}>{guideCopy.submit}</Button>
                            <Button to="/citizen/grievances" variant="secondary" icon={ClipboardCheck}>{guideCopy.track}</Button>
                            <button type="button" onClick={dismissGuide} className="rounded-lg px-3 py-2 text-xs font-semibold text-slate-500 transition hover:bg-cream hover:text-sage focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sage focus-visible:ring-offset-2">
                                {guideCopy.dismiss}
                            </button>
                        </div>
                    </Card>
                ) : (
                    <div className="flex justify-end">
                        <button type="button" onClick={reopenGuide} className="inline-flex items-center gap-2 rounded-lg px-3 py-2 text-xs font-semibold text-sage transition hover:bg-sage-light/15 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sage focus-visible:ring-offset-2">
                            <FilePlus2 size={15} /> {guideCopy.reopen}
                        </button>
                    </div>
                )}
            </section>

            {error ? (
                <Card>
                    <ErrorState message={error} onRetry={reload} />
                </Card>
            ) : loading ? (
                <LoadingState message={t("Loading your grievances…")} />
            ) : (
                <>
                    {/* Statistics */}
                    <section>
                        <div className="mb-5">
                            <h2 className="text-xl font-bold">{t("Overview")}</h2>
                            <p className="mt-1 text-sm text-slate-500">{t("A quick look at your grievance activity.")}</p>
                        </div>

                        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
                            <StatCard title={t("Total Grievances")} value={mine.length} detail={t("All submitted complaints")} icon={FileText} />
                            <StatCard title={t("Pending")} value={counts.pending} detail={t("Awaiting action")} icon={Clock} tone="amber" />
                            <StatCard title={t("In Progress")} value={counts.in_progress} detail={t("Being worked on")} icon={LoaderCircle} tone="blue" />
                            <StatCard title={t("Resolved")} value={counts.resolved} detail={t("Successfully resolved")} icon={CheckCircle2} />
                        </div>
                    </section>

                    <section className="grid gap-5 lg:grid-cols-5">
                        <Card
                            className="lg:col-span-3"
                            title={t("Recent Grievances")}
                            subtitle={t("Your latest submissions")}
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
                                    title={t("No grievances yet")}
                                    message={t("Submit your first grievance and it will show up here.")}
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

                        <Card className="lg:col-span-2" title={t("Status Overview")} subtitle={t("Where your grievances stand")}>
                            {mine.length === 0 ? (
                                <p className="py-6 text-center text-sm text-slate-500">
                                    {t("The chart appears once you have submitted a grievance.")}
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

            <Card title={t("Your Grievance Rights")} subtitle={t("Transparency and accountability matter.")}>
                <div className="grid gap-5 sm:grid-cols-3">
                    {[
                        { icon: ShieldCheck, title: "Secure Complaints", text: "Your complaint information is handled with care." },
                        { icon: Clock, title: "Transparent Tracking", text: "Follow the progress of your grievance." },
                        { icon: CheckCircle2, title: "Accountable Resolution", text: "Keep track of updates and resolution decisions." },
                    ].map(({ icon: Icon, title, text }) => (
                        <div key={title} className="flex gap-3">
                            <Icon className="shrink-0 text-sage" />
                            <div>
                                <p className="text-sm font-semibold">{t(title)}</p>
                                <p className="mt-1 text-xs text-slate-500">{t(text)}</p>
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
