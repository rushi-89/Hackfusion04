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
    const [formFields, setFormFields] = useState([]);
    const [fieldDraft, setFieldDraft] = useState({
        category_code: "",
        field_key: "",
        label: "",
        field_type: "text",
        placeholder: "",
        helper_text: "",
        is_required: false,
        validation_config: {},
        options: [],
        display_order: 0,
        is_active: true,
    });
    const [editingFieldId, setEditingFieldId] = useState(null);
    const [loading, setLoading] = useState(true);
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState("");
    const [message, setMessage] = useState("");
    const [draft, setDraft] = useState({ version_code: "", name: "", change_summary: "" });
    const [activationPreview, setActivationPreview] = useState(null);
    const [previewLoading, setPreviewLoading] = useState(false);
    const [slaPreview, setSlaPreview] = useState(null);
    const [slaPreviewLoading, setSlaPreviewLoading] = useState(false);

    const load = async (preferredId = null) => {
        setActivationPreview(null);
        setSlaPreview(null);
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
            const selectedVersion = versionResponse.data.find((item) => item.id === id) || activeResponse.data;
            if (selectedVersion.status === "active") {
                const response = await api.get("/api/admin/policy-versions/" + id + "/form-fields");
                setFormFields(response.data || []);
            } else {
                const response = await api.get("/api/admin/policy-versions/" + id + "/form-fields");
                setFormFields(response.data || []);
            }
            setEditingFieldId(null);
            setFieldDraft({
                category_code: "", field_key: "", label: "", field_type: "text",
                placeholder: "", helper_text: "", is_required: false,
                validation_config: {}, options: [], display_order: 0, is_active: true,
            });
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

    const resetFieldDraft = () => {
        setEditingFieldId(null);
        setFieldDraft({
            category_code: "", field_key: "", label: "", field_type: "text",
            placeholder: "", helper_text: "", is_required: false,
            validation_config: {}, options: [], display_order: 0, is_active: true,
        });
    };

    const saveFormField = async (event) => {
        event.preventDefault();
        setBusy(true);
        setError("");
        setMessage("");
        const payload = {
            ...fieldDraft,
            category_code: fieldDraft.category_code || null,
            options: ["select", "multiselect"].includes(fieldDraft.field_type)
                ? (Array.isArray(fieldDraft.options) ? fieldDraft.options : [])
                : null,
            display_order: Number(fieldDraft.display_order) || 0,
        };
        try {
            if (editingFieldId) {
                await api.patch(
                    "/api/admin/policy-versions/" + selectedId + "/form-fields/" + editingFieldId,
                    payload
                );
                setMessage("Policy form field updated.");
            } else {
                await api.post("/api/admin/policy-versions/" + selectedId + "/form-fields", payload);
                setMessage("Policy form field created.");
            }
            await load(selectedId);
        } catch (err) {
            setError(typeof err.response?.data?.detail === "string"
                ? err.response.data.detail
                : JSON.stringify(err.response?.data?.detail || err.message || "Unable to save form field."));
        } finally {
            setBusy(false);
        }
    };

    const editFormField = (field) => {
        setEditingFieldId(field.id);
        setFieldDraft({
            category_code: field.category_code || "",
            field_key: field.field_key,
            label: field.label,
            field_type: field.field_type,
            placeholder: field.placeholder || "",
            helper_text: field.helper_text || "",
            is_required: Boolean(field.is_required),
            validation_config: field.validation_config || {},
            options: field.options || [],
            display_order: field.display_order ?? 0,
            is_active: Boolean(field.is_active),
        });
    };

    const loadActivationPreview = async () => {
        setPreviewLoading(true);
        setError("");
        setActivationPreview(null);
        try {
            const response = await api.get(
                "/api/admin/policy-versions/" + selectedId + "/activation-preview"
            );
            setActivationPreview(response.data);
        } catch (err) {
            setError(typeof err.response?.data?.detail === "string"
                ? err.response.data.detail
                : JSON.stringify(err.response?.data?.detail || err.message || "Unable to generate activation preview."));
        } finally {
            setPreviewLoading(false);
        }
    };

    const loadSlaPreview = async () => {
        setSlaPreviewLoading(true);
        setSlaPreview(null);
        setError("");
        try {
            const response = await api.get(
                "/api/admin/policy-versions/" + selectedId + "/sla-recalculation-preview"
            );
            setSlaPreview(response.data);
        } catch (err) {
            setError(typeof err.response?.data?.detail === "string"
                ? err.response.data.detail
                : JSON.stringify(err.response?.data?.detail || err.message || "Unable to generate SLA recalculation preview."));
        } finally {
            setSlaPreviewLoading(false);
        }
    };

    const applySlaRecalculation = async () => {
        if (!slaPreview || slaPreview.policy?.id !== selectedId) {
            setError("Generate and review the SLA recalculation preview first.");
            return;
        }
        const count = slaPreview.counts.actual_changes;
        if (!count) {
            setMessage("No existing grievance SLA changes are required.");
            return;
        }
        if (!window.confirm("You are about to update SLA snapshots and deadlines for " + count + " existing open grievances using " + slaPreview.policy.version_code + ". Completed/rejected cases are excluded. Department task deadlines will not change. Continue?")) return;
        setBusy(true);
        setError("");
        try {
            const response = await api.post(
                "/api/admin/policy-versions/" + selectedId + "/sla-recalculate",
                { preview_fingerprint: slaPreview.preview_fingerprint, confirm: true }
            );
            setSlaPreview(null);
            setMessage(response.data.message || "Existing grievance SLAs recalculated.");
            await load(selectedId);
        } catch (err) {
            if (err.response?.status === 409) setSlaPreview(null);
            setError(typeof err.response?.data?.detail === "string"
                ? err.response.data.detail
                : JSON.stringify(err.response?.data?.detail || err.message || "SLA recalculation failed."));
        } finally {
            setBusy(false);
        }
    };

    const activate = async () => {
        if (!activationPreview || activationPreview.draft?.id !== selectedId) {
            setError("Generate and review the activation impact preview before activating this policy.");
            return;
        }
        if (!window.confirm("I have reviewed the policy impact. Activate this version for new grievance submissions?")) return;
        setBusy(true);
        setError("");
        try {
            await api.post("/api/admin/policy-versions/" + selectedId + "/activate", {
                preview_fingerprint: activationPreview.preview_fingerprint,
            });
            setActivationPreview(null);
            setMessage("Policy version activated successfully.");
            await load(selectedId);
        } catch (err) {
            if (err.response?.status === 409) setActivationPreview(null);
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
                    {selected?.status === "draft" && (
                        <div className="mb-5 space-y-3">
                            <div className="flex flex-wrap justify-end gap-2">
                                <Button variant="secondary" loading={previewLoading} onClick={loadActivationPreview} icon={FileText}>
                                    {activationPreview ? "Refresh impact preview" : "Preview activation impact"}
                                </Button>
                                <Button loading={busy} disabled={!activationPreview || activationPreview.draft?.id !== selectedId} onClick={activate} icon={ShieldCheck}>
                                    Activate draft
                                </Button>
                            </div>
                            {!activationPreview && <p className="text-right text-xs text-slate-500">Review the impact preview before activation is enabled.</p>}
                            <div className="mt-4 rounded-xl border border-rose-200 bg-rose-50/40 p-4">
                                <div className="flex flex-wrap items-center justify-between gap-3">
                                    <div>
                                        <h3 className="text-sm font-semibold text-slate-900">Existing grievance SLA recalculation</h3>
                                        <p className="mt-1 text-xs text-slate-600">Separate from policy activation. Requires a fresh preview and explicit confirmation.</p>
                                    </div>
                                    <div className="flex flex-wrap gap-2">
                                        <Button size="sm" variant="secondary" loading={slaPreviewLoading} onClick={loadSlaPreview} icon={FileText}>Preview SLA changes</Button>
                                        <Button size="sm" variant="danger" loading={busy} disabled={selected?.status !== "active" || !slaPreview || slaPreview.policy?.id !== selectedId || slaPreview.counts.actual_changes === 0} onClick={applySlaRecalculation}>Apply recalculation</Button>
                                    </div>
                                </div>
                                {slaPreview && <div className="mt-3 space-y-3 rounded-lg border border-rose-200 bg-white p-3">
                                    <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
                                        <ImpactCount label="Matched grievances" count={slaPreview.counts.matched_grievances} />
                                        <ImpactCount label="Eligible open" count={slaPreview.counts.eligible_open_grievances} />
                                        <ImpactCount label="Will change" count={slaPreview.counts.actual_changes} />
                                        <ImpactCount label="Excluded terminal" count={slaPreview.counts.excluded_terminal_grievances} />
                                    </div>
                                    <p className="text-xs text-slate-600">{slaPreview.safety.note}</p>
                                    {selected?.status === "draft" && <p className="text-xs text-amber-800">Draft policy preview only. Activate this policy first, then generate a fresh preview before applying SLA changes to existing grievances.</p>}
                                    <p className="text-xs font-medium text-rose-800">This changes existing grievance SLA snapshots and due dates. It does not change department task deadlines.</p>
                                    <div className="max-h-64 space-y-2 overflow-y-auto">
                                        {slaPreview.changes.slice(0, 100).map((change) => <div key={change.grievance_id} className="rounded-lg border border-slate-100 p-2 text-xs text-slate-700">
                                            <p className="font-semibold">Grievance #{change.grievance_id} · {change.category_code} · {change.status}</p>
                                            <p className="mt-1">SLA: {formatImpactValue(change.old_sla_days)} → {change.new_sla_days} days</p>
                                            <p>Deadline: {change.old_due_at ? new Date(change.old_due_at).toLocaleString() : "Not set"} → {new Date(change.new_due_at).toLocaleString()}</p>
                                        </div>)}
                                        {slaPreview.changes.length > 100 && <p className="text-xs text-slate-500">Showing first 100 of {slaPreview.changes.length} changes. All eligible changes are included in the confirmation and audit.</p>}
                                        {!slaPreview.changes.length && <p className="text-xs text-slate-500">No SLA changes are required.</p>}
                                    </div>
                                </div>}
                            </div>
                            {activationPreview && <div className="space-y-4 rounded-xl border border-amber-200 bg-amber-50/60 p-4">
                                <div>
                                    <h3 className="text-sm font-semibold text-slate-900">Activation impact review</h3>
                                    <p className="mt-1 text-xs text-slate-600">
                                        Comparing {activationPreview.draft.version_code} with current active {activationPreview.current_active.version_code}. This preview does not change policy data.
                                    </p>
                                </div>
                                <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
                                    <ImpactCount label="Categories added" count={activationPreview.category_changes.added.length} />
                                    <ImpactCount label="Categories removed" count={activationPreview.category_changes.removed.length} />
                                    <ImpactCount label="Categories modified" count={activationPreview.category_changes.modified.length} />
                                    <ImpactCount label="Form fields modified" count={activationPreview.form_field_changes.modified.length} />
                                    <ImpactCount label="Form fields added" count={activationPreview.form_field_changes.added.length} />
                                    <ImpactCount label="Form fields removed" count={activationPreview.form_field_changes.removed.length} />
                                    <ImpactCount label="Existing grievances" count={activationPreview.existing_grievances.count_using_current_policy} />
                                </div>
                                {(activationPreview.category_changes.added.length > 0 || activationPreview.category_changes.removed.length > 0) && <div className="text-xs text-slate-700">
                                    <p className="font-semibold">Category membership changes</p>
                                    {activationPreview.category_changes.added.length > 0 && <p className="mt-1">Added: {activationPreview.category_changes.added.join(", ")}</p>}
                                    {activationPreview.category_changes.removed.length > 0 && <p className="mt-1">Removed: {activationPreview.category_changes.removed.join(", ")}</p>}
                                </div>}
                                {activationPreview.category_changes.modified.length > 0 && <div>
                                    <p className="mb-2 text-xs font-semibold text-slate-700">Modified category rules</p>
                                    <div className="space-y-2">{activationPreview.category_changes.modified.map((item) => <div key={item.category_code} className="rounded-lg border border-amber-200 bg-white p-3">
                                        <p className="text-xs font-semibold">{item.category_code}</p>
                                        <div className="mt-2 grid gap-1 sm:grid-cols-2">{Object.entries(item.changes).map(([key, change]) => <p key={key} className="text-xs text-slate-600"><span className="font-medium">{key.replaceAll("_", " ")}:</span> {formatImpactValue(change.from)} → {formatImpactValue(change.to)}</p>)}</div>
                                    </div>)}</div>
                                </div>}
                                {(activationPreview.form_field_changes.added.length > 0 || activationPreview.form_field_changes.removed.length > 0 || activationPreview.form_field_changes.modified.length > 0) && <div>
                                    <p className="mb-2 text-xs font-semibold text-slate-700">Citizen form field changes</p>
                                    <div className="space-y-1 text-xs text-slate-600">
                                        {activationPreview.form_field_changes.added.map((item) => <p key={"a-" + item.category_code + item.field_key}>Added: {item.label} ({item.category_code || "Global"})</p>)}
                                        {activationPreview.form_field_changes.removed.map((item) => <p key={"r-" + item.category_code + item.field_key}>Removed: {item.label} ({item.category_code || "Global"})</p>)}
                                        {activationPreview.form_field_changes.modified.map((item) => <p key={"m-" + item.category_code + item.field_key}>Modified: {item.label} ({item.category_code || "Global"}) — {Object.keys(item.changes).join(", ")}</p>)}
                                    </div>
                                </div>}
                                <div className="rounded-lg border border-slate-200 bg-white p-3 text-xs text-slate-700">
                                    <p className="font-semibold">Existing grievance protection</p>
                                    <p className="mt-1">{activationPreview.existing_grievances.behavior}</p>
                                    {activationPreview.existing_grievances.sla_snapshot && <div className="mt-3 grid gap-2 sm:grid-cols-3">
                                        <ImpactCount label="With SLA snapshot" count={activationPreview.existing_grievances.sla_snapshot.with_sla_days_snapshot} />
                                        <ImpactCount label="With SLA due date" count={activationPreview.existing_grievances.sla_snapshot.with_sla_due_date} />
                                        <ImpactCount label="Without SLA snapshot" count={activationPreview.existing_grievances.sla_snapshot.without_sla_snapshot} />
                                    </div>}
                                    {activationPreview.existing_grievances.sla_snapshot && <p className="mt-2 text-amber-800">{activationPreview.existing_grievances.sla_snapshot.behavior}</p>}
                                    <p className="mt-2">{activationPreview.activation_effect}</p>
                                </div>
                            </div>}
                        </div>
                    )}
                    {selected && (
                        <section className="mt-6 border-t border-slate-200 pt-5">
                            <div className="mb-3">
                                <h3 className="text-base font-semibold text-slate-900">Citizen intake form fields</h3>
                                <p className="mt-1 text-xs text-slate-500">Configure global fields or fields shown only for a selected grievance category. Only draft versions can be changed.</p>
                            </div>
                            {selected.status === "draft" && (
                                <form onSubmit={saveFormField} className="mb-4 grid gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4 sm:grid-cols-2">
                                    <label className="text-xs text-slate-600">Field key
                                        <input required pattern="[a-z][a-z0-9_]*" minLength={2} maxLength={80} value={fieldDraft.field_key} onChange={(e) => setFieldDraft({ ...fieldDraft, field_key: e.target.value })} placeholder="nearest_landmark" className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm" />
                                    </label>
                                    <label className="text-xs text-slate-600">Citizen-facing label
                                        <input required maxLength={160} value={fieldDraft.label} onChange={(e) => setFieldDraft({ ...fieldDraft, label: e.target.value })} placeholder="Nearest landmark" className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm" />
                                    </label>
                                    <label className="text-xs text-slate-600">Field scope
                                        <select value={fieldDraft.category_code} onChange={(e) => setFieldDraft({ ...fieldDraft, category_code: e.target.value })} className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm">
                                            <option value="">Global — all categories</option>
                                            {categories.map((item) => <option key={item.category_code} value={item.category_code}>{item.category_code} · {item.category}</option>)}
                                        </select>
                                    </label>
                                    <label className="text-xs text-slate-600">Field type
                                        <select value={fieldDraft.field_type} onChange={(e) => setFieldDraft({ ...fieldDraft, field_type: e.target.value, options: [], validation_config: {} })} className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm">
                                            {["text", "textarea", "number", "date", "select", "multiselect", "checkbox", "file"].map((type) => <option key={type} value={type}>{type}</option>)}
                                        </select>
                                    </label>
                                    <label className="text-xs text-slate-600">Placeholder
                                        <input maxLength={255} value={fieldDraft.placeholder} onChange={(e) => setFieldDraft({ ...fieldDraft, placeholder: e.target.value })} className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm" />
                                    </label>
                                    <label className="text-xs text-slate-600">Helper text
                                        <input value={fieldDraft.helper_text} onChange={(e) => setFieldDraft({ ...fieldDraft, helper_text: e.target.value })} className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm" />
                                    </label>
                                    {["select", "multiselect"].includes(fieldDraft.field_type) && (
                                        <label className="text-xs text-slate-600 sm:col-span-2">Options (one per line)
                                            <textarea required rows={3} value={(fieldDraft.options || []).join("\n")} onChange={(e) => setFieldDraft({ ...fieldDraft, options: e.target.value.split("\n").map((value) => value.trim()).filter(Boolean) })} placeholder={"Road\nWater\nElectricity"} className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm" />
                                        </label>
                                    )}
                                    {["text", "textarea"].includes(fieldDraft.field_type) && (
                                        <>
                                            <label className="text-xs text-slate-600">Minimum characters
                                                <input type="number" min="0" value={fieldDraft.validation_config?.min_length ?? ""} onChange={(e) => setFieldDraft({ ...fieldDraft, validation_config: { ...fieldDraft.validation_config, min_length: e.target.value === "" ? undefined : Number(e.target.value) } })} className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm" />
                                            </label>
                                            <label className="text-xs text-slate-600">Maximum characters
                                                <input type="number" min="0" value={fieldDraft.validation_config?.max_length ?? ""} onChange={(e) => setFieldDraft({ ...fieldDraft, validation_config: { ...fieldDraft.validation_config, max_length: e.target.value === "" ? undefined : Number(e.target.value) } })} className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm" />
                                            </label>
                                        </>
                                    )}
                                    {fieldDraft.field_type === "text" && (
                                        <label className="text-xs text-slate-600 sm:col-span-2">Regular expression (optional)
                                            <input value={fieldDraft.validation_config?.pattern || ""} onChange={(e) => setFieldDraft({ ...fieldDraft, validation_config: { ...fieldDraft.validation_config, pattern: e.target.value || undefined } })} placeholder="^[A-Za-z ]+$" className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm" />
                                        </label>
                                    )}
                                    {fieldDraft.field_type === "number" && (
                                        <>
                                            <label className="text-xs text-slate-600">Minimum value
                                                <input type="number" value={fieldDraft.validation_config?.min ?? ""} onChange={(e) => setFieldDraft({ ...fieldDraft, validation_config: { ...fieldDraft.validation_config, min: e.target.value === "" ? undefined : Number(e.target.value) } })} className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm" />
                                            </label>
                                            <label className="text-xs text-slate-600">Maximum value
                                                <input type="number" value={fieldDraft.validation_config?.max ?? ""} onChange={(e) => setFieldDraft({ ...fieldDraft, validation_config: { ...fieldDraft.validation_config, max: e.target.value === "" ? undefined : Number(e.target.value) } })} className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm" />
                                            </label>
                                        </>
                                    )}
                                    {fieldDraft.field_type === "file" && (
                                        <>
                                            <label className="text-xs text-slate-600">Maximum file size (MB)
                                                <input type="number" min="0" value={fieldDraft.validation_config?.max_size_mb ?? ""} onChange={(e) => setFieldDraft({ ...fieldDraft, validation_config: { ...fieldDraft.validation_config, max_size_mb: e.target.value === "" ? undefined : Number(e.target.value) } })} className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm" />
                                            </label>
                                            <label className="text-xs text-slate-600">Allowed extensions (comma-separated)
                                                <input value={(fieldDraft.validation_config?.allowed_extensions || []).join(", ")} onChange={(e) => setFieldDraft({ ...fieldDraft, validation_config: { ...fieldDraft.validation_config, allowed_extensions: e.target.value.split(",").map((value) => value.trim().replace(/^\\./, "").toLowerCase()).filter(Boolean) } })} placeholder="jpg, png, pdf" className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm" />
                                            </label>
                                        </>
                                    )}
                                    <label className="text-xs text-slate-600">Display order
                                        <input type="number" min="0" value={fieldDraft.display_order} onChange={(e) => setFieldDraft({ ...fieldDraft, display_order: e.target.value })} className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm" />
                                    </label>
                                    <div className="flex flex-wrap items-center gap-4 text-xs text-slate-700 sm:col-span-2">
                                        <label className="flex items-center gap-2"><input type="checkbox" checked={fieldDraft.is_required} onChange={(e) => setFieldDraft({ ...fieldDraft, is_required: e.target.checked })} />Required</label>
                                        <label className="flex items-center gap-2"><input type="checkbox" checked={fieldDraft.is_active} onChange={(e) => setFieldDraft({ ...fieldDraft, is_active: e.target.checked })} />Active</label>
                                    </div>
                                    <div className="flex justify-end gap-2 sm:col-span-2">
                                        {editingFieldId && <Button type="button" size="sm" variant="secondary" onClick={resetFieldDraft}>Cancel edit</Button>}
                                        <Button type="submit" size="sm" loading={busy} icon={Save}>{editingFieldId ? "Update field" : "Add field"}</Button>
                                    </div>
                                </form>
                            )}
                            <div className="space-y-2">
                                {formFields.length ? formFields.map((field) => (
                                    <div key={field.id} className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 p-3">
                                        <div className="min-w-0">
                                            <p className="text-sm font-semibold text-slate-900">{field.label} <span className="font-normal text-slate-400">({field.field_key})</span></p>
                                            <p className="mt-1 text-xs text-slate-500">
                                                {field.category_code || "Global"} · {field.field_type} · {field.is_required ? "Required" : "Optional"} · {field.is_active ? "Active" : "Inactive"} · Order {field.display_order}
                                            </p>
                                        </div>
                                        {selected.status === "draft" && <Button size="sm" variant="secondary" onClick={() => editFormField(field)}>Edit</Button>}
                                    </div>
                                )) : <p className="rounded-lg bg-slate-50 p-4 text-sm text-slate-500">No form fields configured for this policy version.</p>}
                            </div>
                        </section>
                    )}
                    <div className="space-y-3">
                        {categories.map((item) => <CategoryRule key={item.category_code} item={item} editable={selected?.status === "draft"} busy={busy} onSave={updateCategory} />)}
                        {!categories.length && <p className="py-6 text-center text-sm text-slate-500">No category rules available for this version.</p>}
                    </div>
                </Card>
            </div>
        </div>
    );
}

function formatImpactValue(value) {
    if (value === null || value === undefined || value === "") return "—";
    if (typeof value === "object") return JSON.stringify(value);
    if (typeof value === "boolean") return value ? "Yes" : "No";
    return String(value);
}

function ImpactCount({ label, count }) {
    return <div className="rounded-lg border border-slate-200 bg-white p-3">
        <p className="text-xl font-bold text-slate-900">{count}</p>
        <p className="mt-1 text-xs text-slate-500">{label}</p>
    </div>;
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
