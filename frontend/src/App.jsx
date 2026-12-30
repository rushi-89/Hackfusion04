import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";

import { AuthProvider, useAuth } from "./context/AuthContext";
import { LocaleProvider } from "./context/LocaleContext";
import { NotificationProvider } from "./context/NotificationContext";
import { ThemeProvider } from "./context/ThemeContext";
import { ROLE_HOME } from "./config/constants";

import DashboardLayout from "./components/layout/DashboardLayout";
import ProtectedRoute from "./components/layout/ProtectedRoute";

import Login from "./pages/auth/Login";
import RoleLogin from "./pages/auth/RoleLogin";
import AcceptInvitation from "./pages/auth/AcceptInvitation";

import CitizenDashboard from "./pages/citizen/CitizenDashboard";
import SubmitGrievance from "./pages/citizen/SubmitGrievance";
import MyGrievances from "./pages/citizen/MyGrievances";
import TrackGrievance from "./pages/citizen/TrackGrievance";
import ProfileSettings from "./pages/citizen/ProfileSettings";
import Community from "./pages/citizen/Community";

import DepartmentAdminDashboard from "./pages/department-admin/DepartmentAdminDashboard";
import DepartmentIncomingGrievances from "./pages/department-admin/DepartmentIncomingGrievances";
import DepartmentOfficers from "./pages/department-admin/DepartmentOfficers";
import DepartmentIncidents from "./pages/department-admin/DepartmentIncidents";
import DepartmentInsights from "./pages/department-admin/DepartmentInsights";
import DepartmentResolutionApprovals from "./pages/department-admin/DepartmentResolutionApprovals";
import DepartmentTaskWorkspace from "./pages/shared/DepartmentTaskWorkspace";

import OfficerDashboard from "./pages/officer/OfficerDashboard";
import AssignedGrievances from "./pages/officer/AssignedGrievances";
import UpdateStatus from "./pages/officer/UpdateStatus";
import ResolutionManagement from "./pages/officer/ResolutionManagement";
import OfficerIncidentTask from "./pages/officer/OfficerIncidentTask";

import AdminDashboard from "./pages/admin/AdminDashboard";
import ManageUsers from "./pages/admin/ManageUsers";
import ManageDepartments from "./pages/admin/ManageDepartments";
import ManageCategories from "./pages/admin/ManageCategories";
import AllGrievances from "./pages/admin/AllGrievances";
import Analytics from "./pages/admin/Analytics";
import AIWorkflow from "./pages/admin/AIWorkflow";
import HumanReviewCentre from "./pages/admin/HumanReviewCentre";
import DepartmentCoordination from "./pages/admin/DepartmentCoordination";
import PolicyManagement from "./pages/admin/PolicyManagement";

import GrievanceDetails from "./pages/shared/GrievanceDetails";
import Notifications from "./pages/shared/Notifications";

function HomeRedirect() {
    const { user } = useAuth();
    return <Navigate to={user ? (ROLE_HOME[user.role] || "/login") : "/login"} replace />;
}

function LegacySubmitRedirect() {
    const { user } = useAuth();
    return <Navigate to={user?.role === "citizen" ? "/citizen/submit" : "/login"} replace />;
}

function App() {
    return (
        <ThemeProvider>
        <AuthProvider>
            <LocaleProvider>
                <NotificationProvider>
                    <BrowserRouter>
                        <Routes>
                            <Route path="/" element={<HomeRedirect />} />
                            <Route path="/submit-grievance" element={<LegacySubmitRedirect />} />
                            <Route path="/login" element={<Login />} />
                            <Route path="/login/:role" element={<RoleLogin />} />
                            <Route path="/register" element={<Navigate to="/login" replace />} />
                            <Route path="/accept-invitation" element={<AcceptInvitation />} />

                            <Route element={<ProtectedRoute roles={["citizen"]} />}>
                                <Route element={<DashboardLayout />}>
                                    <Route path="/citizen" element={<CitizenDashboard />} />
                                    <Route path="/citizen/submit" element={<SubmitGrievance />} />
                                    <Route path="/citizen/grievances" element={<MyGrievances />} />
                                    <Route path="/citizen/grievances/:id" element={<GrievanceDetails />} />
                                    <Route path="/citizen/track" element={<TrackGrievance />} />
                                    <Route path="/citizen/notifications" element={<Notifications />} />
                                    <Route path="/citizen/profile" element={<ProfileSettings />} />
                                    <Route path="/citizen/community" element={<Community />} />
                                </Route>
                            </Route>

                            <Route element={<ProtectedRoute roles={["department_admin"]} />}>
                                <Route element={<DashboardLayout />}>
                                    <Route path="/department-admin" element={<DepartmentAdminDashboard />} />
                                    <Route path="/department-admin/grievances" element={<DepartmentIncomingGrievances />} />
                                    <Route path="/department-admin/incidents" element={<DepartmentIncidents />} />
                                    <Route path="/department-admin/officers" element={<DepartmentOfficers />} />
                                    <Route path="/department-admin/insights" element={<DepartmentInsights />} />
                                    <Route path="/department-admin/approvals" element={<DepartmentResolutionApprovals />} />
                                    <Route path="/department-admin/tasks" element={<DepartmentTaskWorkspace />} />
                                    <Route path="/department-admin/grievances/:id" element={<GrievanceDetails />} />
                                    <Route path="/department-admin/notifications" element={<Notifications />} />
                                </Route>
                            </Route>

                            <Route element={<ProtectedRoute roles={["officer"]} />}>
                                <Route element={<DashboardLayout />}>
                                    <Route path="/officer" element={<OfficerDashboard />} />
                                    <Route path="/officer/grievances" element={<AssignedGrievances />} />
                                    <Route path="/officer/incidents/:id" element={<OfficerIncidentTask />} />
                                    <Route path="/officer/grievances/:id" element={<GrievanceDetails />} />
                                    <Route path="/officer/grievances/:id/update" element={<UpdateStatus />} />
                                    <Route path="/officer/resolutions" element={<ResolutionManagement />} />
                                    <Route path="/officer/tasks" element={<DepartmentTaskWorkspace />} />
                                    <Route path="/officer/notifications" element={<Notifications />} />
                                </Route>
                            </Route>

                            <Route element={<ProtectedRoute roles={["system_admin"]} />}>
                                <Route element={<DashboardLayout />}>
                                    <Route path="/admin" element={<AdminDashboard />} />
                                    <Route path="/admin/grievances" element={<AllGrievances />} />
                                    <Route path="/admin/review" element={<HumanReviewCentre />} />
                                    <Route path="/admin/coordination" element={<DepartmentCoordination />} />
                                    <Route path="/admin/policies" element={<PolicyManagement />} />
                                    <Route path="/admin/grievances/:id" element={<GrievanceDetails />} />
                                    <Route path="/admin/users" element={<ManageUsers />} />
                                    <Route path="/admin/departments" element={<ManageDepartments />} />
                                    <Route path="/admin/categories" element={<ManageCategories />} />
                                    <Route path="/admin/analytics" element={<Analytics />} />
                                    <Route path="/admin/ai" element={<AIWorkflow />} />
                                    <Route path="/admin/notifications" element={<Notifications />} />
                                </Route>
                            </Route>

                            <Route path="/department-officer/*" element={<Navigate to="/officer" replace />} />
                            <Route path="/grievance-officer/*" element={<Navigate to="/officer" replace />} />
                            <Route path="*" element={<HomeRedirect />} />
                        </Routes>
                    </BrowserRouter>
                </NotificationProvider>
            </LocaleProvider>
        </AuthProvider>
        </ThemeProvider>
    );
}

export default App;
