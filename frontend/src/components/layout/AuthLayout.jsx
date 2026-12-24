import { ShieldCheck, Clock, Sparkles } from "lucide-react";
import { useLocale, LanguageSwitcher } from "../../context/LocaleContext";

const POINTS = [
    { icon: ShieldCheck, text: "Policy-driven routing to the right department" },
    { icon: Clock, text: "Transparent tracking with SLA visibility" },
    { icon: Sparkles, text: "AI-assisted grievance processing" },
];

// Split-screen shell shared by authentication pages.
function AuthLayout({ title, subtitle, children }) {
    const { t } = useLocale();
    return (
        <div className="grid min-h-screen bg-cream lg:grid-cols-2">
            <aside className="relative hidden overflow-hidden bg-sage p-12 text-white lg:flex lg:flex-col lg:justify-between">
                <div className="relative z-10">
                    <h1 className="text-3xl font-bold">GrievSathi</h1>
                    <p className="mt-1 text-sm text-white/80">{t("Smart Grievance Redressal Platform")}</p>
                </div>

                <div className="relative z-10 max-w-md">
                    <h2 className="text-4xl font-bold leading-tight">
                        {t("Your voice matters.")}
                        <br />
                        {t("We're here to help.")}
                    </h2>
                    <p className="mt-4 text-sm leading-6 text-white/80">
                        {t("Report public issues, follow every step of the resolution, and hold departments accountable — all in one place.")}
                    </p>
                    <ul className="mt-8 space-y-4">
                        {POINTS.map(({ icon: Icon, text }) => (
                            <li key={t(text)} className="flex items-center gap-3 text-sm">
                                <span className="rounded-lg bg-white/15 p-2">
                                    <Icon size={18} />
                                </span>
                                {t(text)}
                            </li>
                        ))}
                    </ul>
                </div>

                <p className="relative z-10 text-xs text-white/70">HackFusion 4.0 · © 2026 GrievSathi</p>

                <div className="absolute -right-24 -top-24 h-80 w-80 rounded-full bg-white/10" />
                <div className="absolute -bottom-32 left-10 h-80 w-80 rounded-full bg-white/10" />
            </aside>

            <main className="relative flex items-center justify-center px-5 pb-5 pt-24 sm:p-10 sm:pt-24">
                <div className="absolute right-5 top-5 z-20 sm:right-8 sm:top-8"><LanguageSwitcher /></div>
                <div className="ui-dialog-enter w-full max-w-md">
                    <h1 className="mb-6 text-2xl font-bold text-sage lg:hidden">GrievSathi</h1>
                    <h2 className="text-2xl font-bold text-slate-800">{t(title)}</h2>
                    <p className="mt-1.5 text-sm text-slate-500">{t(subtitle)}</p>
                    <div className="mt-6">{children}</div>
                </div>
            </main>
        </div>
    );
}

export default AuthLayout;
