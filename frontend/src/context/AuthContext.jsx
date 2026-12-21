import {
    createContext,
    useCallback,
    useContext,
    useEffect,
    useMemo,
    useRef,
    useState,
} from "react";

import api from "../services/api";

const AuthContext = createContext(null);

function toAccount(backendUser) {
    return {
        id: backendUser.id,
        fullName: backendUser.full_name,
        email: backendUser.email,
        role: backendUser.role,
        departmentId: backendUser.department_id ?? null,
    };
}

export function AuthProvider({ children }) {
    const [user, setUser] = useState(null);
    const [isLoading, setIsLoading] = useState(true);
    const sessionVersionRef = useRef(0);

    useEffect(() => {
        let cancelled = false;
        const restoreSession = async () => {
            const token = localStorage.getItem("grievsathi_token");
            const requestVersion = sessionVersionRef.current;

            if (!token) {
                if (!cancelled && requestVersion === sessionVersionRef.current) {
                    setUser(null);
                    setIsLoading(false);
                }
                return;
            }

            try {
                const response = await api.get("/api/auth/me");
                if (!cancelled && requestVersion === sessionVersionRef.current) {
                    setUser(toAccount(response.data));
                }
            } catch {
                if (!cancelled && requestVersion === sessionVersionRef.current) {
                    localStorage.removeItem("grievsathi_token");
                    setUser(null);
                }
            } finally {
                if (!cancelled && requestVersion === sessionVersionRef.current) {
                    setIsLoading(false);
                }
            }
        };
        restoreSession();
        return () => { cancelled = true; };
    }, []);

    const persistLogin = useCallback((responseData) => {
        const accessToken = responseData?.access_token;
        const backendUser = responseData?.user;
        if (!accessToken || !backendUser) {
            throw new Error("The authentication server returned an incomplete session.");
        }
        // Invalidate any older session-restoration request before saving this login.
        sessionVersionRef.current += 1;
        localStorage.setItem("grievsathi_token", accessToken);
        const account = toAccount(backendUser);
        setUser(account);
        setIsLoading(false);
        return account;
    }, []);

    const googleLogin = useCallback(async (credential) => {
        const response = await api.post("/api/auth/google", { credential });
        return persistLogin(response.data);
    }, [persistLogin]);

    const requestCitizenEmailOtp = useCallback(async ({ email, fullName }) => {
        const response = await api.post("/api/auth/citizen/email/request-otp", {
            email,
            full_name: fullName || undefined,
        });
        return response.data;
    }, []);

    const verifyCitizenEmailOtp = useCallback(async ({ email, otp, password, fullName }) => {
        const response = await api.post("/api/auth/citizen/email/verify", {
            email,
            otp,
            password,
            full_name: fullName || undefined,
        });
        return persistLogin(response.data);
    }, [persistLogin]);

    const citizenEmailLogin = useCallback(async ({ email, password }) => {
        const response = await api.post("/api/auth/citizen/email/login", { email, password });
        return persistLogin(response.data);
    }, [persistLogin]);

    const staffLogin = useCallback(async ({ email, password, expectedRole }) => {
        const response = await api.post("/api/auth/staff/login", {
            email,
            password,
            expected_role: expectedRole,
        });
        // System Admin password-only login returns a complete access session.
        if (response.data?.access_token && response.data?.user) {
            return { account: persistLogin(response.data) };
        }
        return response.data;
    }, [persistLogin]);

    const activateStaffAccount = useCallback(async ({
        invitationToken,
        password,
        confirmPassword,
    }) => {
        const response = await api.post("/api/auth/staff/activate", {
            invitation_token: invitationToken,
            password,
            confirm_password: confirmPassword,
        });
        return response.data;
    }, []);

    const setupStaffMfa = useCallback(async (setupToken) => {
        const response = await api.post(
            "/api/auth/staff/mfa/setup",
            {},
            { headers: { Authorization: `Bearer ${setupToken}` } }
        );
        return response.data;
    }, []);

    const confirmStaffMfa = useCallback(async (setupToken, code) => {
        const response = await api.post(
            "/api/auth/staff/mfa/confirm",
            { code },
            { headers: { Authorization: `Bearer ${setupToken}` } }
        );
        const account = persistLogin(response.data);
        return account;
    }, [persistLogin]);

    const verifyStaffMfa = useCallback(async (mfaToken, code) => {
        const response = await api.post(
            "/api/auth/staff/mfa/verify",
            { code },
            { headers: { Authorization: `Bearer ${mfaToken}` } }
        );
        return persistLogin(response.data);
    }, [persistLogin]);

    const logout = useCallback(() => {
        // Prevent an in-flight /me request from restoring a previous account.
        sessionVersionRef.current += 1;
        localStorage.removeItem("grievsathi_token");
        setUser(null);
        setIsLoading(false);
    }, []);

    const value = useMemo(
        () => ({
            user,
            isLoading,
            logout,
            googleLogin,
            requestCitizenEmailOtp,
            verifyCitizenEmailOtp,
            citizenEmailLogin,
            staffLogin,
            activateStaffAccount,
            setupStaffMfa,
            confirmStaffMfa,
            verifyStaffMfa,
        }),
        [user, isLoading, logout, googleLogin, requestCitizenEmailOtp, verifyCitizenEmailOtp, citizenEmailLogin, staffLogin, activateStaffAccount, setupStaffMfa, confirmStaffMfa, verifyStaffMfa]
    );

    return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

// eslint-disable-next-line react-refresh/only-export-components
export function useAuth() {
    const ctx = useContext(AuthContext);
    if (!ctx) throw new Error("useAuth must be used inside AuthProvider");
    return ctx;
}
