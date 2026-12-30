import {
    LayoutDashboard,
    PlusCircle,
    FileText,
    Search,
    Bell,
    ClipboardList,
    CheckCircle2,
    Users,
    Building2,
    Tags,
    BarChart3,
    Sparkles,
    ShieldCheck,
    ClipboardCheck,
    UserRound,
    AlertTriangle,
    Clock3,
    HeartHandshake,
    Network,
    Settings2,
} from "lucide-react";

export const NAVIGATION = {
    citizen: [
        { name: "Dashboard", to: "/citizen", icon: LayoutDashboard, end: true },
        { name: "Submit Grievance", to: "/citizen/submit", icon: PlusCircle },
        { name: "My Grievances", to: "/citizen/grievances", icon: FileText },
        { name: "Track Grievance", to: "/citizen/track", icon: Search },
        { name: "Community", to: "/citizen/community", icon: HeartHandshake },
        { name: "Notifications", to: "/citizen/notifications", icon: Bell },
        { name: "Profile & Settings", to: "/citizen/profile", icon: UserRound },
    ],

    department_admin: [
        { name: "Dashboard", to: "/department-admin", icon: LayoutDashboard, end: true },
        { name: "Incoming Grievances", to: "/department-admin/grievances", icon: ClipboardList },
        { name: "Shared Incidents", to: "/department-admin/incidents", icon: AlertTriangle },
        { name: "Officer Workload", to: "/department-admin/officers", icon: Users },
        { name: "Resolution Approvals", to: "/department-admin/approvals", icon: ClipboardCheck },
        { name: "Department Tasks", to: "/department-admin/tasks", icon: Network },
        { name: "AI & SLA Insights", to: "/department-admin/insights", icon: Sparkles },
        { name: "Notifications", to: "/department-admin/notifications", icon: Bell },
    ],

    officer: [
        { name: "Dashboard", to: "/officer", icon: LayoutDashboard, end: true },
        { name: "Assigned Grievances", to: "/officer/grievances", icon: ClipboardList },
        { name: "Resolution Management", to: "/officer/resolutions", icon: CheckCircle2 },
        { name: "Department Tasks", to: "/officer/tasks", icon: Network },
        { name: "Notifications", to: "/officer/notifications", icon: Bell },
    ],

    system_admin: [
        { name: "Dashboard", to: "/admin", icon: LayoutDashboard, end: true },
        { name: "All Grievances", to: "/admin/grievances", icon: FileText },
        { name: "Human Review Centre", to: "/admin/review", icon: ShieldCheck },
        { name: "Department Coordination", to: "/admin/coordination", icon: Network },
        { name: "Policy Configuration", to: "/admin/policies", icon: Settings2 },
        { name: "Manage Users", to: "/admin/users", icon: Users },
        { name: "Manage Departments", to: "/admin/departments", icon: Building2 },
        { name: "Manage Categories", to: "/admin/categories", icon: Tags },
        { name: "Analytics & Reports", to: "/admin/analytics", icon: BarChart3 },
        { name: "AI Workflow", to: "/admin/ai", icon: Sparkles },
        { name: "Notifications", to: "/admin/notifications", icon: Bell },
    ],
};

export function getPageTitle(role, pathname) {
    const items = NAVIGATION[role] || [];
    const match = items
        .filter((item) => pathname === item.to || pathname.startsWith(`${item.to}/`))
        .sort((a, b) => b.to.length - a.to.length)[0];
    return match?.name || "GrievSathi";
}
