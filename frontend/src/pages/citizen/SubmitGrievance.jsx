import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
    ArrowLeft, ArrowRight, BadgeCheck, ClipboardList, FilePlus2,
    MapPin, ShieldCheck, Sparkles, CheckCircle2, Clock3, UsersRound, AudioLines, MapPinned
} from "lucide-react";
import api from "../../services/api";
import Button from "../../components/common/Button";
import Notice from "../../components/common/Notice";
import { getErrorMessage } from "../../utils/errors";
import { getCategories } from "../../services/categoryService";
import GuidedGrievanceWizard from "../../components/citizen/GuidedGrievanceWizard";
import { useAuth } from "../../context/AuthContext";
import { useLocale } from "../../context/LocaleContext";

function SubmitGrievance() {
    const { user } = useAuth();
    const { t } = useLocale();
    const [view, setView] = useState("home");
    const [categories, setCategories] = useState([]);
    const [categoriesLoading, setCategoriesLoading] = useState(true);
    const [categoryError, setCategoryError] = useState("");
    const [submitting, setSubmitting] = useState(false);
    const [submitError, setSubmitError] = useState("");
    const [submitted, setSubmitted] = useState(null);
    const [supported, setSupported] = useState(null);

    useEffect(() => {
        let cancelled = false;
        getCategories()
            .then((items) => {
                if (!cancelled) setCategories(Array.isArray(items) ? items : []);
            })
            .catch((error) => {
                if (!cancelled) setCategoryError(getErrorMessage(error));
            })
            .finally(() => {
                if (!cancelled) setCategoriesLoading(false);
            });
        return () => { cancelled = true; };
    }, []);

    const handleSubmit = async (payload) => {
        setSubmitting(true);
        setSubmitError("");
        try {
            const response = await api.post("/api/grievances/", {
                title: payload.title.trim(),
                description: payload.description.trim(),
                location: payload.location.trim(),
                latitude: payload.gpsLocation?.latitude ?? null,
                longitude: payload.gpsLocation?.longitude ?? null,
                category_code: payload.category_code || null,
                urgency: payload.urgency || "medium",
                custom_form_data: payload.custom_form_data || {},
            });
            const grievance = response.data;
            let uploadedCount = 0;
            let uploadWarning = "";
            for (const photo of payload.photos || []) {
                const body = new FormData();
                body.append("file", photo);
                if (payload.gpsLocation) {
                    body.append("latitude", String(payload.gpsLocation.latitude));
                    body.append("longitude", String(payload.gpsLocation.longitude));
                    body.append("location_accuracy_m", String(payload.gpsLocation.accuracy));
                }
                try {
                    await api.post("/api/workflow/grievances/" + grievance.id + "/attachments", body);
                    uploadedCount += 1;
                } catch (uploadError) {
                    uploadWarning = "Grievance #" + grievance.id + " was created, but only " + uploadedCount + " of " + payload.photos.length + " photos uploaded. You can retry adding evidence from the grievance page. " + getErrorMessage(uploadError);
                    break;
                }
            }
            setSubmitted({
                ...grievance,
                attachment_count: uploadedCount,
                attachment_warning: uploadWarning
            });
            setView("success");
        } catch (error) {
            setSubmitError(getErrorMessage(error));
        } finally {
            setSubmitting(false);
        }
    };

    const handleSupported = (result) => {
        setSupported(result);
        setView("supported");
    };

    if (view === "wizard") {
        return (
            <div className="mx-auto max-w-5xl space-y-4">
                <button type="button" onClick={() => { setSubmitError(""); setView("home"); }} className="inline-flex items-center gap-2 rounded-lg px-2 py-2 text-sm font-semibold text-slate-600 transition hover:-translate-x-1 hover:text-sage focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sage">
                    <ArrowLeft size={17} /> {t("Back to Citizen Portal")}
                </button>
                <GuidedGrievanceWizard
                    categories={categories}
                    categoriesLoading={categoriesLoading}
                    categoryError={categoryError}
                    submitting={submitting}
                    submitError={submitError}
                    onSubmit={handleSubmit}
                    onCancel={() => setView("home")}
                    onSupported={handleSupported}
                    onClearError={() => setSubmitError("")}
                    voiceGuidanceEnabled={user?.voiceGuidanceEnabled ?? true}
                />
            </div>
        );
    }

    if (view === "success" && submitted) {
        const needsReview = submitted.status === "pending_review";
        const clustering = submitted.incident_clustering || null;
        const hasIncidentGroup = clustering?.status === "created" || clustering?.status === "linked";
        const clusteringNotice = clustering?.status === "error"
            ? t("Your grievance was saved, but automatic incident matching could not complete. Your individual grievance reference remains active.")
            : clustering?.reason === "missing_or_invalid_coordinates"
                ? t("Your grievance was saved. Automatic grouping needs valid GPS coordinates, so this report remains independently trackable.")
                : ["embedding_unavailable", "candidate_embedding_unavailable", "candidate_embedding_invalid"].includes(clustering?.reason)
                    ? t("Your grievance was saved. Semantic matching is temporarily unavailable, so this report remains independently trackable.")
                    : t("Your grievance was saved and remains independently trackable. Automatic incident grouping was not applied.");
        return (
            <div className="mx-auto max-w-2xl py-6">
                <div className="overflow-hidden rounded-[1.75rem] border border-sage/20 bg-white text-center shadow-xl shadow-sage/10">
                    <div className="bg-gradient-to-br from-sage-light/20 to-white px-7 pb-7 pt-10">
                        <div className="citizen-portal-success mx-auto flex h-20 w-20 items-center justify-center rounded-[1.75rem] bg-sage text-white shadow-lg shadow-sage/20">
                            <CheckCircle2 size={38} />
                        </div>
                        <p className="mt-6 text-xs font-bold uppercase tracking-[0.18em] text-sage">GrievSathi · {t("Thank you")}</p>
                        <h1 className="mt-2 text-3xl font-bold text-slate-900">{t("Grievance submitted!")}</h1>
                        <p className="mt-2 text-sm text-slate-600">{t("Your voice has been recorded. Keep this ID to track your complaint.")}</p>
                    </div>
                    <div className="mx-6 rounded-2xl border border-sage/20 bg-sage-light/10 p-5">
                        <p className="text-xs font-semibold uppercase tracking-wider text-slate-500">{t("Your grievance ID")}</p>
                        <p className="mt-1 text-4xl font-extrabold tracking-tight text-sage">#{submitted.id}</p>
                        <p className="mt-2 text-xs text-slate-500">{submitted.title}</p>
                    </div>
                    <div className="space-y-3 px-6 py-6 text-left">
                        <div className="flex items-center gap-3 rounded-xl bg-slate-50 p-3">
                            <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-white text-sage"><MapPinIcon /></span>
                            <div><p className="text-[11px] text-slate-500">{t("Reported location")}</p><p className="text-sm font-semibold text-slate-800">{submitted.location}</p></div>
                        </div>
                        <div className="flex items-center gap-3 rounded-xl bg-slate-50 p-3">
                            <span className="flex h-9 w-9 items-center justify-center rounded-lg bg-white text-sage"><Clock3 size={18} /></span>
                            <div><p className="text-[11px] text-slate-500">{t("Current status")}</p><p className="text-sm font-semibold text-slate-800">{needsReview ? t("Waiting for System Admin review") : t("Forwarded to the responsible department")}</p></div>
                        </div>
                        {submitted.attachment_count > 0 && <p className="text-xs text-slate-500">{submitted.attachment_count} {t("photo(s) uploaded successfully.")}</p>}
                        {submitted.attachment_warning && <Notice tone="warn">{submitted.attachment_warning}</Notice>}
                        {needsReview ? (
                            <Notice tone="info">{t("Your grievance needs additional verification. A System Admin will review it before department routing. Incident grouping can be assessed after review.")}</Notice>
                        ) : (
                            <Notice tone="success">{t("Your grievance has been forwarded to the responsible department.")}</Notice>
                        )}
                        {!needsReview && hasIncidentGroup && (
                            <Notice tone="success">
                                {clustering.status === "linked"
                                    ? t("This report is also grouped under incident") + " " + (clustering.incident_code || ("#" + clustering.incident_id)) + ". " + t("Your grievance keeps its own reference and status.")
                                    : t("A new incident group") + " " + (clustering.incident_code || ("#" + clustering.incident_id)) + " " + t("was created for grievance") + " #" + submitted.id + ". " + t("You can track both independently.")}
                            </Notice>
                        )}
                        {!needsReview && clustering && !hasIncidentGroup && (
                            <Notice tone="warn">{clusteringNotice}</Notice>
                        )}
                    </div>
                    <div className="flex flex-wrap justify-center gap-3 border-t border-slate-100 bg-slate-50/70 px-6 py-5">
                        <Button to={"/citizen/grievances/" + submitted.id} icon={ArrowRight}>{t("Track this grievance")}</Button>
                        <Button to="/citizen/grievances" variant="secondary" icon={ClipboardList}>{t("My grievances")}</Button>
                        <Button variant="ghost" onClick={() => { setSubmitted(null); setSubmitError(""); setView("home"); }}>{t("Submit another")}</Button>
                    </div>
                </div>
            </div>
        );
    }

    if (view === "supported" && supported) {
        const id = supported.grievance_id || supported.id;
        return (
            <div className="mx-auto max-w-2xl rounded-[1.75rem] border border-sage/20 bg-white p-8 text-center shadow-lg shadow-sage/10">
                <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-2xl bg-sage-light/20 text-sage"><BadgeCheck size={32} /></div>
                <h1 className="mt-5 text-2xl font-bold text-slate-900">{t("You supported an existing grievance")}</h1>
                <p className="mt-2 text-sm text-slate-600">{t("Your support has been added to grievance")} <strong>#{id}</strong>.</p>
                <p className="mt-2 text-xs text-slate-500">{t("Total citizens reporting this issue:")} {supported.supporter_count}</p>
                <div className="mt-6 flex flex-wrap justify-center gap-3">
                    <Button to={"/citizen/grievances/" + id}>{t("View grievance")}</Button>
                    <Button to="/citizen/grievances" variant="secondary">{t("My grievances")}</Button>
                    <Button variant="ghost" onClick={() => { setSupported(null); setView("home"); }}>{t("Back to portal")}</Button>
                </div>
            </div>
        );
    }

    return (
        <div className="citizen-portal-enter mx-auto max-w-5xl space-y-7">
            <section className="relative overflow-hidden rounded-[1.75rem] bg-gradient-to-br from-[#637c68] via-[#718b75] to-[#849d83] px-6 py-8 text-white shadow-xl shadow-sage/15 sm:px-9 sm:py-10">
                <div className="pointer-events-none absolute -right-16 -top-24 h-72 w-72 rounded-full border border-white/10 bg-white/5" />
                <div className="pointer-events-none absolute -bottom-32 right-28 h-64 w-64 rounded-full bg-white/5" />
                <div className="relative z-10 flex flex-wrap items-center justify-between gap-6">
                    <div className="max-w-2xl">
                        <div className="mb-4 inline-flex items-center gap-2 rounded-full border border-white/20 bg-white/10 px-3 py-1.5 text-xs font-semibold text-white/90 backdrop-blur">
                            <Sparkles size={14} /> {t("Citizen support centre")}
                        </div>
                        <h1 className="text-3xl font-extrabold leading-tight tracking-tight sm:text-4xl">{t("Your voice matters.")}<br />{t("We are here to help.")}</h1>
                        <p className="mt-3 max-w-xl text-sm leading-6 text-white/85">{t("Report a public-service issue, follow your submissions and stay informed as your grievance moves towards resolution.")}</p>
                        <div className="mt-5 flex flex-wrap items-center gap-4 text-xs text-white/80">
                            <span className="inline-flex items-center gap-1.5"><ShieldCheck size={15} /> {t("Secure submissions")}</span>
                            <span className="inline-flex items-center gap-1.5"><UsersRound size={15} /> {t("Community support")}</span>
                            <span className="inline-flex items-center gap-1.5"><AudioLines size={15} /> Marathi · Hindi · English</span>
                        </div>
                    </div>
                    <div className="relative hidden h-36 w-36 items-center justify-center rounded-[2rem] border border-white/20 bg-white/10 shadow-inner backdrop-blur sm:flex">
                        <div className="absolute inset-3 rounded-[1.5rem] border border-dashed border-white/30" />
                        <ShieldCheck size={64} strokeWidth={1.35} className="citizen-hero-mark text-white drop-shadow-md" />
                        <span className="absolute -right-2 -top-2 flex h-10 w-10 items-center justify-center rounded-2xl bg-white text-sage shadow-lg"><BadgeCheck size={20} /></span>
                    </div>
                </div>
            </section>

            <div>
                <div className="mb-4 flex flex-wrap items-end justify-between gap-3">
                    <div>
                        <h2 className="text-xl font-bold text-slate-900">{t("How can we help you today?")}</h2>
                        <p className="mt-1 text-sm text-slate-500">{t("Choose what you would like to do.")}</p>
                    </div>
                    <span className="rounded-full bg-sage-light/15 px-3 py-1.5 text-xs font-semibold text-sage">{t("Citizen services")}</span>
                </div>
                <div className="grid gap-5 md:grid-cols-2">
                    <button
                        type="button"
                        onClick={() => { setSubmitError(""); setView("wizard"); }}
                        className="citizen-portal-card group relative overflow-hidden rounded-[1.5rem] border border-sage/25 bg-white p-6 text-left shadow-sm transition duration-300 hover:-translate-y-1 hover:border-sage/55 hover:shadow-xl hover:shadow-sage/10 focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-sage/20 active:scale-[0.99] sm:p-7"
                    >
                        <div className="absolute -right-10 -top-10 h-36 w-36 rounded-full bg-sage-light/10 transition duration-500 group-hover:scale-150 group-hover:bg-sage-light/20" />
                        <div className="relative z-10 flex items-start justify-between gap-4">
                            <span className="citizen-portal-icon flex h-16 w-16 items-center justify-center rounded-2xl bg-gradient-to-br from-sage to-[#94ad8c] text-white shadow-lg shadow-sage/20">
                                <FilePlus2 size={31} />
                            </span>
                            <span className="rounded-full bg-sage-light/15 px-3 py-1.5 text-[10px] font-bold uppercase tracking-wider text-sage">{t("Start here")}</span>
                        </div>
                        <div className="relative z-10 mt-6">
                            <h3 className="text-xl font-bold text-slate-900">{t("Register a new grievance")}</h3>
                            <p className="mt-2 max-w-sm text-sm leading-6 text-slate-500">{t("Answer a few simple questions, speak in Marathi, Hindi or English, and add photos if you have them.")}</p>
                            <span className="mt-6 inline-flex items-center gap-2 text-sm font-bold text-sage transition group-hover:gap-3">{t("Start registration")} <ArrowRight size={17} /></span>
                        </div>
                    </button>

                    <Link
                        to="/citizen/grievances"
                        className="citizen-portal-card group relative overflow-hidden rounded-[1.5rem] border border-violet-200 bg-gradient-to-br from-white to-violet-50/60 p-6 text-left shadow-sm transition duration-300 hover:-translate-y-1 hover:border-violet-300 hover:shadow-xl hover:shadow-violet-900/5 focus-visible:outline-none focus-visible:ring-4 focus-visible:ring-violet-200 active:scale-[0.99] sm:p-7"
                    >
                        <div className="absolute -right-10 -top-10 h-36 w-36 rounded-full bg-violet-100/50 transition duration-500 group-hover:scale-150 group-hover:bg-violet-100" />
                        <div className="relative z-10 flex items-start justify-between gap-4">
                            <span className="citizen-portal-icon flex h-16 w-16 items-center justify-center rounded-2xl bg-gradient-to-br from-violet-500 to-indigo-500 text-white shadow-lg shadow-violet-500/20">
                                <ClipboardList size={30} />
                            </span>
                            <span className="rounded-full bg-violet-100 px-3 py-1.5 text-[10px] font-bold uppercase tracking-wider text-violet-700">{t("Track progress")}</span>
                        </div>
                        <div className="relative z-10 mt-6">
                            <h3 className="text-xl font-bold text-slate-900">{t("My submitted grievances")}</h3>
                            <p className="mt-2 max-w-sm text-sm leading-6 text-slate-500">{t("View grievance IDs, check department updates, follow resolution progress and support similar public issues.")}</p>
                            <span className="mt-6 inline-flex items-center gap-2 text-sm font-bold text-violet-700 transition group-hover:gap-3">{t("View my grievances")} <ArrowRight size={17} /></span>
                        </div>
                    </Link>
                </div>
            </div>

            <div className="grid gap-3 sm:grid-cols-3">
                {[
                    { icon: AudioLines, title: "Speak your language", text: "Guided questions in Marathi, Hindi and English." },
                    { icon: MapPinned, title: "Share the location", text: "Tell us where it happened or optionally use GPS." },
                    { icon: BadgeCheck, title: "Track every update", text: "Keep your grievance ID and follow progress." }
                ].map((item) => {
                    const Icon = item.icon;
                    return (
                        <div key={item.title} className="flex items-center gap-3 rounded-2xl border border-slate-200/70 bg-white/75 p-4 transition hover:-translate-y-0.5 hover:border-sage/30 hover:shadow-md">
                            <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-sage-light/15 text-sage"><Icon size={19} /></span>
                            <div><p className="text-xs font-bold text-slate-800">{t(item.title)}</p><p className="mt-1 text-[11px] leading-4 text-slate-500">{t(item.text)}</p></div>
                        </div>
                    );
                })}
            </div>
        </div>
    );
}

function MapPinIcon() {
    return <MapPin size={18} />;
}

export default SubmitGrievance;
