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
} from "lucide-react";

export const NAVIGATION = {
    citizen: [
        { name: "Dashboard", to: "/citizen", icon: LayoutDashboard, end: true },
        { name: "Submit Grievance", to: "/citizen/submit", icon: PlusCircle },
        { name: "My Grievances", to: "/citizen/grievances", icon: FileText },
        { name: "Track Grievance", to: "/citizen/track", icon: Search },
        { name: "Notifications", to: "/citizen/notifications", icon: Bell },
    ],

    department_admin: [
        { name: "Dashboard", to: "/department-admin", icon: LayoutDashboard, end: true },
        { name: "Resolution Approvals", to: "/department-admin/approvals", icon: ClipboardCheck },
        { name: "Notifications", to: "/department-admin/notifications", icon: Bell },
    ],

    officer: [
        { name: "Dashboard", to: "/officer", icon: LayoutDashboard, end: true },
        { name: "Assigned Grievances", to: "/officer/grievances", icon: ClipboardList },
        { name: "Resolution Management", to: "/officer/resolutions", icon: CheckCircle2 },
        { name: "Notifications", to: "/officer/notifications", icon: Bell },
    ],

    system_admin: [
        { name: "Dashboard", to: "/admin", icon: LayoutDashboard, end: true },
        { name: "All Grievances", to: "/admin/grievances", icon: FileText },
        { name: "Human Review Centre", to: "/admin/review", icon: ShieldCheck },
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
