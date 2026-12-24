import { AlertTriangle, CheckCircle2, Info, CircleAlert } from "lucide-react";

const TONES = {
    info: { box: "border-sky-200 bg-sky-50 text-sky-800", icon: Info },
    warn: { box: "border-amber-200 bg-amber-50 text-amber-800", icon: AlertTriangle },
    success: { box: "border-green-200 bg-green-50 text-green-800", icon: CheckCircle2 },
    error: { box: "border-red-200 bg-red-50 text-red-700", icon: CircleAlert },
};

function Notice({ tone = "info", title, children, className = "" }) {
    const { box, icon: Icon } = TONES[tone];
    return (
        <div role={tone === "error" ? "alert" : "status"} aria-live={tone === "error" ? "assertive" : "polite"} className={`flex gap-3 rounded-xl border p-4 text-sm ${box} ${className}`}>
            <Icon size={18} className="mt-0.5 shrink-0" />
            <div className="min-w-0">
                {title && <p className="font-semibold">{title}</p>}
                <div className={title ? "mt-0.5 text-[13px] leading-5" : "leading-5"}>{children}</div>
            </div>
        </div>
    );
}

export default Notice;
