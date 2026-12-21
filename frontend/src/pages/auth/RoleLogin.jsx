import { useState } from "react";
import { Link, Navigate, useNavigate, useParams } from "react-router-dom";
import { GoogleLogin } from "@react-oauth/google";
import { ArrowLeft, ShieldCheck } from "lucide-react";
import AuthLayout from "../../components/layout/AuthLayout";
import Notice from "../../components/common/Notice";
import PasswordInput from "../../components/common/PasswordInput";
import { useAuth } from "../../context/AuthContext";
import { ROLE_HOME } from "../../config/constants";

const CONFIG = {
  citizen: { title: "Citizen Login", subtitle: "Sign in to submit and track your grievances.", description: "Use your verified Google account to continue." },
  admin: { title: "System Admin Login", subtitle: "Authorized platform administration access.", description: "Use your administrator email and password." },
  "department-admin": { title: "Department Admin Login", subtitle: "Access your assigned department workspace.", description: "Use the official credentials provided by your System Admin." },
  officer: { title: "Officer Login", subtitle: "Access grievances assigned to you.", description: "Use the official credentials provided by your department." },
};
const ROLE_VALUE = { citizen: "citizen", admin: "system_admin", "department-admin": "department_admin", officer: "officer" };

function RoleLogin() {
  const { role: routeRole } = useParams();
  const config = CONFIG[routeRole];
  const expectedRole = ROLE_VALUE[routeRole];
  const isCitizen = routeRole === "citizen";
  const { user, googleLogin, staffLogin } = useAuth();
  const navigate = useNavigate();

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  if (!config || !expectedRole) return <Navigate to="/login" replace />;
  if (user) return <Navigate to={ROLE_HOME[user.role] || "/login"} replace />;

  const showError = (err, fallback) => setError(err.response?.data?.detail || err.message || fallback);

  const handleGoogleSuccess = async (credentialResponse) => {
    setError("");
    setLoading(true);
    try {
      if (!credentialResponse.credential) throw new Error("Google did not return a credential.");
      const account = await googleLogin(credentialResponse.credential);
      if (account.role !== expectedRole) throw new Error("This account does not have access to the selected login.");
      navigate(ROLE_HOME[account.role] || "/login", { replace: true });
    } catch (err) {
      showError(err, "Google login failed. Please try again.");
    } finally {
      setLoading(false);
    }
  };

  const handleStaffLogin = async (event) => {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      const result = await staffLogin({ email, password, expectedRole });
      const account = result.account || result;
      if (account.role !== expectedRole) throw new Error("This account does not have access to the selected login.");
      navigate(ROLE_HOME[account.role] || "/login", { replace: true });
    } catch (err) {
      showError(err, "Unable to sign in. Please try again.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthLayout
      title={config.title}
      subtitle={config.subtitle}
    >
      <div className="space-y-5">
        <Link to="/login" className="inline-flex items-center gap-2 text-sm font-medium text-slate-500 hover:text-sage"><ArrowLeft size={16} /> Change account type</Link>
        {error && <Notice tone="error">{error}</Notice>}

        {isCitizen ? (
          <div className="space-y-4">
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-800"><ShieldCheck size={18} className="text-sage" /> Secure citizen access</div>
              <p className="mt-2 text-sm text-slate-600">{config.description}</p>
            </div>
            <div className="flex justify-center">
              {loading ? <p className="text-sm text-slate-500">Signing you in...</p> : <GoogleLogin onSuccess={handleGoogleSuccess} onError={() => setError("Google sign-in failed. Please try again.")} useOneTap={false} />}
            </div>
          </div>
        ) : (
          <form onSubmit={handleStaffLogin} className="space-y-4">
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
              <p className="text-sm text-slate-600">{config.description}</p>
            </div>
            <div>
              <label className="mb-1.5 block text-sm font-medium text-slate-700">Official email address</label>
              <input type="email" autoComplete="username" required value={email} onChange={(event) => setEmail(event.target.value)} placeholder="name@department.gov" className="w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-sage" />
            </div>
            <PasswordInput label="Password" value={password} onChange={(event) => setPassword(event.target.value)} autoComplete="current-password" placeholder="Your account password" />
            <button type="submit" disabled={loading} className="w-full rounded-xl bg-sage px-4 py-3 text-sm font-semibold text-white disabled:opacity-60">{loading ? "Signing in..." : "Continue"}</button>
            <p className="text-xs leading-5 text-slate-500">Staff accounts are created by the System Admin. Use your invitation link to activate your account.</p>
          </form>
        )}

      </div>
    </AuthLayout>
  );
}

export default RoleLogin;
