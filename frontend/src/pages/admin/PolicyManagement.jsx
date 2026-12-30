import { useEffect, useState } from "react";
import { RefreshCw, Plus, Save, ShieldCheck, FileText } from "lucide-react";
import api from "../../services/api";
import Card from "../../components/common/Card";
import Button from "../../components/common/Button";
import Notice from "../../components/common/Notice";
import { LoadingState } from "../../components/common/Loading";

function PolicyManagement() {
    const [versions, setVersions] = useState([]);
    const [active, setActive] = useState(null);
    const [selectedId, setSelectedId] = useState(null);
    const [categories, setCategories] = useState([]);
    const [loading, setLoading] = useState(true);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState("");
    const [message, setMessage] = useState("");
    const [draft, setDraft] = useState({ version_code: "", name: "", change_summary: "" });

    const load = async (preferredId = null) => {
        setLoading(true);
        setError("");
        try {
            const [versionResponse, activeResponse] = await Promise.all([
                api.get("/api/admin/policy-versions"),
                api.get("/api/admin/policy-versions/active")
            ]);
            setVersions(versionResponse.data);
            setActive(activeResponse.data);
            const id = preferredId || selectedId || activeResponse.data.id;
            setSelectedId(id);
            if (id === activeResponse.data.id) {
                setCategories(activeResponse.data.categories || []);
            } else {
                const version = versionResponse.data.find((item) => item.id === id);
                if (version?.status === "active") setCategories(activeResponse.data.categories || []);
                else {
                    const response = await api.get("/api/admin/policy-versions/" + id + "/categories");
                    setCategories(response.data || []);
                }
            }
        } catch (err) {
            setError(err.response?.data?.detail || err.message || "Unable to load policy configuration.");
        } finally {
            setLoading(false);
        }
    };

    useEffect(() => { load(); }, []);

    const createDraft = async (event) => {
        event.preventDefault();
        setBusy(true);
        setError("");
        setMessage("");
        try {
            const response = await api.post("/api/admin/policy-versions", draft);
            setDraft({ version_code: "", name: "", change_summary: "" });
            setMessage("Draft created from the current active policy.");
            await load(response.data.id);
        } catch (err) {
            setError(err.response?.data?.detail || err.message || "Draft creation failed.");
        } finally { setBusy(false); }
    };

    const updateCategory = async (item, patch) => {
        setBusy(true);
        setError("");
        try {
            await api.patch("/api/admin/policy-versions/" + selectedId + "/categories/" + item.category_code, patch);
            setMessage("Draft category rule saved.");
            await load(selectedId);
        } catch (err) {
            setError(err.response?.data?.detail || err.message || "Category update failed.");
        } finally { setBusy(false); }
    };

    const activate = async () => {
        if (!window.confirm("Activate this policy version? The current active version will be archived.")) return;
        setBusy(true);
        setError("");
        try {
            await api.post("/api/admin/policy-versions/" + selectedId + "/activate");
            setMessage("Policy version activated successfully.");
            await load(selectedId);
        } catch (err) {
            setError(typeof err.response?.data?.detail === "string" ? err.response.data.detail : JSON.stringify(err.response?.data?.detail || err.message));
        } finally { setBusy(false); }
    };

    const selected = versions.find((item) => item.id === selectedId);
    if (loading && !versions.length) return <LoadingState message="Loading policy versions…" />;

    return (
        <div className="space-y-6">
            <header className="flex flex-wrap items-center justify-between gap-3">
                <div><h1 className="text-2xl font-bold text-slate-900">Policy Configuration</h1><p className="mt-1 text-sm text-slate-500">Manage versioned category rules and citizen intake requirements.</p></div>
                <Button variant="secondary" icon={RefreshCw} onClick={() => load(selectedId)}>Refresh</Button>
            </header>
            {error && <Notice tone="error">{error}</Notice>}
            {message && <Notice tone="success">{message}</Notice>}
            {active && <Card title="Active policy" subtitle="This version currently governs new grievance submissions.">
                <div className="flex flex-wrap items-center gap-3"><span className="rounded-lg bg-emerald-50 px-3 py-2 text-sm font-bold text-emerald-700">{active.version_code}</span><span className="text-sm text-slate-700">{active.name}</span><span className="text-xs text-slate-500">{active.category_count} category rules</span></div>
            </Card>}
            <div className="grid gap-5 lg:grid-cols-[minmax(240px,0.8fr)_minmax(0,2fr)]">
                <Card title="Policy versions" subtitle="Select a version to inspect or edit.">
                    <div className="space-y-2">
                        {versions.map((version) => <button key={version.id} type="button" onClick={() => load(version.id)} className={"w-full rounded-xl border p-3 text-left transition " + (selectedId === version.id ? "border-sage bg-sage-light/10" : "border-slate-200 hover:border-sage/40")}>
                            <div className="flex items-center justify-between gap-2"><span className="text-sm font-semibold">{version.version_code}</span><span className="text-[11px] uppercase text-slate-500">{version.status}</span></div>
                            <p className="mt-1 text-xs text-slate-500">{version.name}</p>
                        </button>)}
                    </div>
                    <form onSubmit={createDraft} className="mt-5 space-y-3 border-t border-slate-100 pt-4">
                        <h3 className="text-sm font-semibold">Create draft from active</h3>
                        <input required minLength={3} maxLength={40} value={draft.version_code} onChange={(e) => setDraft({ ...draft, version_code: e.target.value })} placeholder="POLICY-V2" className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm" />
                        <input required minLength={3} value={draft.name} onChange={(e) => setDraft({ ...draft, name: e.target.value })} placeholder="Policy version name" className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm" />
                        <textarea value={draft.change_summary} onChange={(e) => setDraft({ ...draft, change_summary: e.target.value })} placeholder="What will change?" rows={2} className="w-full rounded-lg border border-slate-200 px-3 py-2 text-sm" />
                        <Button type="submit" block loading={busy} icon={Plus}>Create draft</Button>
                    </form>
                </Card>
                <Card title={selected ? selected.version_code + " · Category rules" : "Category rules"} subtitle="Only draft versions can be edited. Sensitive and identity-protected categories cannot allow automatic resolution.">
                    {selected?.status === "draft" && <div className="mb-4 flex justify-end"><Button loading={busy} onClick={activate} icon={ShieldCheck}>Activate draft</Button></div>}
                    <div className="space-y-3">
                        {categories.map((item) => <CategoryRule key={item.category_code} item={item} editable={selected?.status === "draft"} busy={busy} onSave={updateCategory} />)}
                        {!categories.length && <p className="py-6 text-center text-sm text-slate-500">No category rules available for this version.</p>}
                    </div>
                </Card>
            </div>
        </div>
    );
}

function CategoryRule({ item, editable, busy, onSave }) {
    const [sla, setSla] = useState(String(item.sla_days));
    const [priority, setPriority] = useState(item.default_priority || "medium");
    const [sensitive, setSensitive] = useState(Boolean(item.sensitive));
    const [identityHiding, setIdentityHiding] = useState(Boolean(item.identity_hiding));
    const [autoResolve, setAutoResolve] = useState(Boolean(item.auto_resolution_allowed));
    const [note, setNote] = useState(item.policy_note || "");
    return <div className="rounded-xl border border-slate-200 p-4">
        <div className="flex flex-wrap items-start justify-between gap-3"><div><p className="text-sm font-semibold text-slate-900">{item.category} · {item.subcategory}</p><p className="mt-1 text-xs text-slate-500">{item.category_code} · {item.responsible_department}</p></div><span className="text-xs text-slate-500">Dept ID {item.responsible_department_id}</span></div>
        <div className="mt-3 grid gap-3 sm:grid-cols-2 xl:grid-cols-3">
            <label className="text-xs text-slate-600">SLA days<input type="number" min="1" value={sla} disabled={!editable} onChange={(e) => setSla(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm disabled:bg-slate-50" /></label>
            <label className="text-xs text-slate-600">Default priority<select value={priority} disabled={!editable} onChange={(e) => setPriority(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm disabled:bg-slate-50">{["low","medium","high","urgent","critical"].map((v) => <option key={v}>{v}</option>)}</select></label>
            <label className="text-xs text-slate-600">Policy note<input value={note} disabled={!editable} onChange={(e) => setNote(e.target.value)} className="mt-1 w-full rounded-lg border border-slate-200 px-3 py-2 text-sm disabled:bg-slate-50" /></label>
        </div>
        <div className="mt-3 flex flex-wrap gap-4 text-xs">
            <label className="flex items-center gap-2"><input type="checkbox" checked={sensitive} disabled={!editable} onChange={(e) => { setSensitive(e.target.checked); if (e.target.checked) setAutoResolve(false); }} />Sensitive</label>
            <label className="flex items-center gap-2"><input type="checkbox" checked={identityHiding} disabled={!editable} onChange={(e) => { setIdentityHiding(e.target.checked); if (e.target.checked) setAutoResolve(false); }} />Identity protection</label>
            <label className="flex items-center gap-2"><input type="checkbox" checked={autoResolve} disabled={!editable || sensitive || identityHiding} onChange={(e) => setAutoResolve(e.target.checked)} />Automatic resolution allowed</label>
        </div>
        {editable && <div className="mt-3 flex justify-end"><Button size="sm" variant="secondary" loading={busy} icon={Save} onClick={() => onSave(item, { sla_days: Number(sla), default_priority: priority, sensitive, identity_hiding: identityHiding, auto_resolution_allowed: autoResolve, policy_note: note || null })}>Save rule</Button></div>}
    </div>;
}

export default PolicyManagement;
