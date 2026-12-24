import { NavLink, useNavigate } from "react-router-dom";
import { LogOut, X } from "lucide-react";
import { NAVIGATION } from "../../config/navigation";
import { ROLE_LABEL } from "../../config/constants";
import { useAuth } from "../../context/AuthContext";
import { useLocale } from "../../context/LocaleContext";

function Sidebar({ sidebarOpen, setSidebarOpen }) {
    const { user, logout } = useAuth();
    const navigate = useNavigate();
    const { t } = useLocale();
    const items = NAVIGATION[user.role] || [];

    const handleLogout = () => {
        logout();
        navigate("/login", { replace: true });
    };

    return (
        <>
            {sidebarOpen && (
                <div
                    className="fixed inset-0 z-40 bg-black/30 lg:hidden"
                    onClick={() => setSidebarOpen(false)}
                />
            )}

            <aside
                className={`fixed inset-y-0 left-0 z-50 flex w-72 flex-col border-r border-beige bg-white transition-transform duration-300 lg:translate-x-0 ${sidebarOpen ? "translate-x-0" : "-translate-x-full"
                    }`}
            >
                <div className="flex h-20 items-center justify-between border-b border-beige px-6">
                    <div>
                        <h1 className="text-2xl font-bold text-sage">GrievSathi</h1>
                        <p className="text-xs text-slate-500">{t("Smart Grievance Platform")}</p>
                    </div>

                    <button
                        className="rounded-lg p-2 transition hover:bg-cream focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sage focus-visible:ring-offset-2 active:scale-95 lg:hidden"
                        aria-label="Close menu"
                        onClick={() => setSidebarOpen(false)}
                    >
                        <X size={22} />
                    </button>
                </div>

                <div className="flex-1 overflow-y-auto px-5 py-7">
                    <p className="mb-4 px-3 text-xs font-semibold uppercase tracking-wider text-slate-400">
                        {t(ROLE_LABEL[user.role])} {t("Menu")}
                    </p>

                    <nav className="space-y-2">
                        {items.map((item) => {
                            const Icon = item.icon;
                            return (
                                <NavLink
                                    key={item.to}
                                    to={item.to}
                                    end={item.end}
                                    onClick={() => setSidebarOpen(false)}
                                    className={({ isActive }) =>
                                        `flex w-full items-center gap-3 rounded-xl px-4 py-3 text-left text-sm font-medium transition duration-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sage focus-visible:ring-offset-2 active:scale-[0.99] ${isActive
                                            ? "bg-sage text-white shadow-sm"
                                            : "text-slate-600 hover:bg-cream hover:text-sage"
                                        }`
                                    }
                                >
                                    <Icon size={19} />
                                    {t(item.name)}
                                </NavLink>
                            );
                        })}
                    </nav>
                </div>

                <div className="border-t border-beige p-5">
                    <button
                        onClick={handleLogout}
                        className="flex w-full items-center gap-3 rounded-xl px-4 py-3 text-sm text-slate-600 transition duration-200 hover:bg-cream hover:text-sage focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sage focus-visible:ring-offset-2 active:scale-[0.99]"
                    >
                        <LogOut size={19} />
                        {t("Logout")}
                    </button>
                </div>
            </aside>
        </>
    );
}

export default Sidebar;
