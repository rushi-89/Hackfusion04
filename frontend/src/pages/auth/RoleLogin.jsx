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
  "department-admin": { title: "Department Admin Login", subtitle: "Access your assigned department workspace.", description: "Use the official credentials provided by your System Admin and authenticator." },
  officer: { title: "Officer Login", subtitle: "Access grievances assigned to you.", description: "Use the official credentials provided by your department and authenticator." },
};
const ROLE_VALUE = { citizen: "citizen", admin: "system_admin", "department-admin": "department_admin", officer: "officer" };

function RoleLogin() {
  const { role: routeRole } = useParams();
  const config = CONFIG[routeRole];
  const expectedRole = ROLE_VALUE[routeRole];
  const isCitizen = routeRole === "citizen";
  const { user, googleLogin, citizenEmailLogin, requestCitizenEmailCode, verifyCitizenEmailCode, staffLogin, setupStaffMfa, confirmStaffMfa, verifyStaffMfa } = useAuth();
  const navigate = useNavigate();

  const [stage, setStage] = useState("credentials");
  const [citizenMode, setCitizenMode] = useState("login");
  const [citizenCode, setCitizenCode] = useState("");
  const [citizenName, setCitizenName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [setupToken, setSetupToken] = useState("");
  const [mfaToken, setMfaToken] = useState("");
  const [secret, setSecret] = useState("");
  const [qrCode, setQrCode] = useState("");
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

  const handleCitizenEmailLogin = async (event) => {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      const account = await citizenEmailLogin({ email, password });
      if (account.role !== "citizen") throw new Error("This account is not a citizen account.");
      navigate(ROLE_HOME.citizen, { replace: true });
    } catch (err) {
      showError(err, "Unable to sign in. Check your email and password.");
    } finally {
      setLoading(false);
    }
  };

  const handleRequestCitizenCode = async (event) => {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      await requestCitizenEmailCode(email);
      setCitizenMode("verify");
      setError("");
    } catch (err) {
      showError(err, "Unable to send verification code. Please try again.");
    } finally {
      setLoading(false);
    }
  };

  const handleVerifyCitizenCode = async (event) => {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      const account = await verifyCitizenEmailCode({
        email, code: citizenCode, password, fullName: citizenName,
      });
      if (account.role !== "citizen") throw new Error("This account is not a citizen account.");
      navigate(ROLE_HOME.citizen, { replace: true });
    } catch (err) {
      showError(err, "Unable to verify your email. Please check the code and try again.");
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
      if (result.account) {
        if (result.account.role !== expectedRole) throw new Error("This account does not have access to the selected login.");
        navigate(ROLE_HOME[result.account.role] || "/login", { replace: true });
        return;
      }
      if (result.mfa_required) {
        setMfaToken(result.mfa_token);
        setStage("verify");
        return;
      }
      if (result.mfa_setup_required) {
        setSetupToken(result.mfa_setup_token);
        const setup = await setupStaffMfa(result.mfa_setup_token);
        const parsed = new URL(setup.provisioning_uri);
        setSecret(parsed.searchParams.get("secret") || "");
        setQrCode(setup.qr_code_data_url || "");
        setStage("setup");
        return;
      }
      throw new Error("The authentication server returned an unexpected response.");
    } catch (err) {
      showError(err, "Unable to sign in. Please try again.");
    } finally {
      setLoading(false);
    }
  };

  const handleVerifyMfa = async (event) => {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      const account = await verifyStaffMfa(mfaToken, code.trim());
      if (account.role !== expectedRole) throw new Error("This account does not have access to the selected login.");
      navigate(ROLE_HOME[account.role] || "/login", { replace: true });
    } catch (err) {
      showError(err, "Unable to verify your authenticator code.");
    } finally {
      setLoading(false);
    }
  };

  const handleConfirmMfa = async (event) => {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      const account = await confirmStaffMfa(setupToken, code.trim());
      if (account.role !== expectedRole) throw new Error("This account does not have access to the selected login.");
      navigate(ROLE_HOME[account.role] || "/login", { replace: true });
    } catch (err) {
      showError(err, "Unable to complete authenticator setup.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <AuthLayout
      title={stage === "setup" ? "Set up two-factor authentication" : stage === "verify" ? "Verify your identity" : config.title}
      subtitle={stage === "setup" ? "Add GrievSathi to an authenticator app before continuing." : stage === "verify" ? "Enter the current code from your authenticator app." : config.subtitle}
    >
      <div className="space-y-5">
        <Link to="/login" className="inline-flex items-center gap-2 text-sm font-medium text-slate-500 hover:text-sage"><ArrowLeft size={16} /> Change account type</Link>
        {error && <Notice tone="error">{error}</Notice>}

        {stage === "credentials" && (isCitizen ? (
          <div className="space-y-4">
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
              <div className="flex items-center gap-2 text-sm font-semibold text-slate-800"><ShieldCheck size={18} className="text-sage" /> Secure citizen access</div>
              <p className="mt-2 text-sm text-slate-600">Choose Google sign-in or use your email and password.</p>
            </div>
            <div className="flex justify-center">
              <GoogleLogin onSuccess={handleGoogleSuccess} onError={() => setError("Google sign-in failed. You can continue with email and password below.")} useOneTap={false} />
            </div>
            <div className="flex items-center gap-3 text-xs text-slate-400"><span className="h-px flex-1 bg-slate-200" /> OR <span className="h-px flex-1 bg-slate-200" /></div>
            <form onSubmit={handleCitizenEmailLogin} className="space-y-3">
              <label className="block text-sm font-medium text-slate-700">Email address
                <input type="email" required autoComplete="username" value={email} onChange={(event) => setEmail(event.target.value)} placeholder="you@example.com" className="mt-1.5 w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-sage" />
              </label>
              <PasswordInput label="Password" value={password} onChange={(event) => setPassword(event.target.value)} autoComplete="current-password" placeholder="Your password" />
              <button type="submit" disabled={loading || !email || !password} className="w-full rounded-xl bg-sage px-4 py-3 text-sm font-semibold text-white disabled:opacity-60">{loading ? "Signing in..." : "Sign in with email"}</button>
            </form>
            <button type="button" onClick={() => { setCitizenMode("setup"); setError(""); }} className="w-full text-sm font-medium text-sage hover:underline">Create account or set/reset password using email verification</button>
          </div>
        ) : (
          <form onSubmit={handleStaffLogin} className="space-y-4">
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
              <p className="text-sm text-slate-600">{config.description}</p>
              {routeRole !== "admin" && <p className="mt-2 text-xs leading-5 text-slate-500">Two-factor authentication is required for this official account.</p>}
            </div>
            <div>
              <label className="mb-1.5 block text-sm font-medium text-slate-700">Official email address</label>
              <input type="email" autoComplete="username" required value={email} onChange={(event) => setEmail(event.target.value)} placeholder="name@department.gov" className="w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm outline-none focus:border-sage" />
            </div>
            <PasswordInput label="Password" value={password} onChange={(event) => setPassword(event.target.value)} autoComplete="current-password" placeholder="Your account password" />
            <button type="submit" disabled={loading} className="w-full rounded-xl bg-sage px-4 py-3 text-sm font-semibold text-white disabled:opacity-60">{loading ? "Signing in..." : "Continue"}</button>
            <p className="text-xs leading-5 text-slate-500">Staff accounts are created by the System Admin. Use your invitation link to activate your account.</p>
          </form>
        ))}

        {isCitizen && citizenMode === "setup" && (
          <form onSubmit={handleRequestCitizenCode} className="space-y-4">
            <p className="text-sm text-slate-600">We'll email you a one-time code to create a password or add password login to an existing Google citizen account.</p>
            <label className="block text-sm font-medium text-slate-700">Full name (for new accounts)
              <input value={citizenName} onChange={(event) => setCitizenName(event.target.value)} maxLength={100} className="mt-1.5 w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm" placeholder="Your full name" />
            </label>
            <label className="block text-sm font-medium text-slate-700">Email address
              <input type="email" required value={email} onChange={(event) => setEmail(event.target.value)} className="mt-1.5 w-full rounded-xl border border-slate-200 px-3 py-2.5 text-sm" placeholder="you@example.com" />
            </label>
            <PasswordInput label="Create password (minimum 12 characters)" value={password} onChange={(event) => setPassword(event.target.value)} autoComplete="new-password" placeholder="At least 12 characters" />
            <button type="submit" disabled={loading || !email || password.length < 12} className="w-full rounded-xl bg-sage px-4 py-3 text-sm font-semibold text-white disabled:opacity-60">{loading ? "Sending code..." : "Send verification code"}</button>
            <button type="button" onClick={() => { setCitizenMode("login"); setError(""); }} className="w-full text-sm text-slate-500">Back to citizen login</button>
          </form>
        )}

        {isCitizen && citizenMode === "verify" && (
          <form onSubmit={handleVerifyCitizenCode} className="space-y-4">
            <p className="text-sm text-slate-600">Enter the six-digit code sent to {email}. It expires in 10 minutes.</p>
            <input inputMode="numeric" autoComplete="one-time-code" required value={citizenCode} onChange={(event) => setCitizenCode(event.target.value.replace(/\\D/g, "").slice(0, 6))} maxLength={6} placeholder="123456" className="w-full rounded-xl border border-slate-200 px-3 py-3 text-center font-mono text-lg tracking-[0.4em]" />
            <button type="submit" disabled={loading || citizenCode.length !== 6 || password.length < 12} className="w-full rounded-xl bg-sage px-4 py-3 text-sm font-semibold text-white disabled:opacity-60">{loading ? "Verifying..." : "Verify email and continue"}</button>
            <button type="button" onClick={() => { setCitizenMode("setup"); setCitizenCode(""); setError(""); }} className="w-full text-sm text-slate-500">Change email or resend code</button>
          </form>
        )}

        {stage === "setup" && (
          <form onSubmit={handleConfirmMfa} className="space-y-4">
            <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
              <p className="text-sm font-semibold text-slate-800">Scan this QR code with your authenticator app</p>
              {qrCode && <div className="mt-3 flex justify-center rounded-lg bg-white p-4"><img src={qrCode} alt="GrievSathi authenticator setup QR code" className="h-52 w-52" /></div>}
              <p className="mt-3 text-xs text-slate-600">Or enter this setup key manually:</p>
              <p className="mt-2 break-all rounded-lg bg-white p-3 font-mono text-sm tracking-wider text-slate-800">{secret || "Authenticator key unavailable"}</p>
              <ol className="mt-3 list-decimal space-y-1 pl-5 text-xs leading-5 text-slate-600">
                <li>Open Google Authenticator, Microsoft Authenticator or another TOTP app.</li>
                <li>Choose to add an account by scanning a QR code.</li>
                <li>If scanning is unavailable, enter the setup key above and select time-based code.</li>
                <li>Enter the six-digit code generated by the app below.</li>
              </ol>
            </div>
            <label className="block text-sm font-medium text-slate-700">Six-digit authenticator code
              <input inputMode="numeric" autoComplete="one-time-code" required value={code} onChange={(event) => setCode(event.target.value.replace(/\D/g, "").slice(0, 6))} maxLength={6} placeholder="123456" className="mt-1.5 w-full rounded-xl border border-slate-200 px-3 py-3 text-center font-mono text-lg tracking-[0.4em] outline-none focus:border-sage" />
            </label>
            <button type="submit" disabled={loading || code.length !== 6} className="w-full rounded-xl bg-sage px-4 py-3 text-sm font-semibold text-white disabled:opacity-60">{loading ? "Verifying..." : "Enable two-factor authentication"}</button>
          </form>
        )}

        {stage === "verify" && (
          <form onSubmit={handleVerifyMfa} className="space-y-4">
            <p className="text-sm text-slate-600">Enter the six-digit code from your authenticator app.</p>
            <input inputMode="numeric" autoComplete="one-time-code" required value={code} onChange={(event) => setCode(event.target.value.replace(/\D/g, "").slice(0, 6))} maxLength={6} placeholder="123456" className="w-full rounded-xl border border-slate-200 px-3 py-3 text-center font-mono text-lg tracking-[0.4em] outline-none focus:border-sage" />
            <button type="submit" disabled={loading || code.trim().length !== 6} className="w-full rounded-xl bg-sage px-4 py-3 text-sm font-semibold text-white disabled:opacity-60">{loading ? "Verifying..." : "Verify and sign in"}</button>
            <button type="button" onClick={() => { setStage("credentials"); setCode(""); setMfaToken(""); }} className="w-full text-sm text-slate-500 hover:text-sage">Back to {config.title.toLowerCase()}</button>
          </form>
        )}

      </div>
    </AuthLayout>
  );
}

export default RoleLogin;
