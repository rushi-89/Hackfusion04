import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
    ArrowLeft, ArrowRight, AudioLines, BadgeCheck, CalendarClock, Camera,
    Check, ChevronDown, CircleHelp, FileImage, FilePlus2, ImagePlus,
    Landmark, MapPin, MapPinned, Mic, MicOff, Navigation, ShieldCheck,
    Sparkles, UsersRound,
    Volume2, VolumeX, X, Zap,
} from "lucide-react";
import api from "../../services/api";
import Button from "../common/Button";
import Notice from "../common/Notice";
import { getErrorMessage } from "../../utils/errors";
import { useLocale } from "../../context/LocaleContext";


// Administrative location data is sourced from the Government of India's
// Local Government Directory (LGD) through the public, read-only LGD JSON API.
const LGD_API = "https://lgd-json-api.vercel.app/api";

async function fetchLocationOptions(resource, params = {}) {
    const query = new URLSearchParams({ ...params, limit: "100", page: "1" });
    const response = await fetch(`${LGD_API}/${resource}?${query.toString()}`);
    if (!response.ok) throw new Error(`Location lookup failed (${response.status})`);
    const payload = await response.json();
    const rows = Array.isArray(payload) ? payload : (payload.data || payload.results || []);
    const pagination = payload.pagination || {};
    const totalPages = Math.max(1, Number(pagination.totalPages || pagination.pages || 1));
    const allRows = [...rows];
    for (let page = 2; page <= Math.min(totalPages, 20); page += 1) {
        const pageQuery = new URLSearchParams({ ...params, limit: "100", page: String(page) });
        const pageResponse = await fetch(`${LGD_API}/${resource}?${pageQuery.toString()}`);
        if (!pageResponse.ok) break;
        const pagePayload = await pageResponse.json();
        const pageRows = Array.isArray(pagePayload) ? pagePayload : (pagePayload.data || pagePayload.results || []);
        allRows.push(...pageRows);
    }
    return allRows.map((item) => ({
        code: String(item.code ?? item.stateCode ?? item.districtCode ?? item.subdistrictCode ?? item.ulbCode ?? item.lgdCode ?? item.id ?? ""),
        name: String(item.name ?? item.stateName ?? item.districtName ?? item.subdistrictName ?? item.cityName ?? item.ulbName ?? "")
    })).filter((item) => item.name).sort((a, b) => a.name.localeCompare(b.name));
}

function LocationSelect({ label, value, placeholder, options, disabled, loading, required = true, onChange }) {
    return (
        <SectionField label={label} required={required}>
            <div className="relative">
                <select
                    aria-label={label}
                    value={value}
                    disabled={disabled || loading}
                    onChange={(event) => onChange(event.target.value)}
                    className="w-full appearance-none rounded-xl border border-slate-200 bg-white px-4 py-3 pr-11 text-sm outline-none transition hover:border-sage/50 focus:border-sage focus:ring-4 focus:ring-sage/10 disabled:cursor-not-allowed disabled:bg-slate-50 disabled:text-slate-400"
                >
                    <option value="">{loading ? "Loading…" : placeholder}</option>
                    {options.map((option) => (
                        <option key={option.code || option.name} value={option.code || option.name}>{option.name}</option>
                    ))}
                </select>
                <ChevronDown size={17} className="pointer-events-none absolute right-4 top-1/2 -translate-y-1/2 text-slate-400" />
            </div>
        </SectionField>
    );
}

const COPY = {
    en: {
        back: "Back to options", title: "Let's register your grievance", subtitle: "We will guide you one small step at a time. You can speak or type in your language.",
        language: "Choose your language", autoRead: "Read questions aloud", steps: ["What happened?", "Who is affected?", "Where did it happen?", "When did it start?", "Choose a service", "Photos & review"],
        prompts: [
            "What exactly happened? Describe the public service problem in your own words.",
            "Who is affected by this problem? Is it only you, your family, or people in your area?",
            "Where did this problem happen? Tell us the area, village or nearest landmark.",
            "Since when has this problem been happening, and how is it affecting people?",
            "Which public service do you think is related to this problem? You can ask GrievSathi to choose.",
            "Would you like to add a photo? Please review your answers before submitting."
        ],
        question: "What happened in your area?", whatHint: "Tell us what you saw or experienced. You do not need official words.",
        whatPlaceholder: "Example: There has been no water supply in our area for the last 3 days. The taps are completely dry.",
        whatSamples: ["No water supply", "Streetlights not working", "Garbage not collected"],
        sampleLabel: "Need an example? Tap one to fill it in.",
        whoTitle: "Who is facing this problem?", whoHint: "Choose the option that best describes the people affected.",
        whoOptions: [
            { value: "only_me", label: "Only me", detail: "Just my household", icon: "user" },
            { value: "family", label: "My family", detail: "People in my home", icon: "family" },
            { value: "neighbours", label: "Nearby families", detail: "A few homes nearby", icon: "neighbours" },
            { value: "locality", label: "My whole area", detail: "Many people in my locality", icon: "area" },
            { value: "multiple", label: "Multiple areas", detail: "People across localities", icon: "multiple" }
        ],
        affectedDetails: "Can you tell us how many people?", affectedPlaceholder: "Example: Around 25 families or 100 residents.",
        whereTitle: "Where did it happen?", whereHint: "A nearby shop, school or landmark helps us find the correct place.",
        stateLabel: "State / Union Territory", statePlaceholder: "Select state or union territory",
        districtLabel: "District", districtSelectPlaceholder: "Select district",
        cityLabel: "City / Municipal area (optional)", cityPlaceholder: "Select city or municipal area (optional)",
        talukaLabel: "Taluka / Sub-district", talukaSelectPlaceholder: "Select taluka or sub-district",
        locationLoading: "Loading location options…", locationLoadError: "Location options could not be loaded. Please refresh and try again.",
        locationSelectState: "Select a state first", locationSelectDistrict: "Select a district first",
        area: "Area / street / ward", areaPlaceholder: "Example: Shivaji Nagar, Ward 4",
        village: "Village / city", villagePlaceholder: "Example: Khamgaon",
        taluka: "Taluka (if known)", talukaPlaceholder: "Example: Khamgaon",
        district: "District (if known)", districtPlaceholder: "Example: Buldhana",
        landmark: "Nearest landmark", landmarkPlaceholder: "Example: Near the government school or bus stand",
        gps: "Use my current location", gpsAdded: "GPS location added", gpsHelp: "GPS is optional. You can type the location instead.",
        whenTitle: "When did it start?", whenHint: "An approximate time is enough if you do not know the exact date.",
        duration: "Since when?", durationPlaceholder: "Example: Since Monday morning / for the last 3 days",
        impact: "How is it affecting people?", impactPlaceholder: "Example: Children cannot get ready for school because there is no water.",
        impactHint: "Tell us what people cannot do or what difficulty they are facing.",
        serviceTitle: "Which public service is related?", serviceHint: "Choose a category only if you are sure. GrievSathi can also suggest one.",
        category: "Official category", categoryPlaceholder: "Not sure? Let GrievSathi choose",
        categoryLoading: "Loading official categories…", categoryError: "We could not load the categories. You can continue and let GrievSathi identify the service.",
        suggestion: "AI suggestion", useSuggestion: "Use this category", noSuggestion: "No confident category suggestion yet. You can choose one or let the system classify it.",
        urgency: "How urgent is this?", urgencyOptions: [
            { value: "low", label: "Routine", detail: "Can be handled normally" },
            { value: "medium", label: "Needs attention", detail: "Please address soon" },
            { value: "high", label: "Urgent", detail: "The problem is causing serious difficulty" },
            { value: "critical", label: "Immediate danger", detail: "There may be a safety risk" }
        ],
        evidenceTitle: "Add a photo if you have one", evidenceHint: "Photos help the responsible team understand the issue. This is optional.",
        dropTitle: "Drop photos here", dropSubtitle: "or choose from your device", camera: "Take photo", gallery: "Choose photos",
        fileRules: "JPG, PNG or WEBP · Up to 3 photos · 5 MB each",
        photoLimit: "You can add up to 3 photos, 5 MB each.", photoType: "Please choose JPG, PNG or WEBP images up to 5 MB.",
        reviewTitle: "Check your grievance", reviewHint: "Please make sure these details are correct. You can go back and change anything.",
        reviewWhat: "What happened", reviewWho: "Who is affected", reviewWhere: "Where", reviewWhen: "Since when", reviewImpact: "Impact", reviewService: "Service category", reviewUrgency: "Urgency", reviewPhotos: "Photos attached",
        aiCheck: "Checking your complaint…", gateOut: "This does not appear to be a public-service grievance. GrievSathi accepts complaints about public services and civic infrastructure.",
        gateUnclear: "We need a little more information to confirm that this concerns a public service. Please go back and explain which public service or facility is affected.",
        gateError: "We could not verify your complaint right now. Please try again.",
        next: "Continue", checkNext: "Check complaint & continue", submit: "Submit grievance", submitting: "Submitting…",
        findSimilar: "Check for similar grievances", finding: "Checking…", noMatches: "No similar open grievances were found. You can submit your complaint.",
        matchesTitle: "Similar grievances found", support: "Support this grievance", supported: "You have supported this grievance.",
        voice: "Speak your answer", stop: "Stop speaking", listening: "Listening… speak now.", speechUnavailable: "Voice input is not available in this browser. Please type your answer.",
        speakQuestion: "Hear this question", stopQuestion: "Stop question", microphone: "Microphone", optional: "Optional", required: "Required",
        gpsDenied: "Location permission was not granted. You can type your location.", gpsFailed: "Could not get your location. You can type it instead.",
        errorIssue: "Please describe what happened in at least a few words.", errorWho: "Please choose who is affected.", errorWhere: "Please select your state, district and taluka, enter your area, and provide the nearest landmark.", errorWhen: "Please tell us approximately when it started.",
        noPhoto: "No photo added. You can continue without evidence.", submitNote: "Your grievance will be submitted only after you press the final button.",
        step: "Step", of: "of", people: "people", remove: "Remove", location: "Location", categoryAuto: "GrievSathi will identify the category", edit: "Go back and edit"
    },
    hi: {
        back: "विकल्पों पर वापस जाएं", title: "आइए आपकी शिकायत दर्ज करें", subtitle: "हम आपको एक-एक करके आसान सवाल पूछेंगे। आप अपनी भाषा में बोल या लिख सकते हैं।",
        language: "अपनी भाषा चुनें", autoRead: "सवाल बोलकर सुनाएं", steps: ["क्या हुआ?", "कौन प्रभावित है?", "कहां हुआ?", "कब से हो रहा है?", "सेवा चुनें", "फोटो और समीक्षा"],
        prompts: [
            "आपके क्षेत्र में वास्तव में क्या हुआ? सार्वजनिक सेवा की समस्या अपने शब्दों में बताएं।",
            "इस समस्या से कौन प्रभावित है? केवल आप, आपका परिवार या आपके क्षेत्र के लोग?",
            "यह समस्या कहां हुई? क्षेत्र, गांव या नजदीकी पहचान बताएं।",
            "यह समस्या कब से हो रही है और इससे लोगों को क्या परेशानी हो रही है?",
            "आपके अनुसार यह समस्या किस सार्वजनिक सेवा से जुड़ी है? GrievSathi से चुनने के लिए भी कह सकते हैं।",
            "क्या आप फोटो जोड़ना चाहेंगे? जमा करने से पहले अपने जवाब जांच लें।"
        ],
        question: "आपके क्षेत्र में क्या समस्या हुई?", whatHint: "जो आपने देखा या अनुभव किया, उसे अपने शब्दों में बताएं। सरकारी भाषा की जरूरत नहीं है।",
        whatPlaceholder: "उदाहरण: हमारे इलाके में पिछले 3 दिनों से पानी नहीं आ रहा है। नलों में बिल्कुल पानी नहीं है।",
        whatSamples: ["पानी की आपूर्ति नहीं", "स्ट्रीट लाइट बंद", "कचरा नहीं उठाया गया"],
        sampleLabel: "उदाहरण चाहिए? भरने के लिए किसी एक पर टैप करें।",
        whoTitle: "इस समस्या से कौन परेशान है?", whoHint: "प्रभावित लोगों के अनुसार सही विकल्प चुनें।",
        whoOptions: [
            { value: "only_me", label: "केवल मैं", detail: "सिर्फ मेरा घर", icon: "user" },
            { value: "family", label: "मेरा परिवार", detail: "मेरे घर के लोग", icon: "family" },
            { value: "neighbours", label: "आस-पास के परिवार", detail: "नजदीक के कुछ घर", icon: "neighbours" },
            { value: "locality", label: "मेरा पूरा इलाका", detail: "मोहल्ले के कई लोग", icon: "area" },
            { value: "multiple", label: "कई इलाके", detail: "अलग-अलग क्षेत्रों के लोग", icon: "multiple" }
        ],
        affectedDetails: "लगभग कितने लोग प्रभावित हैं?", affectedPlaceholder: "उदाहरण: लगभग 25 परिवार या 100 निवासी।",
        whereTitle: "समस्या कहां हुई?", whereHint: "नजदीकी दुकान, स्कूल या किसी पहचान वाली जगह का नाम बताएं।",
        stateLabel: "राज्य / केंद्र शासित प्रदेश", statePlaceholder: "राज्य चुनें",
        districtLabel: "जिला", districtSelectPlaceholder: "जिला चुनें",
        cityLabel: "शहर / नगर क्षेत्र (वैकल्पिक)", cityPlaceholder: "शहर या नगर क्षेत्र चुनें (वैकल्पिक)",
        talukaLabel: "तालुका / उप-जिला", talukaSelectPlaceholder: "तालुका या उप-जिला चुनें",
        locationLoading: "स्थान के विकल्प लोड हो रहे हैं…", locationLoadError: "स्थान के विकल्प लोड नहीं हो सके। कृपया रीफ्रेश करके फिर कोशिश करें।",
        locationSelectState: "पहले राज्य चुनें", locationSelectDistrict: "पहले जिला चुनें",
        area: "इलाका / सड़क / वार्ड", areaPlaceholder: "उदाहरण: शिवाजी नगर, वार्ड 4",
        village: "गांव / शहर", villagePlaceholder: "उदाहरण: खामगांव",
        taluka: "तालुका (यदि पता हो)", talukaPlaceholder: "उदाहरण: खामगांव",
        district: "जिला (यदि पता हो)", districtPlaceholder: "उदाहरण: बुलढाणा",
        landmark: "नजदीकी पहचान / लैंडमार्क", landmarkPlaceholder: "उदाहरण: सरकारी स्कूल या बस स्टैंड के पास",
        gps: "मेरी वर्तमान लोकेशन लें", gpsAdded: "GPS लोकेशन जोड़ दी गई", gpsHelp: "GPS देना जरूरी नहीं है। आप जगह का नाम लिख सकते हैं।",
        whenTitle: "समस्या कब शुरू हुई?", whenHint: "सही तारीख पता न हो तो अनुमानित समय बताएं।",
        duration: "कब से?", durationPlaceholder: "उदाहरण: सोमवार सुबह से / पिछले 3 दिनों से",
        impact: "इससे लोगों को क्या परेशानी है?", impactPlaceholder: "उदाहरण: पानी न होने से बच्चों को स्कूल जाने की तैयारी में परेशानी होती है।",
        impactHint: "बताएं कि लोग क्या नहीं कर पा रहे हैं या उन्हें क्या कठिनाई हो रही है।",
        serviceTitle: "यह किस सार्वजनिक सेवा से जुड़ा है?", serviceHint: "तभी श्रेणी चुनें जब आप निश्चित हों। GrievSathi सुझाव भी दे सकता है।",
        category: "आधिकारिक श्रेणी", categoryPlaceholder: "पता नहीं? GrievSathi को चुनने दें",
        categoryLoading: "आधिकारिक श्रेणियां लोड हो रही हैं…", categoryError: "श्रेणियां लोड नहीं हो पाईं। आप आगे बढ़ सकते हैं; GrievSathi सेवा पहचानने की कोशिश करेगा।",
        suggestion: "AI सुझाव", useSuggestion: "यह श्रेणी चुनें", noSuggestion: "अभी सही श्रेणी का सुझाव नहीं मिला। आप चुन सकते हैं या सिस्टम को पहचानने दें।",
        urgency: "यह समस्या कितनी गंभीर है?", urgencyOptions: [
            { value: "low", label: "सामान्य", detail: "सामान्य रूप से हल हो सकती है" },
            { value: "medium", label: "ध्यान देना जरूरी", detail: "जल्द समाधान चाहिए" },
            { value: "high", label: "तत्काल", detail: "लोगों को गंभीर परेशानी हो रही है" },
            { value: "critical", label: "तुरंत खतरा", detail: "सुरक्षा का जोखिम हो सकता है" }
        ],
        evidenceTitle: "फोटो जोड़ें (यदि हो)", evidenceHint: "फोटो से जिम्मेदार टीम को समस्या समझने में मदद मिलती है। यह वैकल्पिक है।",
        dropTitle: "फोटो यहां छोड़ें", dropSubtitle: "या अपने डिवाइस से चुनें", camera: "फोटो लें", gallery: "फोटो चुनें",
        fileRules: "JPG, PNG या WEBP · अधिकतम 3 फोटो · हर फोटो 5 MB",
        photoLimit: "आप अधिकतम 3 फोटो जोड़ सकते हैं, हर एक 5 MB तक।", photoType: "कृपया 5 MB तक की JPG, PNG या WEBP फोटो चुनें।",
        reviewTitle: "अपनी शिकायत जांचें", reviewHint: "जमा करने से पहले जानकारी सही होने की पुष्टि करें। आप वापस जाकर बदलाव कर सकते हैं।",
        reviewWhat: "क्या हुआ", reviewWho: "कौन प्रभावित", reviewWhere: "जगह", reviewWhen: "कब से", reviewImpact: "परेशानी", reviewService: "सेवा श्रेणी", reviewUrgency: "गंभीरता", reviewPhotos: "जोड़ी गई फोटो",
        aiCheck: "आपकी शिकायत जांची जा रही है…", gateOut: "यह सार्वजनिक सेवा से जुड़ी शिकायत नहीं लगती। GrievSathi सार्वजनिक सेवाओं और नागरिक सुविधाओं की शिकायतें स्वीकार करता है।",
        gateUnclear: "हमें यह पुष्टि करने के लिए थोड़ी और जानकारी चाहिए कि समस्या सार्वजनिक सेवा से जुड़ी है। कृपया वापस जाकर बताएं कि कौन-सी सार्वजनिक सेवा या सुविधा प्रभावित है।",
        gateError: "अभी आपकी शिकायत की जांच नहीं हो सकी। कृपया फिर प्रयास करें।",
        next: "आगे बढ़ें", checkNext: "शिकायत जांचें और आगे बढ़ें", submit: "शिकायत जमा करें", submitting: "जमा हो रही है…",
        findSimilar: "मिलती-जुलती शिकायत खोजें", finding: "खोज रहे हैं…", noMatches: "कोई मिलती-जुलती खुली शिकायत नहीं मिली। आप अपनी शिकायत जमा कर सकते हैं।",
        matchesTitle: "मिलती-जुलती शिकायतें मिलीं", support: "इस शिकायत का समर्थन करें", supported: "आपने इस शिकायत का समर्थन किया है।",
        voice: "बोलकर जवाब दें", stop: "बोलना बंद करें", listening: "सुन रहे हैं… अब बोलें।", speechUnavailable: "इस ब्राउज़र में आवाज से लिखना उपलब्ध नहीं है। कृपया टाइप करें।",
        speakQuestion: "सवाल सुनें", stopQuestion: "सवाल रोकें", microphone: "माइक्रोफोन", optional: "वैकल्पिक", required: "जरूरी",
        gpsDenied: "लोकेशन की अनुमति नहीं मिली। आप जगह का नाम लिख सकते हैं।", gpsFailed: "लोकेशन नहीं मिल सकी। आप जगह का नाम लिख सकते हैं।",
        errorIssue: "कृपया कुछ शब्दों में बताएं कि क्या हुआ।", errorWho: "कृपया बताएं कि कौन प्रभावित है।", errorWhere: "कृपया राज्य, जिला और तालुका चुनें, अपना इलाका और नजदीकी पहचान भरें।", errorWhen: "कृपया बताएं कि समस्या कब शुरू हुई।",
        noPhoto: "कोई फोटो नहीं जोड़ी गई। आप बिना फोटो के आगे बढ़ सकते हैं।",
        submitNote: "अंतिम बटन दबाने के बाद ही शिकायत जमा होगी।", step: "चरण", of: "में से", people: "लोग", remove: "हटाएं", location: "जगह", categoryAuto: "GrievSathi श्रेणी पहचानेगा", edit: "वापस जाकर बदलें"
    },
    mr: {
        back: "पर्यायांकडे परत जा", title: "चला, तुमची तक्रार नोंदवूया", subtitle: "आम्ही तुम्हाला एकावेळी एक सोपा प्रश्न विचारू. तुम्ही तुमच्या भाषेत बोलू किंवा लिहू शकता.",
        language: "तुमची भाषा निवडा", autoRead: "प्रश्न मोठ्याने ऐका", steps: ["काय घडले?", "कोण प्रभावित आहे?", "कुठे घडले?", "कधीपासून?", "सेवा निवडा", "फोटो आणि तपासणी"],
        prompts: [
            "तुमच्या भागात नेमकी कोणती समस्या घडली? सार्वजनिक सेवेची समस्या तुमच्या शब्दांत सांगा.",
            "या समस्येमुळे कोण प्रभावित झाले आहे? फक्त तुम्ही, तुमचे कुटुंब की परिसरातील लोक?",
            "ही समस्या कुठे घडली? परिसर, गाव किंवा जवळची खूण सांगा.",
            "ही समस्या कधीपासून सुरू आहे आणि त्यामुळे लोकांना काय त्रास होत आहे?",
            "तुमच्या मते ही समस्या कोणत्या सार्वजनिक सेवेशी संबंधित आहे? GrievSathi कडून निवड करून घेऊ शकता.",
            "तुमच्याकडे फोटो असल्यास जोडायचा आहे का? जमा करण्यापूर्वी माहिती तपासा."
        ],
        question: "तुमच्या भागात नेमकी कोणती समस्या घडली?", whatHint: "तुम्ही काय पाहिले किंवा अनुभवले ते तुमच्या शब्दांत सांगा. अधिकृत शब्द वापरण्याची गरज नाही.",
        whatPlaceholder: "उदा. आमच्या भागात गेल्या ३ दिवसांपासून पाणी येत नाही. नळ पूर्णपणे कोरडे आहेत.",
        whatSamples: ["पाणीपुरवठा बंद", "रस्त्यावरील दिवे बंद", "कचरा उचलला जात नाही"],
        sampleLabel: "उदाहरण हवे आहे? भरण्यासाठी एकावर टॅप करा.",
        whoTitle: "या समस्येमुळे कोणाला त्रास होत आहे?", whoHint: "प्रभावित लोकांनुसार योग्य पर्याय निवडा.",
        whoOptions: [
            { value: "only_me", label: "फक्त मला", detail: "फक्त माझे घर", icon: "user" },
            { value: "family", label: "माझे कुटुंब", detail: "माझ्या घरातील लोक", icon: "family" },
            { value: "neighbours", label: "आजूबाजूची कुटुंबे", detail: "जवळपासची काही घरे", icon: "neighbours" },
            { value: "locality", label: "माझा संपूर्ण परिसर", detail: "परिसरातील अनेक लोक", icon: "area" },
            { value: "multiple", label: "अनेक परिसर", detail: "वेगवेगळ्या भागांतील लोक", icon: "multiple" }
        ],
        affectedDetails: "अंदाजे किती लोक प्रभावित आहेत?", affectedPlaceholder: "उदा. सुमारे २५ कुटुंबे किंवा १०० रहिवासी.",
        whereTitle: "समस्या कुठे घडली?", whereHint: "जवळचे दुकान, शाळा किंवा ओळखीची जागा सांगितल्यास ठिकाण शोधणे सोपे जाईल.",
        stateLabel: "राज्य / केंद्रशासित प्रदेश", statePlaceholder: "राज्य निवडा",
        districtLabel: "जिल्हा", districtSelectPlaceholder: "जिल्हा निवडा",
        cityLabel: "शहर / नगरपालिका क्षेत्र (ऐच्छिक)", cityPlaceholder: "शहर किंवा नगरपालिका क्षेत्र निवडा (ऐच्छिक)",
        talukaLabel: "तालुका / उपजिल्हा", talukaSelectPlaceholder: "तालुका किंवा उपजिल्हा निवडा",
        locationLoading: "ठिकाणांचे पर्याय लोड होत आहेत…", locationLoadError: "ठिकाणांचे पर्याय लोड होऊ शकले नाहीत. कृपया रिफ्रेश करून पुन्हा प्रयत्न करा.",
        locationSelectState: "प्रथम राज्य निवडा", locationSelectDistrict: "प्रथम जिल्हा निवडा",
        area: "परिसर / रस्ता / प्रभाग", areaPlaceholder: "उदा. शिवाजी नगर, प्रभाग ४",
        village: "गाव / शहर", villagePlaceholder: "उदा. खामगाव",
        taluka: "तालुका (माहित असल्यास)", talukaPlaceholder: "उदा. खामगाव",
        district: "जिल्हा (माहित असल्यास)", districtPlaceholder: "उदा. बुलढाणा",
        landmark: "जवळची खूण / लँडमार्क", landmarkPlaceholder: "उदा. सरकारी शाळा किंवा बस स्थानकाजवळ",
        gps: "माझे सध्याचे स्थान वापरा", gpsAdded: "GPS स्थान जोडले", gpsHelp: "GPS देणे ऐच्छिक आहे. तुम्ही ठिकाणाचे नाव लिहू शकता.",
        whenTitle: "समस्या कधी सुरू झाली?", whenHint: "अचूक तारीख माहीत नसल्यास अंदाजे वेळ सांगा.",
        duration: "कधीपासून?", durationPlaceholder: "उदा. सोमवार सकाळपासून / गेल्या ३ दिवसांपासून",
        impact: "यामुळे लोकांना काय त्रास होत आहे?", impactPlaceholder: "उदा. पाणी नसल्यामुळे मुलांना शाळेत जाण्याची तयारी करता येत नाही.",
        impactHint: "लोकांना काय करता येत नाही किंवा कोणत्या अडचणी येत आहेत ते सांगा.",
        serviceTitle: "ही समस्या कोणत्या सार्वजनिक सेवेशी संबंधित आहे?", serviceHint: "खात्री असल्यासच श्रेणी निवडा. GrievSathi सूचना देखील देऊ शकते.",
        category: "अधिकृत श्रेणी", categoryPlaceholder: "खात्री नाही? GrievSathi ला निवडू द्या",
        categoryLoading: "अधिकृत श्रेणी लोड होत आहेत…", categoryError: "श्रेणी लोड झाल्या नाहीत. तुम्ही पुढे जाऊ शकता; GrievSathi सेवा ओळखण्याचा प्रयत्न करेल.",
        suggestion: "AI सूचना", useSuggestion: "ही श्रेणी निवडा", noSuggestion: "आत्तापर्यंत खात्रीशीर श्रेणी सुचलेली नाही. तुम्ही निवडा किंवा प्रणालीला ओळखू द्या.",
        urgency: "ही समस्या किती तातडीची आहे?", urgencyOptions: [
            { value: "low", label: "नियमित", detail: "नेहमीच्या प्रक्रियेत सोडवता येईल" },
            { value: "medium", label: "लक्ष देणे आवश्यक", detail: "लवकर सोडवणे आवश्यक" },
            { value: "high", label: "तातडीचे", detail: "लोकांना गंभीर त्रास होत आहे" },
            { value: "critical", label: "तात्काळ धोका", detail: "सुरक्षेचा धोका असू शकतो" }
        ],
        evidenceTitle: "फोटो असल्यास जोडा", evidenceHint: "फोटोमुळे जबाबदार विभागाला समस्या समजण्यास मदत होते. हे ऐच्छिक आहे.",
        dropTitle: "फोटो येथे टाका", dropSubtitle: "किंवा तुमच्या डिव्हाइसमधून निवडा", camera: "फोटो काढा", gallery: "फोटो निवडा",
        fileRules: "JPG, PNG किंवा WEBP · जास्तीत जास्त ३ फोटो · प्रत्येकी ५ MB",
        photoLimit: "जास्तीत जास्त ३ फोटो जोडता येतील, प्रत्येकी ५ MB.", photoType: "कृपया ५ MB पर्यंतचे JPG, PNG किंवा WEBP फोटो निवडा.",
        reviewTitle: "तुमची तक्रार तपासा", reviewHint: "जमा करण्यापूर्वी माहिती बरोबर असल्याची खात्री करा. बदल करण्यासाठी मागे जाऊ शकता.",
        reviewWhat: "काय घडले", reviewWho: "कोण प्रभावित", reviewWhere: "ठिकाण", reviewWhen: "कधीपासून", reviewImpact: "परिणाम", reviewService: "सेवा श्रेणी", reviewUrgency: "तातडी", reviewPhotos: "जोडलेले फोटो",
        aiCheck: "तुमची तक्रार तपासत आहोत…", gateOut: "ही सार्वजनिक सेवेबद्दलची तक्रार वाटत नाही. GrievSathi सार्वजनिक सेवा आणि नागरी सुविधांबद्दलच्या तक्रारी स्वीकारते.",
        gateUnclear: "ही समस्या सार्वजनिक सेवेबद्दल आहे याची खात्री करण्यासाठी अधिक माहिती हवी आहे. कृपया मागे जाऊन कोणती सार्वजनिक सेवा किंवा सुविधा प्रभावित आहे ते सांगा.",
        gateError: "आत्ता तक्रार तपासता आली नाही. कृपया पुन्हा प्रयत्न करा.",
        next: "पुढे चला", checkNext: "तक्रार तपासा आणि पुढे चला", submit: "तक्रार जमा करा", submitting: "जमा होत आहे…",
        findSimilar: "अशाच तक्रारी शोधा", finding: "शोधत आहोत…", noMatches: "अशी कोणतीही सुरू असलेली तक्रार सापडली नाही. तुम्ही तक्रार जमा करू शकता.",
        matchesTitle: "अशाच तक्रारी सापडल्या", support: "या तक्रारीला पाठिंबा द्या", supported: "तुम्ही या तक्रारीला पाठिंबा दिला आहे.",
        voice: "बोलून उत्तर द्या", stop: "बोलणे थांबवा", listening: "ऐकत आहोत… आता बोला.", speechUnavailable: "या ब्राउझरमध्ये आवाजाद्वारे उत्तर देणे उपलब्ध नाही. कृपया टाइप करा.",
        speakQuestion: "प्रश्न ऐका", stopQuestion: "प्रश्न थांबवा", microphone: "मायक्रोफोन", optional: "ऐच्छिक", required: "आवश्यक",
        gpsDenied: "स्थानाची परवानगी मिळाली नाही. तुम्ही ठिकाण लिहू शकता.", gpsFailed: "स्थान मिळवता आले नाही. तुम्ही ठिकाण लिहू शकता.",
        errorIssue: "कृपया काय घडले ते काही शब्दांत सांगा.", errorWho: "कोण प्रभावित आहे ते निवडा.", errorWhere: "कृपया राज्य, जिल्हा आणि तालुका निवडा, परिसर आणि जवळची खूण भरा.", errorWhen: "समस्या कधी सुरू झाली ते सांगा.",
        noPhoto: "फोटो जोडलेला नाही. फोटोशिवाय पुढे जाऊ शकता.", submitNote: "शेवटचे बटण दाबल्यानंतरच तक्रार जमा होईल.", step: "टप्पा", of: "पैकी", people: "लोक", remove: "काढा", location: "ठिकाण", categoryAuto: "GrievSathi श्रेणी ओळखेल", edit: "मागे जाऊन बदला"
    }
};

const ICONS = {
    user: UsersRound,
    family: UsersRound,
    neighbours: UsersRound,
    area: Landmark,
    multiple: MapPinned,
};

const ACCEPTED_TYPES = ["image/jpeg", "image/png", "image/webp"];
const MAX_PHOTOS = 3;
const MAX_FILE_SIZE = 5 * 1024 * 1024;

function SectionField({ label, hint, required, children }) {
    return (
        <div className="space-y-2">
            <p className="block text-sm font-semibold text-slate-800">
                {label}
                {required && <span className="ml-1 text-rose-500">*</span>}
            </p>
            {children}
            {hint && <p className="text-xs leading-5 text-slate-500">{hint}</p>}
        </div>
    );
}

function VoiceButton({ active, onClick, label }) {
    return (
        <button
            type="button"
            onClick={onClick}
            aria-label={label}
            title={label}
            className={"inline-flex h-10 w-10 shrink-0 items-center justify-center rounded-xl border transition duration-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sage focus-visible:ring-offset-2 active:scale-95 " + (active ? "border-rose-200 bg-rose-50 text-rose-600" : "border-sage/25 bg-sage-light/15 text-sage hover:-translate-y-0.5 hover:border-sage hover:bg-sage-light/30")}
        >
            {active ? <MicOff size={18} /> : <Mic size={18} />}
        </button>
    );
}

function GuidedGrievanceWizard({
    categories,
    categoriesLoading,
    categoryError,
    submitting,
    submitError,
    onSubmit,
    onCancel,
    onSupported,
    onClearError,
    voiceGuidanceEnabled = true
}) {
    const { language: appLanguage, setLanguage: setAppLanguage } = useLocale();
    const language = `${appLanguage}-IN`;
    const [step, setStep] = useState(0);
    const [answers, setAnswers] = useState({
        issue: "",
        affected: "",
        affectedDetails: "",
        area: "",
        state: "",
        district: "",
        city: "",
        taluka: "",
        landmark: "",
        duration: "",
        impact: ""
    });
    const [locationStates, setLocationStates] = useState([]);
    const [locationDistricts, setLocationDistricts] = useState([]);
    const [locationCities, setLocationCities] = useState([]);
    const [locationTalukas, setLocationTalukas] = useState([]);
    const [locationLoading, setLocationLoading] = useState({ states: false, districts: false, cities: false, talukas: false });
    const [locationLoadError, setLocationLoadError] = useState("");
    const [selectedCategoryCode, setSelectedCategoryCode] = useState("");
    const [policyFields, setPolicyFields] = useState([]);
    const [policyFieldValues, setPolicyFieldValues] = useState({});
    const [policyFieldsLoading, setPolicyFieldsLoading] = useState(false);
    const [policyFieldsError, setPolicyFieldsError] = useState("");
    const [policyFieldsReloadKey, setPolicyFieldsReloadKey] = useState(0);
    const [urgency, setUrgency] = useState("medium");
    const [aiDraft, setAiDraft] = useState(null);
    const [gateNotice, setGateNotice] = useState(null);
    const [checkingComplaint, setCheckingComplaint] = useState(false);
    const [formError, setFormError] = useState("");
    const [speechMessage, setSpeechMessage] = useState("");
    const [listeningField, setListeningField] = useState("");
    const [autoRead, setAutoRead] = useState(voiceGuidanceEnabled);
    const [photos, setPhotos] = useState([]);
    const [photoError, setPhotoError] = useState("");
    const [gpsLocation, setGpsLocation] = useState(null);
    const [gpsMessage, setGpsMessage] = useState("");
    const [matches, setMatches] = useState([]);
    const [checkingMatches, setCheckingMatches] = useState(false);
    const [matchMessage, setMatchMessage] = useState("");
    const [supportingId, setSupportingId] = useState(null);
    const recognitionRef = useRef(null);
    const galleryRef = useRef(null);
    const cameraRef = useRef(null);
    const photosRef = useRef(photos);

    const languageKey = language.slice(0, 2);
    const c = COPY[languageKey] || COPY.mr;
    const selectedCategory = categories.find((item) => item.category_code === selectedCategoryCode);
    const suggestedCategory = categories.find((item) => item.category_code === (aiDraft?.category_code || ""));

    useEffect(() => {
        let cancelled = false;
        setPolicyFields([]);
        setPolicyFieldValues({});
        setPolicyFieldsError("");
        setPolicyFieldsLoading(true);
        const params = selectedCategoryCode ? { category_code: selectedCategoryCode } : {};
        api.get("/api/admin/policy-versions/active-form-fields", {
            params
        }).then((response) => {
            if (!cancelled) setPolicyFields(Array.isArray(response.data.fields) ? response.data.fields : []);
        }).catch((error) => {
            if (!cancelled) setPolicyFieldsError(getErrorMessage(error) || "Additional policy questions could not be loaded.");
        }).finally(() => {
            if (!cancelled) setPolicyFieldsLoading(false);
        });
        return () => { cancelled = true; };
    }, [selectedCategoryCode, policyFieldsReloadKey]);


    useEffect(() => {
        let cancelled = false;
        setLocationLoading((current) => ({ ...current, states: true }));
        fetchLocationOptions("states")
            .then((items) => { if (!cancelled) setLocationStates(items); })
            .catch(() => { if (!cancelled) setLocationLoadError(COPY[languageKey]?.locationLoadError || COPY.en.locationLoadError); })
            .finally(() => { if (!cancelled) setLocationLoading((current) => ({ ...current, states: false })); });
        return () => { cancelled = true; };
    }, []);

    useEffect(() => {
        if (!answers.state) {
            setLocationDistricts([]);
            setLocationCities([]);
            setLocationTalukas([]);
            setLocationLoading((current) => ({ ...current, districts: false, cities: false, talukas: false }));
            return;
        }
        let cancelled = false;
        setLocationLoading((current) => ({ ...current, districts: true }));
        setLocationLoadError("");
        fetchLocationOptions("districts", { stateCode: answers.state })
            .then((items) => { if (!cancelled) setLocationDistricts(items); })
            .catch(() => { if (!cancelled) setLocationLoadError(COPY[languageKey]?.locationLoadError || COPY.en.locationLoadError); })
            .finally(() => { if (!cancelled) setLocationLoading((current) => ({ ...current, districts: false })); });
        return () => { cancelled = true; };
    }, [answers.state]);

    useEffect(() => {
        if (!answers.district) {
            setLocationCities([]);
            setLocationTalukas([]);
            setLocationLoading((current) => ({ ...current, cities: false, talukas: false }));
            return;
        }
        let cancelled = false;
        setLocationLoading((current) => ({ ...current, cities: true, talukas: true }));
        setLocationLoadError("");
        Promise.allSettled([
            fetchLocationOptions("cities", { districtCode: answers.district }),
            fetchLocationOptions("subdistricts", { districtCode: answers.district })
        ]).then(([citiesResult, talukasResult]) => {
            if (cancelled) return;
            if (citiesResult.status === "fulfilled") setLocationCities(citiesResult.value);
            if (talukasResult.status === "fulfilled") setLocationTalukas(talukasResult.value);
            if (citiesResult.status === "rejected" || talukasResult.status === "rejected") {
                setLocationLoadError(COPY[languageKey]?.locationLoadError || COPY.en.locationLoadError);
            }
        }).finally(() => { if (!cancelled) setLocationLoading((current) => ({ ...current, cities: false, talukas: false })); });
        return () => { cancelled = true; };
    }, [answers.district]);

    useEffect(() => {
        photosRef.current = photos;
    }, [photos]);

    useEffect(() => () => {
        recognitionRef.current?.stop();
        if (window.speechSynthesis) window.speechSynthesis.cancel();
        photosRef.current.forEach((item) => URL.revokeObjectURL(item.preview));
    }, []);

    const locationText = useMemo(() => [
        locationStates.find((item) => item.code === answers.state)?.name,
        locationDistricts.find((item) => item.code === answers.district)?.name,
        locationCities.find((item) => item.code === answers.city)?.name,
        locationTalukas.find((item) => item.code === answers.taluka)?.name,
        answers.area,
        answers.landmark
    ].filter(Boolean).map((item) => item.trim()).join(", "), [answers, locationStates, locationDistricts, locationCities, locationTalukas]);

    const affectedLabel = c.whoOptions.find((item) => item.value === answers.affected)?.label || "";
    const descriptionText = useMemo(() => [
        answers.issue.trim(),
        c.reviewWho + ": " + affectedLabel + (answers.affectedDetails.trim() ? " (" + answers.affectedDetails.trim() + ")" : ""),
        c.reviewWhere + ": " + locationText,
        c.reviewWhen + ": " + answers.duration.trim(),
        c.reviewImpact + ": " + answers.impact.trim()
    ].filter((item) => item.trim() && !item.endsWith(": ")).join("\n\n"), [answers, affectedLabel, locationText, c]);

    const generatedTitle = aiDraft?.title?.trim() || answers.issue.trim().split(/[.!?\n]/)[0].slice(0, 120);

    const speak = useCallback((text) => {
        const synthesis = window.speechSynthesis;
        if (!text || !synthesis || typeof window.SpeechSynthesisUtterance !== "function") {
            setSpeechMessage(COPY[language.slice(0, 2)]?.speechUnavailable || COPY.en.speechUnavailable);
            return;
        }

        synthesis.cancel();
        setSpeechMessage("");

        const utterance = new SpeechSynthesisUtterance(text);
        const languageCode = language.split("-")[0].toLowerCase();
        utterance.lang = language;
        utterance.rate = 0.92;
        utterance.onstart = () => setSpeechMessage("");
        utterance.onerror = (event) => {
            if (event.error !== "canceled" && event.error !== "interrupted") {
                setSpeechMessage(COPY[languageCode]?.speechUnavailable || COPY.en.speechUnavailable);
            }
        };

        let hasStarted = false;
        const startSpeaking = () => {
            if (hasStarted) return;
            hasStarted = true;

            const voices = synthesis.getVoices();
            const matchingVoice = voices.find((voice) => voice.lang?.toLowerCase() === language.toLowerCase())
                || voices.find((voice) => voice.lang?.toLowerCase().startsWith(languageCode + "-"))
                || voices.find((voice) => voice.lang?.toLowerCase() === languageCode);

            // Keep the requested locale even when the browser has no matching
            // installed voice; never substitute Hindi or English for Marathi.
            if (matchingVoice) utterance.voice = matchingVoice;
            synthesis.speak(utterance);
        };

        // Chrome can return an empty voice list during the first render.
        // Wait briefly for voiceschanged before speaking so Marathi voices
        // loaded asynchronously are not missed.
        const hasMatchingVoice = () => synthesis.getVoices().some((voice) => {
            const voiceLanguage = voice.lang?.toLowerCase() || "";
            return voiceLanguage === language.toLowerCase()
                || voiceLanguage.startsWith(languageCode + "-")
                || voiceLanguage === languageCode;
        });

        if (hasMatchingVoice()) {
            startSpeaking();
        } else {
            const handleVoicesChanged = () => {
                if (!hasMatchingVoice()) return;
                synthesis.removeEventListener?.("voiceschanged", handleVoicesChanged);
                startSpeaking();
            };
            synthesis.addEventListener?.("voiceschanged", handleVoicesChanged);
            window.setTimeout(() => {
                synthesis.removeEventListener?.("voiceschanged", handleVoicesChanged);
                startSpeaking();
            }, 1200);
        }
    }, [language]);

    useEffect(() => {
        if (autoRead && step < c.prompts.length) speak(c.prompts[step]);
    }, [step, language, autoRead, c.prompts, speak]);

    const updateAnswer = (field, value) => {
        setAnswers((current) => ({ ...current, [field]: value }));
        setFormError("");
        setGateNotice(null);
        setMatches([]);
        setMatchMessage("");
        onClearError?.();
    };

    const startVoiceInput = (field) => {
        if (listeningField) {
            recognitionRef.current?.stop();
            setListeningField("");
            return;
        }
        const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
        if (!SpeechRecognition) {
            setSpeechMessage(c.speechUnavailable);
            return;
        }
        const recognition = new SpeechRecognition();
        recognition.lang = language;
        recognition.continuous = false;
        recognition.interimResults = false;
        recognition.maxAlternatives = 1;
        recognition.onstart = () => {
            setListeningField(field);
            setSpeechMessage(c.listening);
        };
        recognition.onresult = (event) => {
            const transcript = event.results?.[0]?.[0]?.transcript?.trim();
            if (transcript) {
                setAnswers((current) => ({
                    ...current,
                    [field]: current[field].trim() ? current[field].trim() + " " + transcript : transcript
                }));
                setSpeechMessage(c.listening);
            }
        };
        recognition.onerror = () => {
            setSpeechMessage(c.speechUnavailable);
            setListeningField("");
        };
        recognition.onend = () => setListeningField("");
        recognitionRef.current = recognition;
        try {
            recognition.start();
        } catch {
            setListeningField("");
            setSpeechMessage(c.speechUnavailable);
        }
    };

    const getPayload = () => ({
        title: (generatedTitle || answers.issue.trim().slice(0, 120)).slice(0, 200),
        description: descriptionText.slice(0, 10000),
        location: locationText.slice(0, 255),
        category_code: selectedCategoryCode || "",
        custom_form_data: policyFieldValues,
        urgency: urgency || "medium",
        gpsLocation,
        photos: photos.map((item) => item.file)
    });

    const checkCivicScope = async () => {
        setCheckingComplaint(true);
        setGateNotice(null);
        setFormError("");
        try {
            const response = await api.post("/api/grievances/intake/draft", {
                complaint: descriptionText
            });
            if (response.data.relevance_status !== "in_scope" || response.data.can_submit === false) {
                setGateNotice({
                    status: response.data.relevance_status || "uncertain",
                    reason: response.data.relevance_reason || ""
                });
                return false;
            }
            setAiDraft(response.data);
            // Load category-specific policy questions for the AI suggestion too;
            // citizens may leave the category selector on automatic selection.
            if (!selectedCategoryCode && response.data.category_code) {
                setSelectedCategoryCode(response.data.category_code);
            }
            if (response.data.urgency) setUrgency(response.data.urgency);
            return true;
        } catch (error) {
            setFormError(getErrorMessage(error) || c.gateError);
            return false;
        } finally {
            setCheckingComplaint(false);
        }
    };

    const handleNext = async () => {
        setFormError("");
        if (step === 0 && answers.issue.trim().length < 10) {
            setFormError(c.errorIssue);
            return;
        }
        if (step === 1 && !answers.affected) {
            setFormError(c.errorWho);
            return;
        }
        if (step === 2 && (!answers.state || !answers.district || !answers.taluka || !answers.area.trim() || !answers.landmark.trim())) {
            setFormError(c.errorWhere);
            return;
        }
        if (step === 3) {
            if (!answers.duration.trim()) {
                setFormError(c.errorWhen);
                return;
            }
            const isValidCivicIssue = await checkCivicScope();
            if (!isValidCivicIssue) return;
        }
        if (step === 4) {
            if (policyFieldsLoading) {
                setFormError("Please wait while the required policy questions load.");
                return;
            }
            if (policyFieldsError) {
                setFormError("Policy questions could not be loaded. Please retry before continuing.");
                return;
            }
            for (const field of policyFields) {
                const value = policyFieldValues[field.field_key];
                if (field.is_required && (value === undefined || value === "" || (Array.isArray(value) && value.length === 0))) {
                    setFormError((field.label || "This field") + " is required.");
                    return;
                }
            }
        }
        if (step < 5) setStep((current) => current + 1);
    };

    const handleBack = () => {
        setFormError("");
        setGateNotice(null);
        if (step === 0) onCancel();
        else setStep((current) => current - 1);
    };

    const captureGps = () => {
        if (!navigator.geolocation) {
            setGpsMessage(c.gpsFailed);
            return;
        }
        setGpsMessage(c.gpsHelp);
        navigator.geolocation.getCurrentPosition(
            ({ coords }) => {
                setGpsLocation({
                    latitude: coords.latitude,
                    longitude: coords.longitude,
                    accuracy: coords.accuracy
                });
                setGpsMessage(c.gpsAdded);
            },
            (error) => setGpsMessage(error.code === 1 ? c.gpsDenied : c.gpsFailed),
            { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 }
        );
    };

    const addPhotos = (fileList) => {
        const chosen = Array.from(fileList || []);
        if (!chosen.length) return;
        const remaining = MAX_PHOTOS - photos.length;
        const valid = chosen.filter((file) => ACCEPTED_TYPES.includes(file.type) && file.size <= MAX_FILE_SIZE);
        if (valid.length !== chosen.length) setPhotoError(c.photoType);
        else setPhotoError("");
        const accepted = valid.slice(0, remaining);
        if (valid.length > remaining) setPhotoError(c.photoLimit);
        setPhotos((current) => current.concat(accepted.map((file) => ({
            file,
            preview: URL.createObjectURL(file),
            key: file.name + "-" + file.lastModified + "-" + Math.random().toString(36).slice(2)
        }))));
    };

    const removePhoto = (key) => {
        const item = photos.find((photo) => photo.key === key);
        if (item) URL.revokeObjectURL(item.preview);
        setPhotos((current) => current.filter((photo) => photo.key !== key));
    };

    const findSimilar = async () => {
        setCheckingMatches(true);
        setMatchMessage("");
        setMatches([]);
        try {
            const payload = getPayload();
            const response = await api.post("/api/grievances/similar", {
                title: payload.title,
                description: payload.description,
                location: payload.location
            });
            const found = response.data.matches || [];
            setMatches(found);
            if (!found.length) setMatchMessage(c.noMatches);
        } catch (error) {
            setMatchMessage(getErrorMessage(error));
        } finally {
            setCheckingMatches(false);
        }
    };

    const supportExisting = async (match) => {
        setSupportingId(match.id);
        try {
            const payload = getPayload();
            const response = await api.post("/api/grievances/" + match.id + "/support", {
                title: payload.title,
                description: payload.description,
                location: payload.location
            });
            onSupported({ ...match, ...response.data });
        } catch (error) {
            setMatchMessage(getErrorMessage(error));
        } finally {
            setSupportingId(null);
        }
    };

    const submit = () => onSubmit(getPayload());

    const progress = ((step + 1) / 6) * 100;

    return (
        <section className="overflow-hidden rounded-[1.75rem] border border-sage/20 bg-white shadow-[0_18px_60px_-32px_rgba(48,69,52,0.32)]">
            <div className="border-b border-sage/15 bg-gradient-to-br from-[#eff6ef] via-[#f7faf6] to-[#f2f3ed] px-5 py-5 sm:px-8 sm:py-7">
                <div className="flex flex-wrap items-start justify-between gap-4">
                    <div className="flex items-center gap-3">
                        <div className="citizen-portal-icon flex h-12 w-12 items-center justify-center rounded-2xl bg-white text-sage shadow-sm ring-1 ring-sage/10">
                            <ShieldCheck size={25} />
                        </div>
                        <div>
                            <p className="text-xs font-bold uppercase tracking-[0.16em] text-sage">GrievSathi · Citizen assistance</p>
                            <h2 className="mt-1 text-xl font-bold text-slate-900 sm:text-2xl">{c.title}</h2>
                            <p className="mt-1 max-w-2xl text-sm leading-6 text-slate-600">{c.subtitle}</p>
                        </div>
                    </div>
                    <div className="flex flex-wrap items-center gap-2">
                        <label className="sr-only" htmlFor="guided-language">{c.language}</label>
                        <select
                            id="guided-language"
                            value={language}
                            onChange={(event) => {
                                setAppLanguage(event.target.value.slice(0, 2));
                                window.speechSynthesis?.cancel();
                                recognitionRef.current?.stop();
                                setListeningField("");
                            }}
                            className="rounded-xl border border-sage/20 bg-white px-3 py-2.5 text-sm font-semibold text-slate-700 outline-none transition hover:border-sage focus-visible:ring-2 focus-visible:ring-sage"
                        >
                            <option value="mr-IN">मराठी</option>
                            <option value="hi-IN">हिन्दी</option>
                            <option value="en-IN">English</option>
                        </select>
                        <button
                            type="button"
                            onClick={() => setAutoRead((current) => !current)}
                            aria-pressed={autoRead}
                            className="inline-flex items-center gap-2 rounded-xl border border-sage/20 bg-white px-3 py-2.5 text-xs font-semibold text-slate-700 transition hover:border-sage hover:bg-sage-light/10 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sage active:scale-95"
                        >
                            {autoRead ? <Volume2 size={16} className="text-sage" /> : <VolumeX size={16} />}
                            <span className="hidden sm:inline">{c.autoRead}</span>
                        </button>
                    </div>
                </div>
                <div className="mt-6">
                    <div className="mb-2 flex items-center justify-between gap-3">
                        <p className="text-xs font-semibold text-slate-600">{c.step} {step + 1} {c.of} 6</p>
                        <p className="text-xs font-semibold tabular-nums text-sage">{Math.round(progress)}%</p>
                    </div>
                    <div className="h-2 overflow-hidden rounded-full bg-white/80 ring-1 ring-sage/10">
                        <div className="h-full rounded-full bg-gradient-to-r from-sage to-[#9dbd92] transition-all duration-500 ease-out" style={{ width: progress + "%" }} />
                    </div>
                    <div className="mt-3 grid grid-cols-6 gap-1.5">
                        {c.steps.map((name, index) => (
                            <div key={name} className="min-w-0">
                                <div className={"mx-auto mb-1 flex h-7 w-7 items-center justify-center rounded-full text-[11px] font-bold transition " + (index < step ? "bg-sage text-white" : index === step ? "bg-sage text-white shadow-md shadow-sage/25" : "bg-white text-slate-400 ring-1 ring-slate-200")}>
                                    {index < step ? <Check size={14} /> : index + 1}
                                </div>
                                <p className={"hidden truncate text-center text-[10px] font-medium sm:block " + (index === step ? "text-sage" : "text-slate-400")}>{name}</p>
                            </div>
                        ))}
                    </div>
                </div>
            </div>

            <div className="p-5 sm:p-8">
                <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
                    <div className="flex items-center gap-3">
                        <div className="citizen-portal-icon flex h-11 w-11 items-center justify-center rounded-xl bg-sage-light/20 text-sage">
                            {[FilePlus2, UsersRound, MapPinned, CalendarClock, Landmark, FileImage].map((Icon, index) => index === step ? <Icon key={index} size={22} /> : null)}
                        </div>
                        <div>
                            <h3 className="text-lg font-bold text-slate-900 sm:text-xl">{c.steps[step]}</h3>
                            <p className="mt-0.5 text-xs text-slate-500">{step === 0 ? c.whatHint : step === 1 ? c.whoHint : step === 2 ? c.whereHint : step === 3 ? c.whenHint : step === 4 ? c.serviceHint : c.reviewHint}</p>
                        </div>
                    </div>
                    <button
                        type="button"
                        onClick={() => speak(c.prompts[step])}
                        className="inline-flex items-center gap-2 rounded-full border border-sage/20 bg-sage-light/10 px-3 py-2 text-xs font-semibold text-sage transition hover:-translate-y-0.5 hover:bg-sage-light/25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sage active:scale-95"
                    >
                        <AudioLines size={15} />
                        {c.speakQuestion}
                    </button>
                    <button
                        type="button"
                        onClick={() => window.speechSynthesis?.cancel()}
                        aria-label={languageKey === "mr" ? "आवाज थांबवा" : languageKey === "hi" ? "आवाज़ रोकें" : "Stop speech"}
                        title={languageKey === "mr" ? "आवाज थांबवा" : languageKey === "hi" ? "आवाज़ रोकें" : "Stop speech"}
                        className="inline-flex h-9 w-9 items-center justify-center rounded-full text-slate-500 transition hover:bg-rose-50 hover:text-rose-600 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sage active:scale-95"
                    >
                        <VolumeX size={16} />
                    </button>
                </div>

                {step === 0 && (
                    <div className="space-y-5">
                        <SectionField label={c.question} required hint={c.whatHint}>
                            <div className="relative">
                                <textarea
                                    aria-label={c.question}
                                    value={answers.issue}
                                    onChange={(event) => updateAnswer("issue", event.target.value)}
                                    rows={5}
                                    maxLength={6000}
                                    placeholder={c.whatPlaceholder}
                                    className="min-h-36 w-full rounded-2xl border border-slate-200 bg-white px-4 py-4 pr-14 text-sm leading-7 text-slate-800 outline-none transition placeholder:text-slate-400 hover:border-sage/50 focus:border-sage focus:ring-4 focus:ring-sage/10"
                                />
                                <div className="absolute bottom-3 right-3">
                                    <VoiceButton active={listeningField === "issue"} onClick={() => startVoiceInput("issue")} label={listeningField === "issue" ? c.stop : c.voice} />
                                </div>
                            </div>
                            <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
                                <p className="text-xs text-slate-500">{c.sampleLabel}</p>
                                <p className="text-[11px] tabular-nums text-slate-400">{answers.issue.length}/6000</p>
                            </div>
                        </SectionField>
                        <div className="flex flex-wrap gap-2">
                            {c.whatSamples.map((sample, index) => (
                                <button
                                    key={sample}
                                    type="button"
                                    onClick={() => updateAnswer("issue", [
                                        languageKey === "mr" ? "आमच्या भागात गेल्या तीन दिवसांपासून पाणी येत नाही." : languageKey === "hi" ? "हमारे इलाके में पिछले तीन दिनों से पानी नहीं आ रहा है।" : "There has been no water supply in our area for the last three days.",
                                        languageKey === "mr" ? "आमच्या रस्त्यावरील दिवे दोन दिवसांपासून बंद आहेत." : languageKey === "hi" ? "हमारी सड़क की स्ट्रीट लाइट दो दिनों से बंद है।" : "The streetlights on our road have not been working for two days.",
                                        languageKey === "mr" ? "गेल्या आठवड्यापासून आमच्या भागातील कचरा उचलला जात नाही." : languageKey === "hi" ? "पिछले सप्ताह से हमारे इलाके का कचरा नहीं उठाया गया है।" : "Garbage has not been collected in our area since last week."
                                    ][index])}
                                    className="rounded-full border border-sage/20 bg-sage-light/10 px-3 py-2 text-xs font-semibold text-sage transition hover:-translate-y-0.5 hover:border-sage hover:bg-sage-light/25 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sage active:scale-95"
                                >
                                    <span className="mr-1">＋</span>{sample}
                                </button>
                            ))}
                        </div>
                    </div>
                )}

                {step === 1 && (
                    <div className="space-y-5">
                        <div className="grid gap-3 sm:grid-cols-2">
                            {c.whoOptions.map((option) => {
                                const Icon = ICONS[option.icon] || UsersRound;
                                const active = answers.affected === option.value;
                                return (
                                    <button
                                        key={option.value}
                                        type="button"
                                        onClick={() => updateAnswer("affected", option.value)}
                                        aria-pressed={active}
                                        className={"group flex items-center gap-3 rounded-2xl border p-4 text-left transition duration-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sage focus-visible:ring-offset-2 active:scale-[0.99] " + (active ? "border-sage bg-sage-light/15 shadow-sm ring-2 ring-sage/15" : "border-slate-200 bg-white hover:-translate-y-0.5 hover:border-sage/50 hover:bg-sage-light/5")}
                                    >
                                        <span className={"flex h-11 w-11 shrink-0 items-center justify-center rounded-xl transition " + (active ? "bg-sage text-white" : "bg-slate-100 text-slate-500 group-hover:bg-sage-light/20 group-hover:text-sage")}>
                                            <Icon size={21} />
                                        </span>
                                        <span className="min-w-0 flex-1">
                                            <span className="block text-sm font-bold text-slate-800">{option.label}</span>
                                            <span className="mt-0.5 block text-xs text-slate-500">{option.detail}</span>
                                        </span>
                                        <span className={"flex h-5 w-5 items-center justify-center rounded-full border " + (active ? "border-sage bg-sage text-white" : "border-slate-300 text-transparent")}>
                                            <Check size={12} />
                                        </span>
                                    </button>
                                );
                            })}
                        </div>
                        <SectionField label={c.affectedDetails} hint={c.affectedHint || c.whoHint}>
                            <div className="flex gap-2">
                                <input
                                    aria-label={c.affectedDetails}
                                    maxLength={300}
                                    value={answers.affectedDetails}
                                    onChange={(event) => updateAnswer("affectedDetails", event.target.value)}
                                    placeholder={c.affectedPlaceholder}
                                    className="min-w-0 flex-1 rounded-xl border border-slate-200 px-4 py-3 text-sm outline-none transition placeholder:text-slate-400 hover:border-sage/50 focus:border-sage focus:ring-4 focus:ring-sage/10"
                                />
                                <VoiceButton active={listeningField === "affectedDetails"} onClick={() => startVoiceInput("affectedDetails")} label={c.voice} />
                            </div>
                        </SectionField>
                    </div>
                )}

                {step === 2 && (
                    <div className="space-y-5">
                        <div className="grid gap-4 sm:grid-cols-2">
                            <LocationSelect
                                label={c.stateLabel} value={answers.state} placeholder={c.statePlaceholder}
                                options={locationStates} loading={locationLoading.states} disabled={false}
                                onChange={(value) => {
                                    updateAnswer("state", value);
                                    setAnswers((current) => ({ ...current, state: value, district: "", city: "", taluka: "" }));
                                    setLocationDistricts([]); setLocationCities([]); setLocationTalukas([]);
                                }}
                            />
                            <LocationSelect
                                label={c.districtLabel} value={answers.district} placeholder={c.districtSelectPlaceholder}
                                options={locationDistricts} loading={locationLoading.districts} disabled={!answers.state}
                                onChange={(value) => {
                                    updateAnswer("district", value);
                                    setAnswers((current) => ({ ...current, district: value, city: "", taluka: "" }));
                                    setLocationCities([]); setLocationTalukas([]);
                                }}
                            />
                            <LocationSelect
                                label={c.cityLabel} value={answers.city} placeholder={c.cityPlaceholder}
                                options={locationCities} loading={locationLoading.cities} disabled={!answers.district} required={false}
                                onChange={(value) => updateAnswer("city", value)}
                            />
                            <LocationSelect
                                label={c.talukaLabel} value={answers.taluka} placeholder={c.talukaSelectPlaceholder}
                                options={locationTalukas} loading={locationLoading.talukas} disabled={!answers.district}
                                onChange={(value) => updateAnswer("taluka", value)}
                            />
                            <div className="sm:col-span-2">
                                <SectionField label={c.area} required hint={languageKey === "mr" ? "तुमच्या गल्लीचे, रस्त्याचे किंवा प्रभागाचे नाव लिहा." : languageKey === "hi" ? "अपनी गली, सड़क या वार्ड का नाम लिखें।" : "Enter your lane, street or ward name."}>
                                    <input aria-label={c.area} maxLength={100} value={answers.area} onChange={(event) => updateAnswer("area", event.target.value)} placeholder={c.areaPlaceholder} className="w-full rounded-xl border border-slate-200 px-4 py-3 text-sm outline-none transition placeholder:text-slate-400 hover:border-sage/50 focus:border-sage focus:ring-4 focus:ring-sage/10" />
                                </SectionField>
                            </div>
                            <div className="sm:col-span-2">
                                <SectionField label={c.landmark} required hint={languageKey === "mr" ? "जवळची ओळखण्याजोगी जागा लिहा, जेणेकरून अधिकारी ठिकाण सहज शोधू शकतील." : languageKey === "hi" ? "ऐसी नजदीकी जगह लिखें जिससे अधिकारी स्थान आसानी से पहचान सकें।" : "Enter a nearby identifiable place so officers can locate the grievance accurately."}>
                                    <div className="flex gap-2">
                                        <input aria-label={c.landmark} maxLength={150} value={answers.landmark} onChange={(event) => updateAnswer("landmark", event.target.value)} placeholder={c.landmarkPlaceholder} required aria-required="true" className="min-w-0 flex-1 rounded-xl border border-slate-200 px-4 py-3 text-sm outline-none transition placeholder:text-slate-400 hover:border-sage/50 focus:border-sage focus:ring-4 focus:ring-sage/10" />
                                        <VoiceButton active={listeningField === "landmark"} onClick={() => startVoiceInput("landmark")} label={c.voice} />
                                    </div>
                                </SectionField>
                            </div>
                        </div>
                        {locationLoadError && <Notice tone="warn">{locationLoadError}</Notice>}
                        <div className="rounded-2xl border border-sage/15 bg-sage-light/10 p-4">
                            <div className="flex flex-wrap items-center justify-between gap-3">
                                <div className="flex items-center gap-2">
                                    <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-white text-sage"><Navigation size={19} /></span>
                                    <div>
                                        <p className="text-sm font-bold text-slate-800">{c.gps}</p>
                                        <p className="mt-0.5 text-xs text-slate-500">{c.gpsHelp}</p>
                                    </div>
                                </div>
                                <Button type="button" variant="secondary" size="sm" icon={MapPin} onClick={captureGps}>
                                    {gpsLocation ? c.gpsAdded : c.gps}
                                </Button>
                            </div>
                            {gpsLocation && <p className="mt-3 rounded-lg bg-white/80 px-3 py-2 text-xs text-sage">GPS: {gpsLocation.latitude.toFixed(5)}, {gpsLocation.longitude.toFixed(5)} · ±{Math.round(gpsLocation.accuracy)} m</p>}
                            {gpsMessage && <p role="status" className="mt-2 text-xs text-slate-500">{gpsMessage}</p>}
                        </div>
                    </div>
                )}

                {step === 3 && (
                    <div className="space-y-5">
                        <SectionField label={c.duration} required hint={c.whenHint}>
                            <div className="flex gap-2">
                                <input aria-label={c.duration} maxLength={200} value={answers.duration} onChange={(event) => updateAnswer("duration", event.target.value)} placeholder={c.durationPlaceholder} className="min-w-0 flex-1 rounded-xl border border-slate-200 px-4 py-3 text-sm outline-none transition placeholder:text-slate-400 hover:border-sage/50 focus:border-sage focus:ring-4 focus:ring-sage/10" />
                                <VoiceButton active={listeningField === "duration"} onClick={() => startVoiceInput("duration")} label={c.voice} />
                            </div>
                        </SectionField>
                        <SectionField label={c.impact} hint={c.impactHint}>
                            <div className="relative">
                                <textarea aria-label={c.impact} maxLength={2000} value={answers.impact} onChange={(event) => updateAnswer("impact", event.target.value)} rows={4} placeholder={c.impactPlaceholder} className="min-h-28 w-full rounded-xl border border-slate-200 px-4 py-3 pr-14 text-sm leading-6 outline-none transition placeholder:text-slate-400 hover:border-sage/50 focus:border-sage focus:ring-4 focus:ring-sage/10" />
                                <div className="absolute bottom-3 right-3">
                                    <VoiceButton active={listeningField === "impact"} onClick={() => startVoiceInput("impact")} label={c.voice} />
                                </div>
                            </div>
                        </SectionField>
                        {gateNotice && (
                            <Notice tone={gateNotice.status === "out_of_scope" ? "error" : "warn"} title={gateNotice.status === "out_of_scope" ? c.gateOut : c.gateUnclear}>
                                {gateNotice.reason} <span className="font-semibold">{c.edit}</span>
                            </Notice>
                        )}
                    </div>
                )}

                {step === 4 && (
                    <div className="space-y-6">
                        <SectionField label={c.category} hint={c.serviceHint}>
                            <div className="relative">
                                <select
                                    aria-label={c.category}
                                    value={selectedCategoryCode}
                                    onChange={(event) => setSelectedCategoryCode(event.target.value)}
                                    disabled={categoriesLoading || categories.length === 0}
                                    className="w-full appearance-none rounded-xl border border-slate-200 bg-white px-4 py-3.5 pr-11 text-sm outline-none transition hover:border-sage/50 focus:border-sage focus:ring-4 focus:ring-sage/10 disabled:bg-slate-50"
                                >
                                    <option value="">{categoriesLoading ? c.categoryLoading : c.categoryPlaceholder}</option>
                                    {categories.map((category) => <option key={category.category_code} value={category.category_code}>{category.category} — {category.subcategory}</option>)}
                                </select>
                                <ChevronDown size={17} className="pointer-events-none absolute right-4 top-1/2 -translate-y-1/2 text-slate-400" />
                            </div>
                            {categoryError && <p className="mt-2 text-xs text-amber-700">{c.categoryError}</p>}
                        </SectionField>

                        {policyFieldsLoading && <p className="text-xs text-slate-500">Loading additional questions for this category…</p>}
                        {policyFieldsError && (
                            <Notice tone="warn">
                                {policyFieldsError}
                                <button type="button" onClick={() => setPolicyFieldsReloadKey((value) => value + 1)} className="ml-2 font-semibold underline">Retry</button>
                            </Notice>
                        )}
                        {!policyFieldsLoading && policyFields.map((field) => {
                            const value = policyFieldValues[field.field_key] ?? (field.field_type === "checkbox" ? false : field.field_type === "multiselect" ? [] : "");
                            const update = (next) => setPolicyFieldValues((current) => ({ ...current, [field.field_key]: next }));
                            return (
                                <SectionField key={field.id} label={field.label} required={field.is_required} hint={field.helper_text}>
                                    {field.field_type === "textarea" ? (
                                        <textarea value={value} onChange={(event) => update(event.target.value)} placeholder={field.placeholder || ""} required={Boolean(field.is_required)} minLength={field.validation_config?.min_length} maxLength={field.validation_config?.max_length} rows={3} className="w-full rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm outline-none focus:border-sage focus:ring-4 focus:ring-sage/10" />
                                    ) : field.field_type === "select" ? (
                                        <select value={value} onChange={(event) => update(event.target.value)} required={Boolean(field.is_required)} className="w-full rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm outline-none focus:border-sage focus:ring-4 focus:ring-sage/10">
                                            <option value="">Select an option</option>
                                            {(field.options || []).map((option) => {
                                                const optionValue = typeof option === "object" ? String(option.value) : String(option);
                                                const optionLabel = typeof option === "object" ? String(option.label ?? option.value) : String(option);
                                                return <option key={optionValue} value={optionValue}>{optionLabel}</option>;
                                            })}
                                        </select>
                                    ) : field.field_type === "multiselect" ? (
                                        <div className="space-y-2">
                                            {(field.options || []).map((option) => {
                                                const optionValue = typeof option === "object" ? String(option.value) : String(option);
                                                const optionLabel = typeof option === "object" ? String(option.label ?? option.value) : String(option);
                                                const checked = value.includes(optionValue);
                                                return <label key={optionValue} className="flex items-center gap-2 text-sm text-slate-700"><input type="checkbox" checked={checked} onChange={(event) => update(event.target.checked ? [...value, optionValue] : value.filter((item) => item !== optionValue))} />{optionLabel}</label>;
                                            })}
                                        </div>
                                    ) : field.field_type === "checkbox" ? (
                                        <label className="flex items-center gap-2 text-sm text-slate-700"><input type="checkbox" checked={Boolean(value)} onChange={(event) => update(event.target.checked)} />{field.placeholder || field.label}</label>
                                    ) : field.field_type === "file" ? (
                                        <p className="rounded-xl bg-slate-50 px-3 py-2 text-xs text-slate-500">File fields are not enabled in this form yet. Please contact the department if supporting documents are required.</p>
                                    ) : (
                                        <input type={field.field_type === "number" ? "number" : field.field_type === "date" ? "date" : "text"} value={value} onChange={(event) => update(field.field_type === "number" ? (event.target.value === "" ? "" : Number(event.target.value)) : event.target.value)} placeholder={field.placeholder || ""} required={Boolean(field.is_required)} min={field.field_type === "number" ? field.validation_config?.min : undefined} max={field.field_type === "number" ? field.validation_config?.max : undefined} minLength={field.field_type === "text" ? field.validation_config?.min_length : undefined} maxLength={field.field_type === "text" ? field.validation_config?.max_length : undefined} pattern={field.field_type === "text" ? field.validation_config?.pattern : undefined} className="w-full rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm outline-none focus:border-sage focus:ring-4 focus:ring-sage/10" />
                                    )}
                                </SectionField>
                            );
                        })}
                        {suggestedCategory && (
                            <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-sage/20 bg-sage-light/10 p-4">
                                <div className="flex items-start gap-3">
                                    <span className="flex h-10 w-10 items-center justify-center rounded-xl bg-white text-sage"><Sparkles size={19} /></span>
                                    <div>
                                        <p className="text-[11px] font-bold uppercase tracking-wider text-sage">{c.suggestion}</p>
                                        <p className="mt-1 text-sm font-bold text-slate-800">{suggestedCategory.category} — {suggestedCategory.subcategory}</p>
                                    </div>
                                </div>
                                {selectedCategoryCode !== suggestedCategory.category_code && (
                                    <Button size="sm" variant="secondary" onClick={() => setSelectedCategoryCode(suggestedCategory.category_code)}>{c.useSuggestion}</Button>
                                )}
                                {selectedCategoryCode === suggestedCategory.category_code && <span className="inline-flex items-center gap-1 text-xs font-semibold text-sage"><BadgeCheck size={15} /> Selected</span>}
                            </div>
                        )}
                        {!suggestedCategory && <p className="rounded-xl bg-slate-50 px-4 py-3 text-xs leading-5 text-slate-600">{c.noSuggestion}</p>}
                        <div className="space-y-3">
                            <p className="text-sm font-semibold text-slate-800">{c.urgency}</p>
                            <div className="grid gap-2 sm:grid-cols-2">
                                {c.urgencyOptions.map((option) => {
                                    const active = urgency === option.value;
                                    return (
                                        <button key={option.value} type="button" onClick={() => setUrgency(option.value)} aria-pressed={active} className={"flex items-center gap-3 rounded-xl border p-3 text-left transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-sage active:scale-[0.99] " + (active ? "border-sage bg-sage-light/10 ring-2 ring-sage/10" : "border-slate-200 hover:border-sage/40 hover:bg-sage-light/5")}>
                                            <span className={"flex h-8 w-8 items-center justify-center rounded-lg " + (active ? "bg-sage text-white" : "bg-slate-100 text-slate-500")}>{active ? <Check size={16} /> : <Zap size={16} />}</span>
                                            <span className="min-w-0">
                                                <span className="block text-sm font-semibold text-slate-800">{option.label}</span>
                                                <span className="mt-0.5 block text-xs text-slate-500">{option.detail}</span>
                                            </span>
                                        </button>
                                    );
                                })}
                            </div>
                        </div>
                        <Notice tone="info">{c.categoryAuto}. Sensitive or safety-related complaints may still need human review.</Notice>
                    </div>
                )}

                {step === 5 && (
                    <div className="space-y-6">
                        <div>
                            <div className="mb-3 flex items-center justify-between gap-3">
                                <div>
                                    <h4 className="text-sm font-bold text-slate-800">{c.evidenceTitle}</h4>
                                    <p className="mt-1 text-xs text-slate-500">{c.evidenceHint}</p>
                                </div>
                                <span className="rounded-full bg-slate-100 px-2.5 py-1 text-[10px] font-bold uppercase tracking-wide text-slate-500">{c.optional}</span>
                            </div>
                            <div
                                onDragOver={(event) => event.preventDefault()}
                                onDrop={(event) => { event.preventDefault(); addPhotos(event.dataTransfer.files); }}
                                className="rounded-2xl border-2 border-dashed border-sage/30 bg-gradient-to-br from-sage-light/10 to-white p-5 text-center transition hover:border-sage hover:bg-sage-light/10"
                            >
                                <span className="mx-auto flex h-14 w-14 items-center justify-center rounded-2xl bg-white text-sage shadow-sm ring-1 ring-sage/10"><ImagePlus size={26} /></span>
                                <p className="mt-3 text-sm font-bold text-slate-800">{c.dropTitle}</p>
                                <p className="mt-1 text-xs text-slate-500">{c.dropSubtitle}</p>
                                <div className="mt-4 flex flex-wrap justify-center gap-2">
                                    <Button type="button" size="sm" variant="secondary" icon={Camera} onClick={() => cameraRef.current?.click()}>{c.camera}</Button>
                                    <Button type="button" size="sm" variant="secondary" icon={ImagePlus} onClick={() => galleryRef.current?.click()}>{c.gallery}</Button>
                                </div>
                                <p className="mt-3 text-[11px] text-slate-400">{c.fileRules}</p>
                                <input ref={cameraRef} type="file" accept="image/jpeg,image/png,image/webp" capture="environment" className="hidden" onChange={(event) => { addPhotos(event.target.files); event.target.value = ""; }} />
                                <input ref={galleryRef} type="file" accept="image/jpeg,image/png,image/webp" multiple className="hidden" onChange={(event) => { addPhotos(event.target.files); event.target.value = ""; }} />
                            </div>
                            {photoError && <p role="alert" className="mt-2 text-xs text-rose-600">{photoError}</p>}
                            {photos.length > 0 ? (
                                <div className="mt-4 grid grid-cols-2 gap-3 sm:grid-cols-3">
                                    {photos.map((item) => (
                                        <div key={item.key} className="group relative overflow-hidden rounded-xl border border-slate-200 bg-slate-50">
                                            <img src={item.preview} alt={item.file.name} className="h-32 w-full object-cover transition duration-300 group-hover:scale-105" />
                                            <div className="flex items-center justify-between gap-2 px-2.5 py-2">
                                                <span className="min-w-0 truncate text-[11px] font-medium text-slate-600">{item.file.name}</span>
                                                <button type="button" onClick={() => removePhoto(item.key)} aria-label={c.remove} className="flex h-7 w-7 shrink-0 items-center justify-center rounded-lg text-rose-600 transition hover:bg-rose-50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-rose-400 active:scale-90"><X size={15} /></button>
                                            </div>
                                        </div>
                                    ))}
                                </div>
                            ) : <p className="mt-3 text-xs text-slate-400">{c.noPhoto}</p>}
                        </div>

                        <div className="rounded-2xl border border-slate-200 bg-slate-50/80 p-4 sm:p-5">
                            <div className="flex flex-wrap items-center justify-between gap-3">
                                <div className="flex items-center gap-2">
                                    <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-white text-sage"><CircleHelp size={19} /></span>
                                    <div>
                                        <p className="text-sm font-bold text-slate-800">{c.findSimilar}</p>
                                        <p className="text-xs text-slate-500">{languageKey === "mr" ? "त्याच समस्येबद्दल आधीच तक्रार आहे का ते तपासा." : languageKey === "hi" ? "जांचें कि इसी समस्या की शिकायत पहले से है या नहीं।" : "Check whether someone has already reported the same issue."}</p>
                                    </div>
                                </div>
                                <Button type="button" size="sm" variant="secondary" loading={checkingMatches} onClick={findSimilar}>{checkingMatches ? c.finding : c.findSimilar}</Button>
                            </div>
                            {matchMessage && <p role="status" className="mt-3 text-xs text-slate-600">{matchMessage}</p>}
                            {matches.length > 0 && (
                                <div className="mt-4 space-y-3">
                                    <p className="text-xs font-bold text-slate-700">{c.matchesTitle}</p>
                                    {matches.map((match) => (
                                        <div key={match.id} className="rounded-xl border border-slate-200 bg-white p-3">
                                            <div className="flex flex-wrap items-center justify-between gap-2">
                                                <p className="text-sm font-semibold text-slate-800">#{match.id} · {match.title}</p>
                                                <span className="rounded-full bg-sage-light/20 px-2 py-1 text-[10px] font-bold text-sage">{match.similarity_score}%</span>
                                            </div>
                                            <p className="mt-1 line-clamp-2 text-xs leading-5 text-slate-500">{match.description}</p>
                                            <Button size="sm" variant="soft" className="mt-3" loading={supportingId === match.id} disabled={!!supportingId} onClick={() => supportExisting(match)}>{c.support}</Button>
                                        </div>
                                    ))}
                                </div>
                            )}
                        </div>

                        <div className="rounded-2xl border border-sage/20 bg-white p-4 sm:p-5">
                            <div className="mb-4 flex items-center gap-2">
                                <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-sage-light/15 text-sage"><ClipboardIcon /></span>
                                <div>
                                    <h4 className="text-sm font-bold text-slate-900">{c.reviewTitle}</h4>
                                    <p className="text-xs text-slate-500">{c.reviewHint}</p>
                                </div>
                            </div>
                            <div className="space-y-3 text-sm">
                                <ReviewRow label={c.reviewWhat} value={answers.issue} />
                                <ReviewRow label={c.reviewWho} value={affectedLabel + (answers.affectedDetails ? " · " + answers.affectedDetails : "")} />
                                <ReviewRow label={c.reviewWhere} value={locationText} />
                                <ReviewRow label={c.reviewWhen} value={answers.duration} />
                                {answers.impact && <ReviewRow label={c.reviewImpact} value={answers.impact} />}
                                <ReviewRow label={c.reviewService} value={selectedCategory ? selectedCategory.category + " — " + selectedCategory.subcategory : c.categoryAuto} />
                                <ReviewRow label={c.reviewUrgency} value={c.urgencyOptions.find((item) => item.value === urgency)?.label || urgency} />
                                <ReviewRow label={c.reviewPhotos} value={String(photos.length)} />
                            </div>
                        </div>
                        {submitError && <Notice tone="error">{submitError}</Notice>}
                        <p className="flex items-center gap-2 text-xs leading-5 text-slate-500"><ShieldCheck size={15} className="shrink-0 text-sage" />{c.submitNote}</p>
                    </div>
                )}

                {speechMessage && <p role="status" aria-live="polite" className="mt-4 flex items-center gap-2 text-xs text-slate-500"><AudioLines size={14} className={listeningField ? "animate-pulse text-sage" : ""} />{speechMessage}</p>}
                {formError && <div className="mt-5"><Notice tone="error">{formError}</Notice></div>}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 border-t border-slate-100 bg-slate-50/70 px-5 py-4 sm:px-8">
                <Button type="button" variant="ghost" icon={ArrowLeft} onClick={handleBack}>{step === 0 ? c.back : languageKey === "mr" ? "मागे" : languageKey === "hi" ? "वापस" : "Previous"}</Button>
                {step < 5 ? (
                    <Button type="button" icon={step === 3 ? Sparkles : ArrowRight} loading={checkingComplaint} onClick={handleNext}>
                        {step === 3 ? c.checkNext : c.next}
                    </Button>
                ) : (
                    <Button type="button" icon={ShieldCheck} loading={submitting} disabled={submitting} onClick={submit}>
                        {submitting ? c.submitting : c.submit}
                    </Button>
                )}
            </div>
        </section>
    );
}

function ClipboardIcon() {
    return <FilePlus2 size={18} />;
}

function ReviewRow({ label, value }) {
    return (
        <div className="grid gap-1 border-b border-slate-100 pb-2 last:border-0 last:pb-0 sm:grid-cols-[150px_1fr] sm:gap-3">
            <p className="text-xs font-semibold text-slate-500">{label}</p>
            <p className="whitespace-pre-wrap break-words text-xs leading-5 text-slate-800">{value || "—"}</p>
        </div>
    );
}

export default GuidedGrievanceWizard;
