import DemoBadge from "../common/DemoBadge";

function StatCard({ title, value, detail, icon: Icon, tone = "sage", demo = false }) {
    const tones = {
        sage: "bg-sage-light/30 text-sage",
        amber: "bg-amber-50 text-amber-600",
        blue: "bg-blue-50 text-blue-600",
        red: "bg-red-50 text-red-600",
    };

    return (
        <div className="group rounded-2xl border border-beige bg-white p-5 shadow-sm transition duration-200 hover:-translate-y-0.5 hover:border-sage/40 hover:shadow-md motion-reduce:transition-none">
            <div className="flex items-center justify-between">
                <div className={`rounded-xl p-3 transition-transform duration-200 group-hover:-translate-y-0.5 ${tones[tone]}`}>
                    <Icon size={21} />
                </div>
                {demo && <DemoBadge label="Demo" />}
            </div>
            <p className="mt-5 text-3xl font-bold text-slate-800">{value}</p>
            <p className="mt-1 text-sm font-semibold text-slate-800">{title}</p>
            {detail && <p className="mt-1 text-xs text-slate-500">{detail}</p>}
        </div>
    );
}

export default StatCard;
