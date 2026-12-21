import { useEffect, useState } from "react";
import { CheckCircle2 } from "lucide-react";
import api from "../../services/api";
import Card from "../common/Card";
import Button from "../common/Button";
import Notice from "../common/Notice";
import { Textarea } from "../common/FormFields";
import { getErrorMessage } from "../../utils/errors";


function ProofPhoto({ photo }) {
    const [src, setSrc] = useState("");
    const [error, setError] = useState("");

    useEffect(() => {
        let active = true;
        let objectUrl = "";
        api.get(`/api/workflow/photos/${photo.id}`, { responseType: "blob" })
            .then((response) => {
                objectUrl = URL.createObjectURL(response.data);
                if (active) setSrc(objectUrl);
            })
            .catch(() => {
                if (active) setError("Unable to load proof photo.");
            });
        return () => {
            active = false;
            if (objectUrl) URL.revokeObjectURL(objectUrl);
        };
    }, [photo.id]);

    return (
        <div className="overflow-hidden rounded-xl border border-beige">
            {src ? <img src={src} alt={`${photo.photo_type} work evidence`} className="h-56 w-full object-cover" /> :
                <div className="flex h-56 items-center justify-center bg-cream text-xs text-slate-500">{error || "Loading photo…"}</div>}
            <p className="p-3 text-sm font-semibold capitalize">{photo.photo_type}-work photo</p>
        </div>
    );
}


function ResolutionReviewPanel({ grievanceId, role = "citizen", onConfirmed, onApproved }) {
    const [resolution, setResolution] = useState(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState("");
    const [feedback, setFeedback] = useState("");
    const [confirming, setConfirming] = useState(false);
    const [reviewNote, setReviewNote] = useState("");
    const [success, setSuccess] = useState("");

    const reload = async () => {
        setLoading(true);
        setError("");
        try {
            const response = await api.get(`/api/workflow/grievances/${grievanceId}/resolution`);
            setResolution(response.data.resolution);
        } catch (err) {
            setError(getErrorMessage(err));
        } finally {
            setLoading(false);
        }
    };

    useEffect(() => {
        reload();
        const interval = window.setInterval(reload, 20000);
        return () => window.clearInterval(interval);
    }, [grievanceId]);

    const confirm = async () => {
        setConfirming(true);
        setError("");
        setSuccess("");
        try {
            const response = await api.post(`/api/workflow/grievances/${grievanceId}/confirm`, {
                feedback: feedback.trim() || null,
            });
            setResolution(response.data);
            setSuccess("You confirmed that the grievance has been resolved. The department and officer have been notified.");
            onConfirmed?.();
        } catch (err) {
            setError(getErrorMessage(err));
        } finally {
            setConfirming(false);
        }
    };

    const approve = async () => {
        setConfirming(true);
        setError("");
        setSuccess("");
        try {
            const response = await api.post(`/api/workflow/grievances/${grievanceId}/approve-resolution`, {
                review_note: reviewNote.trim() || null,
            });
            setResolution(response.data);
            setSuccess("Department approval recorded. The citizen has been notified to review the evidence.");
            onApproved?.();
        } catch (err) {
            setError(getErrorMessage(err));
        } finally {
            setConfirming(false);
        }
    };

    if (loading || !resolution) {
        return error ? <Notice tone="error">{error}</Notice> : null;
    }
    if (!["awaiting_department", "awaiting_citizen", "resolved"].includes(resolution.status)) return null;

    return (
        <Card
            title={role === "department_admin" ? "Department evidence review" : "Review resolution"}
            subtitle="Review the officer's completion message and any attached before-and-after photos."
        >
            {success && <Notice tone="success">{success}</Notice>}
            {resolution.status === "awaiting_department" && role === "citizen" && (
                <Notice tone="info">The officer submitted the work proof. The department must review it before you can confirm the resolution.</Notice>
            )}
            {resolution.status === "resolved" && !success && (
                <Notice tone="success">This grievance has been confirmed as resolved.</Notice>
            )}
            {resolution.department_approved_at && (
                <Notice tone="success">Department approval recorded on {new Date(resolution.department_approved_at).toLocaleString()}.</Notice>
            )}
            <div className="rounded-xl bg-cream p-4">
                <p className="text-xs text-slate-500">Officer's completion message</p>
                <p className="mt-2 whitespace-pre-wrap text-sm leading-6 text-slate-800">{resolution.resolution_message}</p>
                <div className="mt-3 grid gap-2 text-xs text-slate-500 sm:grid-cols-2">
                    <p>Work started: {resolution.start_at ? new Date(resolution.start_at).toLocaleString() : "—"}</p>
                    <p>Work completed: {resolution.completed_at ? new Date(resolution.completed_at).toLocaleString() : "—"}</p>
                    <p className="sm:col-span-2">Completed by: {resolution.completed_by || "Assigned officer"}</p>
                </div>
            </div>

            {resolution.photos?.length > 0 ? (
                <div className="mt-5 grid gap-4 md:grid-cols-2">
                    {resolution.photos.map((photo) => <ProofPhoto key={photo.id} photo={photo} />)}
                </div>
            ) : (
                <Notice tone="info">
                    The officer did not upload photos. Photos are optional; review the completion description before approving.
                </Notice>
            )}

            {resolution.citizen_feedback && (
                <div className="mt-4 rounded-xl border border-beige p-4">
                    <p className="text-xs font-semibold text-slate-500">Citizen feedback</p>
                    <p className="mt-1 whitespace-pre-wrap text-sm text-slate-700">{resolution.citizen_feedback}</p>
                </div>
            )}

            {resolution.status === "awaiting_department" && role === "department_admin" && (
                <div className="mt-5 space-y-4 border-t border-beige pt-5">
                    <Textarea
                        label="Department review note (optional)"
                        rows={3}
                        value={reviewNote}
                        onChange={(event) => setReviewNote(event.target.value)}
                        placeholder="Add a note for the audit record."
                    />
                    {error && <Notice tone="error">{error}</Notice>}
                    <div className="flex justify-end">
                        <Button icon={CheckCircle2} onClick={approve} loading={confirming}>
                            Approve completion evidence
                        </Button>
                    </div>
                </div>
            )}

            {resolution.status === "awaiting_citizen" && role === "citizen" && (
                <div className="mt-5 space-y-4 border-t border-beige pt-5">
                    <Textarea
                        label="Feedback (optional)"
                        rows={3}
                        value={feedback}
                        onChange={(event) => setFeedback(event.target.value)}
                        placeholder="Share any feedback about the completed work."
                    />
                    {error && <Notice tone="error">{error}</Notice>}
                    <div className="flex flex-wrap items-center justify-between gap-3">
                        <p className="text-xs text-slate-500">Confirm only after reviewing the evidence.</p>
                        <Button icon={CheckCircle2} onClick={confirm} loading={confirming}>
                            Confirm grievance is resolved
                        </Button>
                    </div>
                </div>
            )}
        </Card>
    );
}

export default ResolutionReviewPanel;
