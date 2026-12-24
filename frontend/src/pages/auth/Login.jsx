import { Link, Navigate } from "react-router-dom";
import { UserRound, ShieldCheck, Building2, ClipboardList, ArrowRight } from "lucide-react";
import AuthLayout from "../../components/layout/AuthLayout";
import { useAuth } from "../../context/AuthContext";
import { ROLE_HOME } from "../../config/constants";
import { useLocale } from "../../context/LocaleContext";

const LOGIN_OPTIONS = [
  { path: "/login/citizen", title: "Citizen", description: "Report a public issue and track your grievances.", icon: UserRound, tone: "bg-blue-50 text-blue-700" },
  { path: "/login/admin", title: "System Admin", description: "Manage the platform, departments and staff accounts.", icon: ShieldCheck, tone: "bg-violet-50 text-violet-700" },
  { path: "/login/department-admin", title: "Department Admin", description: "Manage your department's grievance queue and officers.", icon: Building2, tone: "bg-amber-50 text-amber-700" },
  { path: "/login/officer", title: "Officer", description: "View assigned grievances and update their progress.", icon: ClipboardList, tone: "bg-emerald-50 text-emerald-700" },
];

function Login() {
  const { user, isLoading } = useAuth();
  const { t } = useLocale();
  if (isLoading) return <div className="flex min-h-screen items-center justify-center text-sm text-slate-500">{t("Loading...")}</div>;
  if (user) return <Navigate to={ROLE_HOME[user.role] || "/login"} replace />;

  return (
    <AuthLayout title="Choose your login" subtitle="Select the account type you want to use to continue to GrievSathi.">
      <div className="space-y-3">
        {LOGIN_OPTIONS.map(({ path, title, description, icon: Icon, tone }) => (
          <Link key={path} to={path} className="group flex items-center gap-4 rounded-2xl border border-slate-200 bg-white p-4 transition duration-200 hover:-translate-y-0.5 hover:border-sage hover:shadow-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sage focus-visible:ring-offset-2 active:scale-[0.99] motion-reduce:transition-none">
            <span className={`flex h-12 w-12 shrink-0 items-center justify-center rounded-xl ${tone}`}><Icon size={22} /></span>
            <span className="min-w-0 flex-1">
              <span className="block font-semibold text-slate-800">{t(title)}</span>
              <span className="mt-1 block text-xs leading-5 text-slate-500">{t(description)}</span>
            </span>
            <ArrowRight size={18} className="shrink-0 text-slate-400 transition group-hover:translate-x-1 group-hover:text-sage" />
          </Link>
        ))}
      </div>
      <p className="mt-5 text-center text-xs leading-5 text-slate-500">{t("Staff accounts are created by the System Admin. If you are an official, use the login page matching your assigned role.")}</p>
    </AuthLayout>
  );
}

export default Login;
