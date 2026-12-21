import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";

import AuthLayout from "../../components/layout/AuthLayout";
import Notice from "../../components/common/Notice";
import PasswordInput from "../../components/common/PasswordInput";
import { useAuth } from "../../context/AuthContext";
import { ROLE_HOME } from "../../config/constants";

function AcceptInvitation() {
    // Keep the one-time token in the URL fragment so it is not sent in HTTP requests.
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

    const { activateStaffAccount, logout } = useAuth();
    const navigate = useNavigate();

    useEffect(() => {
        logout();
    }, [logout]);

    const [password, setPassword] = useState("");
    const [confirmPassword, setConfirmPassword] = useState("");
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
        try {
            const account = await activateStaffAccount({
                invitationToken,
                password,
                confirmPassword,
            });
            if (!account?.role || !ROLE_HOME[account.role]) {
                throw new Error("The server returned an incomplete staff activation response.");
            }
            navigate(ROLE_HOME[account.role], { replace: true });
        } catch (err) {
            setError(
                err.response?.data?.detail ||
                err.message ||
                "Unable to activate this account."
            );
        } finally {
            setLoading(false);
        }
    };

    return (
        <AuthLayout
            title="Activate your staff account"
            subtitle="Create a strong password to activate your GrievSathi staff account."
        >
            <div className="space-y-4">
                {error && <Notice tone="error">{error}</Notice>}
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
                <Link to="/login" className="block text-center text-sm text-slate-500 hover:text-sage">
                    Return to login
                </Link>
            </div>
        </AuthLayout>
    );
}

export default AcceptInvitation;
