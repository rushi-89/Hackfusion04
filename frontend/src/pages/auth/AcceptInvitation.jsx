import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import AuthLayout from "../../components/layout/AuthLayout";
import Notice from "../../components/common/Notice";
import PasswordInput from "../../components/common/PasswordInput";
import { useAuth } from "../../context/AuthContext";
import { ROLE_HOME } from "../../config/constants";

function AcceptInvitation() {
    // The invitation token is carried in the URL fragment so it is not sent
    // to the frontend server, backend server, or Referer headers.
    const [invitationToken] = useState(() => {
        const fragment = window.location.hash.startsWith("#")
            ? window.location.hash.slice(1)
            : "";
        return new URLSearchParams(fragment).get("token") || "";
    });

    useEffect(() => {
        if (!invitationToken) return;
        window.history.replaceState(
            {},
            document.title,
            window.location.pathname + window.location.search
        );
    }, [invitationToken]);

    const {
        activateStaffAccount,
        setupStaffMfa,
        confirmStaffMfa,
        logout,
    } = useAuth();
    const navigate = useNavigate();

    // Do not let a previously signed-in account interfere with this invitation.
    useEffect(() => {
        logout();
    }, [logout]);

    const [stage, setStage] = useState("password");
    const [password, setPassword] = useState("");
    const [confirmPassword, setConfirmPassword] = useState("");
    const [setupToken, setSetupToken] = useState("");
    const [activatedRole, setActivatedRole] = useState("");
    const [secret, setSecret] = useState("");
    const [qrCode, setQrCode] = useState("");
    const [code, setCode] = useState("");
    const [error, setError] = useState("");
    const [loading, setLoading] = useState(false);

    const handleActivation = async (event) => {
        event.preventDefault();
        setError("");

        if (!invitationToken) {
            setError("This invitation link is missing its token. Ask your System Admin to send a new invitation.");
            return;
        }
        if (password !== confirmPassword) {
            setError("The passwords do not match.");
            return;
        }

        setLoading(true);
        let roleForSetup = "";
        try {
            const activation = await activateStaffAccount({
                invitationToken,
                password,
                confirmPassword,
            });

            const role = activation.role;
            roleForSetup = role;
            if (!activation.mfa_setup_token || !ROLE_HOME[role]) {
                throw new Error("The server returned an incomplete staff activation response.");
            }

            setActivatedRole(role);
            setSetupToken(activation.mfa_setup_token);

            // Start MFA enrollment immediately; no separate login is needed.
            const setup = await setupStaffMfa(activation.mfa_setup_token);
            const parsed = new URL(setup.provisioning_uri);
            setSecret(parsed.searchParams.get("secret") || "");
            setQrCode(setup.qr_code_data_url || "");
            setStage("setup");
        } catch (err) {
            setError(
                err.response?.data?.detail ||
                err.message ||
                "Unable to activate this account."
            );
            // The invitation may already have been accepted if MFA setup failed.
            if (roleForSetup) {
                setActivatedRole(roleForSetup);
                setStage("setup_failed");
            }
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
            if (account.role !== activatedRole) {
                throw new Error("The activated account role did not match the invitation.");
            }
            navigate(ROLE_HOME[account.role] || "/login", { replace: true });
        } catch (err) {
            setError(
                err.response?.data?.detail ||
                err.message ||
                "Unable to complete authenticator setup."
            );
        } finally {
            setLoading(false);
        }
    };

    const title = stage === "setup"
        ? "Set up two-factor authentication"
        : stage === "setup_failed"
                ? "Account activated"
                : "Activate your staff account";

    const subtitle = stage === "setup"
        ? "Add GrievSathi to your authenticator app to secure your account."
        : stage === "setup_failed"
                ? "Your invitation may have been accepted. Continue to staff login to finish security setup."
                : "Create a strong password for your GrievSathi staff account.";

    return (
        <AuthLayout title={title} subtitle={subtitle}>
            <div className="space-y-4">
                {error && <Notice tone="error">{error}</Notice>}

                {stage === "password" && (
                    <form onSubmit={handleActivation} className="space-y-4">
                        <PasswordInput
                            label="Create password"
                            value={password}
                            onChange={(event) => setPassword(event.target.value)}
                            autoComplete="new-password"
                            placeholder="At least 12 characters"
                        />
                        <PasswordInput
                            label="Confirm password"
                            value={confirmPassword}
                            onChange={(event) => setConfirmPassword(event.target.value)}
                            autoComplete="new-password"
                            placeholder="Enter the same password again"
                        />
                        <p className="text-xs leading-5 text-slate-500">
                            Use at least 12 characters. Do not reuse a password from another service.
                        </p>
                        <button
                            type="submit"
                            disabled={loading || password.length < 12 || confirmPassword.length < 12}
                            className="w-full rounded-xl bg-sage px-4 py-3 text-sm font-semibold text-white disabled:opacity-60"
                        >
                            {loading ? "Activating account..." : "Set password and continue"}
                        </button>
                    </form>
                )}

                {stage === "setup" && (
                    <form onSubmit={handleConfirmMfa} className="space-y-4">
                        <div className="rounded-xl border border-slate-200 bg-slate-50 p-4">
                            <p className="text-sm font-semibold text-slate-800">
                                Scan this QR code with your authenticator app
                            </p>
                            {qrCode && (
                                <div className="mt-3 flex justify-center rounded-lg bg-white p-4">
                                    <img
                                        src={qrCode}
                                        alt="GrievSathi authenticator setup QR code"
                                        className="h-52 w-52"
                                    />
                                </div>
                            )}
                            <p className="mt-3 text-xs text-slate-600">
                                Or enter this setup key manually:
                            </p>
                            <p className="mt-2 break-all rounded-lg bg-white p-3 font-mono text-sm tracking-wider text-slate-800">
                                {secret || "Authenticator key unavailable"}
                            </p>
                            <ol className="mt-3 list-decimal space-y-1 pl-5 text-xs leading-5 text-slate-600">
                                <li>Open Google Authenticator, Microsoft Authenticator or another TOTP app.</li>
                                <li>Add an account by scanning the QR code.</li>
                                <li>If scanning is unavailable, enter the setup key and select time-based code.</li>
                                <li>Enter the six-digit code generated by the app below.</li>
                            </ol>
                        </div>
                        <label className="block text-sm font-medium text-slate-700">
                            Six-digit authenticator code
                            <input
                                inputMode="numeric"
                                autoComplete="one-time-code"
                                required
                                value={code}
                                onChange={(event) => setCode(event.target.value.replace(/\D/g, "").slice(0, 6))}
                                maxLength={6}
                                placeholder="123456"
                                className="mt-1.5 w-full rounded-xl border border-slate-200 px-3 py-3 text-center font-mono text-lg tracking-[0.4em] outline-none focus:border-sage"
                            />
                        </label>
                        <button
                            type="submit"
                            disabled={loading || code.length !== 6}
                            className="w-full rounded-xl bg-sage px-4 py-3 text-sm font-semibold text-white disabled:opacity-60"
                        >
                            {loading ? "Verifying..." : "Enable two-factor authentication"}
                        </button>
                    </form>
                )}

                {stage === "setup_failed" && (
                    <div className="space-y-4">
                        <Notice tone="warning">
                            Your account activation may have succeeded, but authenticator setup did not finish. Sign in with the password you created to retry security setup.
                        </Notice>
                        <Link
                            to={activatedRole === "department_admin" ? "/login/department-admin" : activatedRole === "officer" ? "/login/officer" : "/login/admin"}
                            className="block w-full rounded-xl bg-sage px-4 py-3 text-center text-sm font-semibold text-white"
                        >
                            Continue to staff login
                        </Link>
                    </div>
                )}
            </div>
        </AuthLayout>
    );
}

export default AcceptInvitation;
