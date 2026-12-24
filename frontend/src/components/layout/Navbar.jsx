import { Link, useLocation } from "react-router-dom";
import { Bell, Menu } from "lucide-react";
import { getPageTitle } from "../../config/navigation";
import { ROLE_LABEL } from "../../config/constants";
import { useAuth } from "../../context/AuthContext";
import { useNotifications } from "../../context/NotificationContext";
import { useLocale, LanguageSwitcher } from "../../context/LocaleContext";

const WELCOME = {
    citizen: "Welcome to your citizen portal",
    department_admin: "Department administration workspace",
    officer: "Officer workspace",
    system_admin: "System administration console",
};

const NOTIFICATION_HOME = {
    citizen: "/citizen/notifications",
    department_admin: "/department-admin/notifications",
    officer: "/officer/notifications",
    system_admin: "/admin/notifications",
};

function Navbar({ setSidebarOpen }) {
    const { user } = useAuth();
    const { unreadCount } = useNotifications();
    const { pathname } = useLocation();
    const { t } = useLocale();

    return (
        <header className="sticky top-0 z-30 flex h-20 items-center justify-between border-b border-beige bg-cream/95 px-5 backdrop-blur sm:px-8">
            <div className="flex items-center gap-3">
                <button
                    className="rounded-lg p-2 transition hover:bg-white focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sage focus-visible:ring-offset-2 active:scale-95 lg:hidden"
                    aria-label="Open menu"
                    onClick={() => setSidebarOpen(true)}
                >
                    <Menu size={23} />
                </button>

                <div>
                    <h2 className="text-lg font-semibold">{t(getPageTitle(user.role, pathname))}</h2>
                    <p className="hidden text-xs text-slate-500 sm:block">{t(WELCOME[user.role])}</p>
                </div>
            </div>

            <div className="flex items-center gap-2 sm:gap-4">
                <LanguageSwitcher />
                <Link
                    to={NOTIFICATION_HOME[user.role] || "/"}
                    aria-label={`Notifications${unreadCount ? `, ${unreadCount} unread` : ""}`}
                    className="relative rounded-full bg-white p-2.5 text-sage shadow-sm transition duration-200 hover:-translate-y-0.5 hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sage focus-visible:ring-offset-2 active:scale-95"
                >
                    <Bell size={19} />
                    {unreadCount > 0 && (
                        <span className="absolute -right-0.5 -top-0.5 flex h-4 min-w-4 items-center justify-center rounded-full bg-red-500 px-1 text-[10px] font-bold text-white">
                            {unreadCount}
                        </span>
                    )}
                </Link>

                <div className="flex items-center gap-3 border-l border-beige pl-4">
                    <div className="hidden text-right sm:block">
                        <p className="text-sm font-semibold">{user.fullName}</p>
                        <p className="text-xs text-slate-500">{t(ROLE_LABEL[user.role])}</p>
                    </div>

                    <div className="flex h-10 w-10 items-center justify-center rounded-full bg-sage text-sm font-bold text-white">
                        {user.fullName?.charAt(0).toUpperCase()}
                    </div>
                </div>
            </div>
        </header>
    );
}

export default Navbar;
