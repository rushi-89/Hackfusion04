import { useEffect, useRef, useState } from "react";
import { CheckCircle2, FileText, MapPin, Send, Mic, MicOff } from "lucide-react";
import api from "../../services/api";
import Button from "../../components/common/Button";
import Notice from "../../components/common/Notice";
import { Input, Textarea } from "../../components/common/FormFields";
import { getErrorMessage } from "../../utils/errors";


const EMPTY_FORM = { title: "", description: "", location: "" };

function SubmitGrievance() {
    const [form, setForm] = useState(EMPTY_FORM);
    const [submitting, setSubmitting] = useState(false);
    const [error, setError] = useState("");
    const [submitted, setSubmitted] = useState(null);
    const [matches, setMatches] = useState([]);
    const [checkingMatches, setCheckingMatches] = useState(false);
    const [supported, setSupported] = useState(null);
    const [speechLanguage, setSpeechLanguage] = useState("mr-IN");
    const [isListening, setIsListening] = useState(false);
    const [speechMessage, setSpeechMessage] = useState("");
    const [categories, setCategories] = useState([]);
    const [classification, setClassification] = useState(null);
    const [selectedCategory, setSelectedCategory] = useState("");
    const [classifying, setClassifying] = useState(false);
    const recognitionRef = useRef(null);

    useEffect(() => {
        api.get("/api/categories/").then((response) => setCategories(response.data || [])).catch(() => setCategories([]));
        return () => recognitionRef.current?.stop();
    }, []);

    const toggleSpeechInput = () => {
        if (isListening) {
            recognitionRef.current?.stop();
            setIsListening(false);
            return;
        }
        const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
        if (!SpeechRecognition) {
            setSpeechMessage("Speech recognition is not supported in this browser. Please use the text field or try Chrome or Edge.");
            return;
        }
        const recognition = new SpeechRecognition();
        recognition.lang = speechLanguage;
        recognition.continuous = false;
        recognition.interimResults = false;
        recognition.maxAlternatives = 1;
        recognition.onstart = () => {
            setIsListening(true);
            setSpeechMessage("Listening… speak clearly, then pause to add your words.");
        };
        recognition.onresult = (event) => {
            const transcript = event.results?.[0]?.[0]?.transcript?.trim();
            if (transcript) {
                setForm((current) => ({ ...current, description: current.description.trim() ? current.description.trim() + " " + transcript : transcript }));
                setMatches([]);
                setClassification(null);
                setSelectedCategory("");
                setError("");
                setSpeechMessage("Speech added to your complaint. You can edit the text before submitting.");
            }
        };
        recognition.onerror = (event) => {
            const messages = {
                "not-allowed": "Microphone access is blocked. Allow microphone access in your browser settings and try again.",
                "no-speech": "No speech was detected. Please try again.",
                "audio-capture": "No microphone was found. Check your microphone and try again.",
                network: "Speech recognition could not connect. Please try again or type your complaint.",
            };
            setSpeechMessage(messages[event.error] || "Speech recognition stopped. Please try again or type your complaint.");
            setIsListening(false);
        };
        recognition.onend = () => setIsListening(false);
        recognitionRef.current = recognition;
        setSpeechMessage("");
        try { recognition.start(); } catch {
            setIsListening(false);
            setSpeechMessage("Could not start the microphone. Please try again.");
        }
    };

    const handleChange = (event) => {
        const { name, value } = event.target;
        setForm((current) => ({ ...current, [name]: value }));
        setMatches([]);
        setClassification(null);
        setSelectedCategory("");
        setError("");
    };

    const searchSimilar = async () => {
        setCheckingMatches(true);
        setError("");
        setMatches([]);
        try {
            const response = await api.post("/api/grievances/similar", { title: form.title.trim(), description: form.description.trim(), location: form.location.trim() });
            setMatches(response.data.matches || []);
            if (!response.data.matches?.length) setError("No similar open grievances were found. You can submit your complaint normally.");
        } catch (err) { setError(getErrorMessage(err)); }
        finally { setCheckingMatches(false); }
    };

    const supportExisting = async (match) => {
        setCheckingMatches(true); setError("");
        try {
            const response = await api.post("/api/grievances/" + match.id + "/support", { title: form.title.trim(), description: form.description.trim(), location: form.location.trim() });
            setSupported({ ...match, ...response.data });
        } catch (err) { setError(getErrorMessage(err)); }
        finally { setCheckingMatches(false); }
    };
    const classifyComplaint = async () => {
        setClassifying(true);
        setError("");
        setClassification(null);
        setSelectedCategory("");
        try {
            const response = await api.post("/api/grievances/classify", {
                title: form.title.trim(),
                description: form.description.trim(),
                location: form.location.trim(),
            });
            const result = response.data;
            setClassification(result);
            if (result.suggested_category?.category_code) setSelectedCategory(result.suggested_category.category_code);
            if (!result.suggested_category) setError("AI could not confidently suggest a category. Please select the correct category manually.");
        } catch (err) {
            setError(getErrorMessage(err));
        } finally {
            setClassifying(false);
        }
    };

    const handleSubmit = async (event) => {
        event.preventDefault();
        setSubmitting(true);
        setError("");
        try {
            const response = await api.post("/api/grievances/", {
                title: form.title.trim(),
                description: form.description.trim(),
                location: form.location.trim(),
                confirmed_category_code: selectedCategory || null,
            });
            setSubmitted(response.data);
            setForm(EMPTY_FORM);
        } catch (err) {
            setError(getErrorMessage(err));
        } finally {
            setSubmitting(false);
        }
    };

    if (supported) {
        const id = supported.grievance_id || supported.id;
        return (
            <div className="mx-auto max-w-2xl rounded-2xl border border-beige bg-white p-8 text-center shadow-sm">
                <div className="mx-auto flex h-16 w-16 items-center justify-center rounded-full bg-green-50 text-green-600"><CheckCircle2 size={34} /></div>
                <h1 className="mt-5 text-2xl font-bold text-slate-800">You supported an existing grievance</h1>
                <p className="mt-2 text-sm text-slate-600">Your complaint has been linked to grievance <strong>#{id}</strong>. You will receive updates along with the other supporting citizens.</p>
                <p className="mt-3 text-sm text-slate-500">Total citizens reporting this issue: {supported.supporter_count}</p>
                <div className="mt-6 flex justify-center gap-3"><Button to={"/citizen/grievances/" + id}>View grievance</Button><Button to="/citizen/grievances" variant="secondary">My grievances</Button></div>
            </div>
        );
    }

    if (submitted) {
        const needsReview = submitted.status === "pending_review";
        return (
            <div className="mx-auto max-w-2xl">
                <div className="rounded-2xl border border-beige bg-white p-8 text-center shadow-sm">
                    <div className={`mx-auto flex h-16 w-16 items-center justify-center rounded-full ${needsReview ? "bg-amber-50 text-amber-600" : "bg-green-50 text-green-600"}`}>
                        <CheckCircle2 size={34} />
                    </div>
                    <h1 className="mt-5 text-2xl font-bold text-slate-800">Grievance submitted</h1>
                    <p className="mt-2 text-sm text-slate-500">
                        Your Grievance ID is <strong className="text-sage">#{submitted.id}</strong>.
                    </p>
                    <div className="mt-6 space-y-3 rounded-xl bg-cream p-5 text-left">
                        <div>
                            <p className="text-xs text-slate-500">Complaint</p>
                            <p className="text-sm font-semibold">{submitted.title}</p>
                        </div>
                        <div>
                            <p className="text-xs text-slate-500">Location</p>
                            <p className="text-sm font-medium">{submitted.location}</p>
                        </div>
                        <div>
                            <p className="text-xs text-slate-500">Status</p>
                            <p className="text-sm font-medium">{needsReview ? "Waiting for System Admin review" : "Forwarded to the responsible department"}</p>
                        </div>
                    </div>
                    {needsReview ? (
                        <Notice tone="info" className="mt-5 text-left">
                            Our AI system has sent your grievance for additional verification. A System Admin will review it before it is forwarded to the responsible department. You can track its status from My Grievances.
                        </Notice>
                    ) : (
                        <Notice tone="success" className="mt-5 text-left">
                            Our AI system identified the responsible category and department. Your grievance has been forwarded to that department.
                        </Notice>
                    )}
                    <div className="mt-7 flex flex-wrap justify-center gap-3">
                        <Button to={`/citizen/grievances/${submitted.id}`}>View grievance</Button>
                        <Button to="/citizen/grievances" variant="secondary">My grievances</Button>
                        <Button variant="ghost" onClick={() => setSubmitted(null)}>Submit another</Button>
                    </div>
                </div>
            </div>
        );
    }

    return (
        <div className="mx-auto max-w-4xl space-y-6">
            <div>
                <h1 className="text-2xl font-bold text-slate-800">Submit a Grievance</h1>
                <p className="mt-2 text-sm text-slate-500">
                    Describe the issue and where it happened. GrievSathi AI will identify the category and responsible department for you.
                </p>
            </div>

            <form onSubmit={handleSubmit} className="space-y-6 rounded-2xl border border-beige bg-white p-6 shadow-sm sm:p-8">
                <div className="flex items-center gap-3 border-b border-beige pb-5">
                    <div className="rounded-xl bg-sage-light/30 p-3 text-sage"><FileText size={22} /></div>
                    <div>
                        <h2 className="font-semibold">Complaint Information</h2>
                        <p className="text-xs text-slate-500">Our AI agents will classify and route your complaint.</p>
                    </div>
                </div>

                <Input
                    label="Complaint title"
                    name="title"
                    value={form.title}
                    onChange={handleChange}
                    placeholder="e.g. Water pipeline leaking near my home"
                    maxLength={200}
                    minLength={3}
                    required
                />

                <div>
                    <div className="mb-2 flex flex-wrap items-center justify-between gap-3">
                        <label htmlFor="grievance-description" className="block text-sm font-medium text-slate-700">
                            Complaint description <span className="text-red-500">*</span>
                        </label>
                        <div className="flex items-center gap-2">
                            <label htmlFor="speech-language" className="sr-only">Speech language</label>
                            <select id="speech-language" value={speechLanguage} onChange={(event) => setSpeechLanguage(event.target.value)} disabled={isListening} className="rounded-lg border border-beige bg-white px-2 py-2 text-xs text-slate-700" aria-label="Speech language">
                                <option value="mr-IN">मराठी</option>
                                <option value="hi-IN">हिन्दी</option>
                                <option value="en-IN">English (India)</option>
                            </select>
                            <Button type="button" size="sm" variant="secondary" onClick={toggleSpeechInput}>
                                {isListening ? <MicOff size={16} /> : <Mic size={16} />}
                                {isListening ? "Stop" : "Speak"}
                            </Button>
                        </div>
                    </div>
                    <Textarea name="description" id="grievance-description" value={form.description} onChange={handleChange} placeholder="Type your complaint here, or use Speak to dictate it in Marathi, Hindi or English." rows={5} minLength={10} maxLength={10000} required />
                    <p className="mt-1.5 text-xs text-slate-500">You can type and edit the text at any time. Speech is added to the existing description.</p>
                    {speechMessage && <p role="status" aria-live="polite" className={"mt-2 text-xs " + (isListening ? "text-sage" : "text-slate-500")}>{speechMessage}</p>}
                </div>

                <Input
                    label="Issue location"
                    name="location"
                    value={form.location}
                    onChange={handleChange}
                    placeholder="Enter area, street, landmark, taluka or city"
                    icon={MapPin}
                    maxLength={255}
                    minLength={2}
                    required
                />

                <div className="rounded-xl border border-beige bg-cream/40 p-4">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                        <div><p className="text-sm font-semibold text-slate-800">AI category suggestion</p><p className="mt-1 text-xs text-slate-500">Analyse complaints written in Marathi, Hindi or English.</p></div>
                        <Button type="button" variant="secondary" onClick={classifyComplaint} loading={classifying} disabled={form.title.trim().length < 3 || form.description.trim().length < 10 || form.location.trim().length < 2}>Analyse complaint</Button>
                    </div>
                    {classification?.suggested_category && <div className="mt-3 rounded-lg border border-sage/30 bg-white p-3">
                        <p className="text-xs text-slate-500">AI suggested category</p>
                        <p className="mt-1 text-sm font-semibold text-slate-800">{classification.suggested_category.category} — {classification.suggested_category.subcategory}</p>
                        <p className="mt-1 text-xs text-slate-600">Department: {classification.suggested_category.department_name || "Not available"} · Confidence: {Math.round((classification.confidence || 0) * 100)}%</p>
                    </div>}
                    <label htmlFor="confirmed-category" className="mt-3 block text-sm font-medium text-slate-700">Confirm or choose the correct category</label>
                    <select id="confirmed-category" value={selectedCategory} onChange={(event) => setSelectedCategory(event.target.value)} className="mt-1 w-full rounded-lg border border-beige bg-white px-3 py-2 text-sm text-slate-700">
                        <option value="">Select a category (optional)</option>
                        {categories.map((item) => <option key={item.category_code} value={item.category_code}>{item.category_code} — {item.category} / {item.subcategory}</option>)}
                    </select>
                    {selectedCategory && <p className="mt-2 text-xs text-slate-600">Your selected category is checked against policy before routing.</p>}
                </div>

                <div className="border-t border-beige pt-5">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                        <div><p className="text-sm font-semibold text-slate-800">Check for an existing complaint</p><p className="mt-1 text-xs text-slate-500">Find open reports about the same issue and add your support instead of creating a duplicate.</p></div>
                        <Button type="button" variant="secondary" onClick={searchSimilar} loading={checkingMatches} disabled={form.title.trim().length < 3 || form.description.trim().length < 10 || form.location.trim().length < 2}>Find similar grievances</Button>
                    </div>
                    {matches.length > 0 && <div className="mt-4 space-y-3">
                        <Notice tone="info">We found potentially related open grievances. Review the details before deciding whether to support one.</Notice>
                        {matches.map((match) => <article key={match.id} className="rounded-xl border border-beige p-4">
                            <div className="flex flex-wrap items-center justify-between gap-2"><p className="text-sm font-semibold text-slate-800">Grievance #{match.id}: {match.title}</p><span className="rounded-full bg-sage-light/30 px-2 py-1 text-xs font-semibold text-sage">{match.similarity_score}% match</span></div>
                            <p className="mt-2 text-xs text-slate-600">{match.description}</p>
                            <p className="mt-2 text-xs text-slate-500">Location: {match.location || "Not provided"} · {match.supporter_count} citizen(s) reporting</p>
                            <Button type="button" size="sm" className="mt-3" onClick={() => supportExisting(match)} loading={checkingMatches}>Support this grievance</Button>
                        </article>)}
                    </div>}
                </div>
                <Notice tone="info">
                    AI can suggest a category in Marathi, Hindi or English. Confirm or correct it above. Sensitive or uncertain cases are still checked by the System Admin.
                </Notice>

                {error && <Notice tone="error">{error}</Notice>}

                <div className="flex justify-end border-t border-beige pt-5">
                    <Button type="submit" icon={Send} loading={submitting}>
                        Submit grievance
                    </Button>
                </div>
            </form>
        </div>
    );
}

export default SubmitGrievance;
