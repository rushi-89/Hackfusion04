import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import {
    ArrowRight, BadgeCheck, Building2, CalendarDays, Check,
    Circle, Clock3, FileImage, FileText, MapPin, RefreshCw,
    Send, ShieldCheck, Timer, UserRound, XCircle,
} from "lucide-react";
import api from "../../services/api";
import Notice from "../common/Notice";
import { PriorityBadge, StatusBadge, SensitiveBadge } from "../common/StatusBadge";
import { formatDate, formatDateTime, formatGrievanceId } from "../../utils/format";
import { normalizeStatus, getStatusMeta } from "../../utils/status";
import { getErrorMessage } from "../../utils/errors";

function EvidencePhoto({ photo }) {
    const [source, setSource] = useState("");
    const [imageError, setImageError] = useState("");

    useEffect(() => {
        let active = true;
        let objectUrl = "";
        api.get("/api/workflow/attachments/" + photo.id, { responseType: "blob" })
            .then((response) => {
                objectUrl = URL.createObjectURL(response.data);
                if (active) setSource(objectUrl);
            })
            .catch(() => {
                if (active) setImageError("Photo preview is unavailable.");
            });
        return () => {
            active = false;
            if (objectUrl) URL.revokeObjectURL(objectUrl);
        };
    }, [photo.id]);

    return (
        <figure className="group overflow-hidden rounded-2xl border border-beige/80 bg-white">
            {source ? (
                <img src={source} alt={photo.file_name || "Citizen evidence"} className="h-44 w-full object-cover transition duration-300 group-hover:scale-[1.03]" />
            ) : (
                <div className="flex h-44 items-center justify-center bg-slate-50 text-center text-xs text-slate-500">
                    {imageError || "Loading photo…"}
                </div>
            )}
            <figcaption className="flex items-center justify-between gap-2 px-3 py-2.5">
                <span className="min-w-0 truncate text-xs font-semibold text-slate-700">{photo.file_name || "Evidence photo"}</span>
                <span className="shrink-0 text-[10px] text-slate-400">{formatDate(photo.uploaded_at, "")}</span>
            </figcaption>
        </figure>
    );
}

function MetaItem({ icon: Icon, label, value, helper }) {
    return (
        <div className="flex min-w-0 items-start gap-3 rounded-xl border border-slate-100 bg-white p-3.5">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-sage-light/15 text-sage">
                <Icon size={17} />
            </span>
            <div className="min-w-0">
                <p className="text-[10px] font-bold uppercase tracking-wider text-slate-400">{label}</p>
                <p className="mt-1 break-words text-sm font-semibold text-slate-800">{value || "Not available"}</p>
                {helper && <p className="mt-0.5 text-[11px] leading-4 text-slate-500">{helper}</p>}
            </div>
        </div>
    );
}

function getStatusMessage(status, resolution, grievance) {
    const key = normalizeStatus(status);
    if (key === "pending_review") {
        return "Your grievance is receiving an additional check from the GrievSathi review team. If the reviewer needs more details, a request will appear on this page.";
    }
    if (key === "submitted") {
        return "Your grievance has been received. The responsible department will assign it to an officer.";
    }
    if (key === "assigned" && resolution?.citizen_rework_requested_at) {
        return "You asked for additional work on this grievance. The officer has been notified and the task has returned to the department queue.";
    }
    if (key === "assigned") {
        const officer = resolution?.assigned_officer_name;
        return officer
            ? "Your grievance has been assigned to " + officer + ". The officer has not started work yet."
            : "Your grievance has been assigned to an officer. Work has not been marked as started yet.";
    }
    if (key === "in_progress" && resolution?.citizen_rework_requested_at) {
        return "The officer has started the additional work you requested.";
    }
    if (key === "in_progress") {
        return "The assigned officer has started working on your grievance.";
    }
    if (key === "awaiting_department") {
        return "The officer has submitted a completion message. The department is reviewing the work evidence before it is shared for your confirmation.";
    }
    if (key === "awaiting_citizen") {
        return "The department has approved the completion evidence. Please review the officer's message and photos below before confirming.";
    }
    if (key === "resolved" || key === "closed") {
        return "This grievance has been marked as resolved.";
    }
    if (key === "rejected") {
        return grievance.review_note || "This grievance was not accepted. Contact the GrievSathi help desk if you need more information.";
    }
    return "The latest status is shown below. Open this page again to see any new updates.";
}

function buildTimeline(status, grievance, resolution) {
    const key = normalizeStatus(status);
    const hasReviewStep = Boolean(grievance.requires_human_review) || key === "pending_review";
    const steps = [
        { key: "submitted", title: "Grievance received", description: "Your complaint was successfully submitted.", at: grievance.created_at },
    ];

    if (hasReviewStep) {
        steps.push({
            key: "review",
            title: "Additional review",
            description: "The GrievSathi review team checks the complaint before department routing.",
            at: grievance.reviewed_at || null,
        });
    }

    if (resolution?.citizen_rework_requested_at) {
        steps.push({
            key: "rework",
            title: "Additional work requested",
            description: resolution.citizen_rework_note || "You asked the officer to review and complete more work.",
            at: resolution.citizen_rework_requested_at,
        });
    }

    steps.push(
        { key: "assigned", title: "Officer assigned", description: resolution?.assigned_officer_name ? "Assigned to " + resolution.assigned_officer_name + "." : "The responsible department assigns an officer.", at: resolution?.assigned_at || null },
        { key: "in_progress", title: "Work started", description: "The officer begins working on the reported issue.", at: resolution?.start_at || null },
        { key: "completed", title: "Work completion submitted", description: "The officer shares a completion message and available proof photos.", at: resolution?.completed_at || null },
        { key: "department", title: "Department review", description: "The department checks the completion evidence.", at: resolution?.department_approved_at || null },
        { key: "citizen", title: "Your confirmation", description: "You review the work and confirm whether the issue is resolved.", at: resolution?.citizen_confirmed_at || null },
        { key: "resolved", title: "Resolved", description: "The grievance is confirmed as resolved.", at: resolution?.citizen_confirmed_at || null }
    );

    if (key === "rejected") {
        return [
            steps[0],
            ...(hasReviewStep ? [steps[1]] : []),
            { key: "rejected", title: "Not accepted", description: "This grievance was not accepted for processing.", at: grievance.reviewed_at || null },
        ].map((step, index, all) => ({
            ...step,
            state: index < all.length - 1 ? "done" : "rejected",
        }));
    }

    let currentKey = "assigned";
    if (key === "pending_review") currentKey = "review";
    else if (key === "assigned") currentKey = "assigned";
    else if (key === "in_progress") currentKey = "in_progress";
    else if (key === "awaiting_department") currentKey = "department";
    else if (key === "awaiting_citizen") currentKey = "citizen";
    else if (key === "resolved" || key === "closed") currentKey = "resolved";

    const currentIndex = Math.max(0, steps.findIndex((step) => step.key === currentKey));
    return steps.map((step, index) => ({
        ...step,
        state: key === "resolved" || key === "closed"
            ? "done"
            : index < currentIndex
                ? "done"
                : index === currentIndex
                    ? "current"
                    : "upcoming",
    }));
}

function ProgressTimeline({ status, grievance, resolution }) {
    const steps = buildTimeline(status, grievance, resolution);

    return (
        <ol className="space-y-0">
            {steps.map((step, index) => (
                <li key={step.key} className="relative flex gap-3.5 pb-6 last:pb-0">
                    {index < steps.length - 1 && (
                        <span className={"absolute left-[15px] top-8 h-[calc(100%-14px)] w-0.5 " + (step.state === "done" ? "bg-sage/70" : "bg-slate-100")} />
                    )}
                    <span className={"relative z-10 flex h-8 w-8 shrink-0 items-center justify-center rounded-full border-2 " +
                        (step.state === "rejected"
                            ? "border-rose-500 bg-rose-500 text-white"
                            : step.state === "done"
                                ? "border-sage bg-sage text-white"
                                : step.state === "current"
                                    ? "border-sage bg-white text-sage ring-4 ring-sage-light/25"
                                    : "border-slate-200 bg-white text-slate-300")}>
                        {step.state === "rejected" ? <XCircle size={15} /> : step.state === "done" ? <Check size={15} /> : step.state === "current" ? <Clock3 size={15} /> : <Circle size={9} fill="currentColor" />}
                    </span>
                    <div className="min-w-0 flex-1 pt-0.5">
                        <div className="flex flex-wrap items-center gap-2">
                            <p className={"text-sm font-semibold " + (step.state === "upcoming" ? "text-slate-400" : step.state === "rejected" ? "text-rose-700" : "text-slate-800")}>{step.title}</p>
                            {step.state === "current" && <span className="rounded-full bg-sage-light/20 px-2 py-0.5 text-[9px] font-bold uppercase tracking-wide text-sage">Current step</span>}
                            {step.state === "rejected" && <span className="rounded-full bg-rose-50 px-2 py-0.5 text-[9px] font-bold uppercase tracking-wide text-rose-700">Closed</span>}
                        </div>
                        <p className="mt-1 text-xs leading-5 text-slate-500">{step.description}</p>
                        {step.at && <p className="mt-1.5 text-[11px] font-medium text-slate-400">{formatDateTime(step.at)}</p>}
                        {step.state === "done" && !step.at && <p className="mt-1.5 text-[11px] text-slate-400">Completed</p>}
                    </div>
                </li>
            ))}
        </ol>
    );
}

function CitizenGrievanceDetailView({ grievance }) {
    const [resolution, setResolution] = useState(null);
    const [attachments, setAttachments] = useState([]);
    const [loadingDetails, setLoadingDetails] = useState(true);
    const [detailsError, setDetailsError] = useState("");
    const [attachmentError, setAttachmentError] = useState("");
    const [reviewInformation, setReviewInformation] = useState(null);
    const [reviewInformationError, setReviewInformationError] = useState("");
    const [reviewResponse, setReviewResponse] = useState("");
    const [reviewPhoto, setReviewPhoto] = useState(null);
    const [uploadedReviewPhoto, setUploadedReviewPhoto] = useState(null);
    const [uploadingReviewPhoto, setUploadingReviewPhoto] = useState(false);
    const [submittingReviewResponse, setSubmittingReviewResponse] = useState(false);
    const [reviewResponseMessage, setReviewResponseMessage] = useState("");

    const loadDetails = useCallback(async (silent = false) => {
        if (!silent) setLoadingDetails(true);
        setDetailsError("");
        setAttachmentError("");
        setReviewInformationError("");
        const results = await Promise.allSettled([
            api.get("/api/workflow/grievances/" + grievance.id + "/resolution"),
            api.get("/api/workflow/grievances/" + grievance.id + "/attachments"),
            api.get("/api/grievances/" + grievance.id + "/review-information"),
        ]);

        if (results[0].status === "fulfilled") {
            setResolution(results[0].value.data?.resolution || null);
        } else {
            setDetailsError(getErrorMessage(results[0].reason));
        }

        if (results[1].status === "fulfilled") {
            setAttachments(Array.isArray(results[1].value.data) ? results[1].value.data : []);
        } else {
            setAttachmentError(getErrorMessage(results[1].reason));
        }

        if (results[2].status === "fulfilled") {
            setReviewInformation(results[2].value.data || null);
        } else {
            setReviewInformationError(getErrorMessage(results[2].reason));
        }
        if (!silent) setLoadingDetails(false);
    }, [grievance.id]);

    useEffect(() => {
        loadDetails();
        const interval = window.setInterval(() => loadDetails(true), 30000);
        return () => window.clearInterval(interval);
    }, [loadDetails]);

    const uploadReviewPhoto = async () => {
        if (!reviewPhoto) return;
        const formData = new FormData();
        formData.append("file", reviewPhoto);
        formData.append("for_review", "true");
        setUploadingReviewPhoto(true);
        setReviewInformationError("");
        try {
            const result = await api.post("/api/workflow/grievances/" + grievance.id + "/attachments", formData, { headers: { "Content-Type": "multipart/form-data" } });
            setUploadedReviewPhoto(result.data);
            setReviewPhoto(null);
            setReviewResponseMessage("Photo uploaded successfully. Now send your response.");
            await loadDetails(true);
        } catch (err) {
            setReviewInformationError(getErrorMessage(err));
        } finally {
            setUploadingReviewPhoto(false);
        }
    };

    const submitReviewResponse = async (event) => {
        event.preventDefault();
        const responseText = reviewResponse.trim();
        if (responseText.length < 10) {
            setReviewInformationError("Please provide at least 10 characters of useful information.");
            return;
        }
        if (reviewInformation?.require_photo && !uploadedReviewPhoto?.id) {
            setReviewInformationError("The reviewer requested a photo. Upload one before sending your response.");
            return;
        }
        setSubmittingReviewResponse(true);
        setReviewInformationError("");
        setReviewResponseMessage("");
        try {
            const result = await api.post("/api/grievances/" + grievance.id + "/review-response", {
                response: responseText,
                photo_attachment_id: uploadedReviewPhoto?.id || null,
            });
            setReviewInformation((current) => ({
                ...(current || {}),
                requested: true,
                pending: false,
                response: responseText,
                response_attachment_id: uploadedReviewPhoto?.id || null,
                responded_at: result.data.responded_at,
            }));
            setReviewResponse("");
            setReviewResponseMessage(result.data.message || "Your response was sent to the review team.");
        } catch (err) {
            setReviewInformationError(getErrorMessage(err));
        } finally {
            setSubmittingReviewResponse(false);
        }
    };

    const key = normalizeStatus(grievance.status);
    const statusMessage = getStatusMessage(grievance.status, resolution, grievance);
    const meta = getStatusMeta(grievance.status);
    const assignedOfficer = resolution?.assigned_officer_name || (grievance.assigned_officer_id ? "Assigned officer" : "Not assigned yet");
    const department = grievance.department_id
        ? (grievance.departmentName && grievance.departmentName !== "Unassigned" ? grievance.departmentName : "Department assigned")
        : key === "pending_review"
            ? "Pending review by GrievSathi"
            : "Awaiting department assignment";

    return (
        <div className="space-y-6">
            <section className="relative overflow-hidden rounded-[1.75rem] bg-gradient-to-br from-[#637c68] via-[#718b75] to-[#849d83] p-5 text-white shadow-lg shadow-sage/15 sm:p-7">
                <div className="pointer-events-none absolute -right-14 -top-20 h-64 w-64 rounded-full border border-white/10 bg-white/5" />
                <div className="relative z-10">
                    <div className="flex flex-wrap items-start justify-between gap-4">
                        <div>
                            <p className="text-[11px] font-bold uppercase tracking-[0.16em] text-white/75">Grievance tracking</p>
                            <h1 className="mt-2 text-2xl font-extrabold tracking-tight sm:text-3xl">{formatGrievanceId(grievance.id)}</h1>
                            <p className="mt-2 max-w-2xl text-base font-semibold leading-6 text-white sm:text-lg">{grievance.title}</p>
                        </div>
                        <div className="flex flex-wrap items-center gap-2">
                            <StatusBadge status={grievance.status} />
                            <button type="button" onClick={() => loadDetails()} disabled={loadingDetails} aria-label="Refresh grievance progress" title="Refresh progress" className="inline-flex h-10 w-10 items-center justify-center rounded-xl border border-white/25 bg-white/10 text-white transition hover:bg-white/20 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-white active:scale-95 disabled:opacity-60">
                                <RefreshCw size={16} className={loadingDetails ? "animate-spin" : ""} />
                            </button>
                        </div>
                    </div>
                    <p className="mt-5 max-w-3xl rounded-xl border border-white/15 bg-white/10 p-4 text-sm leading-6 text-white/95">{statusMessage}</p>
                    <div className="mt-5 flex flex-wrap items-center gap-3 text-xs text-white/80">
                        <span className="inline-flex items-center gap-1.5"><CalendarDays size={14} /> Submitted {formatDate(grievance.created_at, "date unavailable")}</span>
                        <span className="h-1 w-1 rounded-full bg-white/60" />
                        <span className="inline-flex items-center gap-1.5"><FileText size={14} /> {meta.label}</span>
                        {(resolution?.updated_at || grievance.updated_at) && <span className="inline-flex items-center gap-1.5"><RefreshCw size={12} /> Updated {formatDateTime(resolution?.updated_at || grievance.updated_at)}</span>}
                        {grievance.demoOverride && <span className="rounded-full bg-white/15 px-2 py-1">Local demo status</span>}
                    </div>
                </div>
            </section>

            {grievance.is_sensitive && (
                <Notice tone="warn" title="Sensitive grievance">
                    This complaint is being handled under additional privacy and review rules.
                </Notice>
            )}

            {reviewInformationError && <Notice tone="error">{reviewInformationError}</Notice>}
            {reviewResponseMessage && <Notice tone="success">{reviewResponseMessage}</Notice>}
            {reviewInformation?.requested && (
                <section className="rounded-2xl border border-amber-200 bg-amber-50/70 p-5 shadow-sm sm:p-6">
                    <div className="flex items-start gap-3">
                        <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-amber-100 text-amber-800">
                            <FileText size={19} />
                        </span>
                        <div className="min-w-0 flex-1">
                            <h2 className="text-base font-bold text-amber-950">Additional information requested</h2>
                            <p className="mt-1 text-xs leading-5 text-amber-900/75">
                                The System Admin needs the information below to continue reviewing your grievance.
                            </p>
                            <div className="mt-3 rounded-xl border border-amber-200 bg-white/80 p-3 text-sm leading-6 text-slate-700">
                                {reviewInformation.request_note}
                            </div>
                            {reviewInformation.pending ? (
                                <form onSubmit={submitReviewResponse} className="mt-4 space-y-3">
                                    <label className="block text-sm font-semibold text-slate-800">
                                        Your response
                                        <textarea
                                            value={reviewResponse}
                                            onChange={(event) => setReviewResponse(event.target.value)}
                                            minLength={10}
                                            maxLength={3000}
                                            rows={4}
                                            required
                                            placeholder="Please provide the requested details. Avoid sharing passwords or unrelated sensitive information."
                                            className="mt-1 w-full rounded-xl border border-amber-200 bg-white px-3 py-3 text-sm font-normal text-slate-700 outline-none transition focus:border-amber-400 focus:ring-4 focus:ring-amber-100"
                                        />
                                    </label>
                                    {reviewInformation.require_photo && (
                                        <div className="rounded-xl border border-amber-200 bg-white p-3">
                                            <p className="text-sm font-semibold text-slate-800">Photo requested by the reviewer</p>
                                            <p className="mt-1 text-xs text-slate-500">Choose a recent JPG, PNG or WEBP photo (maximum 5 MB). On mobile, you can use the camera.</p>
                                            <input type="file" accept="image/jpeg,image/png,image/webp" capture="environment" onChange={(event) => { setReviewPhoto(event.target.files?.[0] || null); setUploadedReviewPhoto(null); }} className="mt-3 block w-full text-xs text-slate-600" />
                                            <button type="button" onClick={uploadReviewPhoto} disabled={!reviewPhoto || uploadingReviewPhoto} className="mt-2 rounded-lg bg-amber-100 px-3 py-2 text-xs font-bold text-amber-900 disabled:opacity-50">{uploadingReviewPhoto ? "Uploading…" : "Upload photo"}</button>
                                            {uploadedReviewPhoto && <p className="mt-2 text-xs font-semibold text-emerald-700">Uploaded: {uploadedReviewPhoto.file_name}</p>}
                                        </div>
                                    )}
                                    <div className="flex flex-wrap items-center justify-between gap-3">
                                        <p className="text-[11px] text-amber-900/70">Your response will be visible to the authorized review team.</p>
                                        <button
                                            type="submit"
                                            disabled={submittingReviewResponse || reviewResponse.trim().length < 10 || (reviewInformation.require_photo && !uploadedReviewPhoto?.id)}
                                            className="inline-flex items-center gap-2 rounded-xl bg-amber-800 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-amber-900 disabled:cursor-not-allowed disabled:opacity-50"
                                        >
                                            <Send size={15} /> {submittingReviewResponse ? "Sending…" : "Send response"}
                                        </button>
                                    </div>
                                </form>
                            ) : (
                                <div className="mt-4 rounded-xl border border-emerald-200 bg-emerald-50 p-3">
                                    <p className="text-xs font-bold text-emerald-800">Your response has been sent</p>
                                    <p className="mt-1 whitespace-pre-wrap text-sm leading-6 text-slate-700">{reviewInformation.response}</p>
                                    {reviewInformation.responded_at && <p className="mt-2 text-[11px] text-slate-500">Sent {formatDateTime(reviewInformation.responded_at)}</p>}
                                </div>
                            )}
                        </div>
                    </div>
                </section>
            )}

            <section className="grid gap-3 sm:grid-cols-2 xl:grid-cols-5">
                <MetaItem icon={CalendarDays} label="Submitted on" value={formatDate(grievance.created_at)} helper="Date your complaint was received" />
                <MetaItem icon={Building2} label="Responsible department" value={department} helper="Based on the selected service category" />
                <MetaItem icon={UserRound} label="Assigned officer" value={assignedOfficer} helper={resolution?.assigned_officer_name ? "Officer assigned to your grievance" : "Shown when an officer is assigned"} />
                <MetaItem icon={Timer} label="Target resolution" value={formatDate(grievance.sla_due_at, "Not set yet")} helper={grievance.sla_days_snapshot ? String(grievance.sla_days_snapshot) + " day service target" : "The target date is not available yet"} />
                <MetaItem icon={BadgeCheck} label="Service category" value={grievance.categoryName} helper={grievance.subcategory || "Official category"} />
            </section>

            <div className="grid gap-5 xl:grid-cols-[minmax(0,1.25fr)_minmax(320px,.75fr)]">
                <section className="space-y-5">
                    <div className="rounded-2xl border border-beige/80 bg-white p-5 shadow-sm sm:p-6">
                        <div className="flex items-center gap-3">
                            <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-sage-light/15 text-sage"><FileText size={19} /></span>
                            <div>
                                <h2 className="text-base font-bold text-slate-900">Your complaint</h2>
                                <p className="text-xs text-slate-500">The information you shared with GrievSathi.</p>
                            </div>
                        </div>
                        <p className="mt-5 whitespace-pre-wrap break-words text-sm leading-7 text-slate-700">{grievance.description}</p>
                        <div className="mt-5 flex items-start gap-3 border-t border-slate-100 pt-4">
                            <MapPin size={17} className="mt-0.5 shrink-0 text-sage" />
                            <div>
                                <p className="text-[10px] font-bold uppercase tracking-wider text-slate-400">Reported location</p>
                                <p className="mt-1 text-sm font-semibold text-slate-800">{grievance.location || "Not provided"}</p>
                            </div>
                        </div>
                        <div className="mt-4 flex flex-wrap items-center gap-2">
                            <PriorityBadge priority={grievance.priority} />
                            {grievance.is_sensitive && <SensitiveBadge />}
                            {grievance.requires_human_review && <span className="rounded-full bg-amber-50 px-2.5 py-1 text-[10px] font-semibold text-amber-700">Additional review required</span>}
                        </div>
                    </div>

                    <div className="rounded-2xl border border-beige/80 bg-white p-5 shadow-sm sm:p-6">
                        <div className="flex items-center gap-3">
                            <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-sage-light/15 text-sage"><FileImage size={19} /></span>
                            <div>
                                <h2 className="text-base font-bold text-slate-900">Photos you submitted</h2>
                                <p className="text-xs text-slate-500">Evidence photos attached to your original complaint.</p>
                            </div>
                        </div>
                        {attachmentError && <div className="mt-4"><Notice tone="error">{attachmentError}</Notice></div>}
                        {loadingDetails ? (
                            <p className="mt-4 text-xs text-slate-500">Loading your photos…</p>
                        ) : attachments.length ? (
                            <div className="mt-4 grid gap-3 sm:grid-cols-2">
                                {attachments.map((photo) => <EvidencePhoto key={photo.id} photo={photo} />)}
                            </div>
                        ) : (
                            <div className="mt-4 rounded-xl bg-slate-50 p-4 text-xs leading-5 text-slate-500">
                                No evidence photos were attached when this grievance was submitted.
                            </div>
                        )}
                    </div>

                    {detailsError && <Notice tone="warn">{detailsError}</Notice>}
                </section>

                <aside className="space-y-5">
                    <section className="rounded-2xl border border-beige/80 bg-white p-5 shadow-sm sm:p-6">
                        <div className="mb-5 flex items-center gap-3">
                            <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-sage-light/15 text-sage"><Clock3 size={19} /></span>
                            <div>
                                <h2 className="text-base font-bold text-slate-900">Grievance progress</h2>
                                <p className="text-xs text-slate-500">Follow each stage until resolution.</p>
                            </div>
                        </div>
                        <ProgressTimeline status={grievance.status} grievance={grievance} resolution={resolution} />
                        {loadingDetails && <p className="mt-3 text-[11px] text-slate-400">Refreshing assignment and resolution details…</p>}
                    </section>

                    <section className="rounded-2xl border border-sage/15 bg-sage-light/10 p-4">
                        <div className="flex items-start gap-3">
                            <ShieldCheck size={19} className="mt-0.5 shrink-0 text-sage" />
                            <div>
                                <p className="text-sm font-semibold text-slate-800">Your grievance is protected</p>
                                <p className="mt-1 text-xs leading-5 text-slate-600">Status and workflow details are loaded from the GrievSathi backend. Sensitive complaints follow additional privacy checks.</p>
                            </div>
                        </div>
                    </section>

                    <Link to="/citizen/notifications" className="group flex items-center justify-between rounded-xl border border-beige/80 bg-white p-4 text-sm font-semibold text-slate-700 transition hover:border-sage/40 hover:bg-sage-light/5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sage">
                        <span className="inline-flex items-center gap-2"><Clock3 size={16} className="text-sage" /> View grievance notifications</span>
                        <ArrowRight size={16} className="transition group-hover:translate-x-1" />
                    </Link>
                </aside>
            </div>
        </div>
    );
}

export default CitizenGrievanceDetailView;
