import { isResolved } from "./status";

const DAY_MS = 24 * 60 * 60 * 1000;

// SLA tracking uses the grievance creation timestamp returned by GrievanceResponse.
// If either timestamp or the category SLA is missing, do not fabricate a due date.
export function getSlaInfo(grievance) {
    const slaDays = grievance.slaDays ?? null;
    if (!grievance.created_at || !slaDays) {
        return { available: false, slaDays };
    }

    const due = new Date(new Date(grievance.created_at).getTime() + slaDays * DAY_MS);
    const resolved = isResolved(grievance.statusKey);
    const end =
        resolved && grievance.updated_at ? new Date(grievance.updated_at) : new Date();
    const remaining = due.getTime() - end.getTime();
    const daysLeft = Math.ceil(remaining / DAY_MS);

    let state;
    if (resolved) state = remaining >= 0 ? "met" : "breached";
    else if (remaining < 0) state = "breached";
    else if (daysLeft <= 1) state = "at_risk";
    else state = "on_track";

    return { available: true, slaDays, due, daysLeft, state };
}

export function computeSlaSummary(grievances) {
    const summary = { available: false, tracked: 0, met: 0, breached: 0, atRisk: 0, onTrack: 0 };
    grievances.forEach((g) => {
        const info = getSlaInfo(g);
        if (!info.available) return;
        summary.available = true;
        summary.tracked += 1;
        if (info.state === "met") summary.met += 1;
        else if (info.state === "breached") summary.breached += 1;
        else if (info.state === "at_risk") summary.atRisk += 1;
        else summary.onTrack += 1;
    });
    return summary;
}
