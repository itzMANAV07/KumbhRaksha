import { useEffect, useState } from "react";
import { useNavigate } from "react-router-dom";
import { api, type FacilityOption, type ZoneResponse } from "../api/client";
import { SimBadge } from "../components/SimBadge";

const ZONE_NAMES: Record<string, string> = {
  "har-ki-pauri": "Har Ki Pauri",
  "brahmakund": "Brahmakund",
  "ganga-ghat-upper": "Ganga Ghat (Upper)",
  "subhash-ghat": "Subhash Ghat",
  "moti-bazaar": "Moti Bazaar",
  "railway-road": "Railway Road Entry",
};

const LANGUAGES = [
  { code: "en", label: "EN", name: "English" },
  { code: "hi", label: "HI", name: "हिन्दी" },
  { code: "bn", label: "BN", name: "বাংলা" },
  { code: "mr", label: "MR", name: "मराठी" },
  { code: "gu", label: "GU", name: "ગુજરાતી" },
  { code: "te", label: "TE", name: "తెలుగు" },
  { code: "ta", label: "TA", name: "தமிழ்" },
];

const MENU: Record<string, string[]> = {
  en: ["Crowd status", "Nearby facilities", "Adjacent-zone suggestion", "Record SOS demo", "Lost and found", "Open dashboard"],
  hi: ["भीड़ की स्थिति", "पास की सुविधाएँ", "पास के क्षेत्र का सुझाव", "डेमो SOS दर्ज करें", "खोया-पाया", "डैशबोर्ड खोलें"],
  bn: ["ভিড়ের অবস্থা", "কাছের সুবিধা", "পাশের জোনের পরামর্শ", "ডেমো SOS নথিভুক্ত করুন", "হারানো ও পাওয়া", "ড্যাশবোর্ড খুলুন"],
  mr: ["गर्दीची स्थिती", "जवळच्या सुविधा", "शेजारील क्षेत्राची सूचना", "डेमो SOS नोंदवा", "हरवले-सापडले", "डॅशबोर्ड उघडा"],
  gu: ["ભીડની સ્થિતિ", "નજીકની સુવિધાઓ", "પાસના ઝોનનું સૂચન", "ડેમો SOS નોંધો", "ખોવાયેલું અને મળેલું", "ડેશબોર્ડ ખોલો"],
  te: ["రద్దీ స్థితి", "సమీప సౌకర్యాలు", "పక్క జోన్ సూచన", "డెమో SOS నమోదు", "తప్పిపోయినవి మరియు దొరికినవి", "డాష్‌బోర్డ్ తెరవండి"],
  ta: ["கூட்ட நிலை", "அருகிலுள்ள வசதிகள்", "அடுத்த மண்டலப் பரிந்துரை", "டெமோ SOS பதிவு", "தொலைந்தவை மற்றும் கிடைத்தவை", "டாஷ்போர்டைத் திறக்கவும்"],
};

const PROMPTS = [
  "How is the crowd at Har Ki Pauri?",
  "Show nearby facilities",
  "Suggest a lower-density adjacent zone",
  "help",
];

export function ChatSim() {
  const navigate = useNavigate();
  const [lang, setLang] = useState("en");
  const [chatId] = useState(() => `web-chat-${Date.now()}`);
  const [facilities, setFacilities] = useState<FacilityOption[]>([]);
  const [locationId, setLocationId] = useState("");
  const [userCoords, setUserCoords] = useState<{ lat: number; lon: number } | null>(null);
  const [userZone, setUserZone] = useState<ZoneResponse | null>(null);
  const [locating, setLocating] = useState(false);
  const [showSosSetup, setShowSosSetup] = useState(false);
  const [freeText, setFreeText] = useState("");
  const [sending, setSending] = useState(false);
  const [response, setResponse] = useState("Choose an action to see a short demo response.");
  const [responseTitle, setResponseTitle] = useState("Welcome");

  useEffect(() => {
    api.getFacilities().then(setFacilities).catch(() => setFacilities([]));
  }, []);

  const handleUseMyLocation = () => {
    if (!("geolocation" in navigator)) {
      setResponseTitle("Location unavailable");
      setResponse("Your browser does not support geolocation.");
      return;
    }
    setLocating(true);
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        const coords = { lat: pos.coords.latitude, lon: pos.coords.longitude };
        setUserCoords(coords);
        try {
          const zone = await api.getZoneAt(coords.lat, coords.lon);
          setUserZone(zone);
          const divertName = zone.divert_to
            ? ZONE_NAMES[zone.divert_to] ?? zone.divert_to
            : null;
          setResponseTitle(`Your zone: ${zone.name}`);
          setResponse(
            divertName
              ? `Detected zone: ${zone.name} (${(zone.level ?? "green").toUpperCase()}, ${(zone.density ?? 0).toFixed(2)} p/m²). Divert suggestion: ${divertName}. [SIMULATED DATA]`
              : `Detected zone: ${zone.name} (${(zone.level ?? "green").toUpperCase()}, ${(zone.density ?? 0).toFixed(2)} p/m²). No diversion needed right now. [SIMULATED DATA]`
          );
        } catch {
          setUserZone(null);
          setResponseTitle("Outside demo zones");
          setResponse("Your current location is outside the 6 simulated Mela zones.");
        } finally {
          setLocating(false);
        }
      },
      () => {
        setLocating(false);
        setResponseTitle("Location blocked");
        setResponse("Could not read browser location. Allow location permission or pick a sample facility.");
      },
      { enableHighAccuracy: true, timeout: 8000 }
    );
  };

  const handleFreeTextSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = freeText.trim();
    if (!trimmed || sending) return;

    setSending(true);
    setResponseTitle(trimmed);
    setResponse("Checking the demo data…");
    try {
      const result = await api.sendChat({
        chat_id: chatId,
        text: trimmed,
        language: lang,
        ...(userCoords ? { lat: userCoords.lat, lon: userCoords.lon } : {}),
      });
      setResponse(result.text);
      setFreeText("");
    } catch {
      setResponse("Could not reach the server. Check that the backend is running, then try again.");
    } finally {
      setSending(false);
    }
  };

  const chooseAction = async (index: number) => {
    if (index === 4) {
      navigate("/lost-found");
      return;
    }
    if (index === 5) {
      navigate("/");
      return;
    }
    if (index === 3 && !showSosSetup) {
      setShowSosSetup(true);
      setResponseTitle("SOS demo");
      setResponse("Choose a sample location, then record a simulated SOS incident.");
      return;
    }
    if (sending) return;

    const prompt =
      index === 0 && userCoords ? "How is the crowd here?" : PROMPTS[index];
    if (!prompt) return;
    const selected = facilities.find((facility) => facility.id === locationId);
    if (index === 3 && !selected) {
      setResponse("Select a sample location first. The location comes from the demo facilities list.");
      return;
    }

    setSending(true);
    setResponseTitle(MENU[lang][index]);
    setResponse("Checking the demo data…");
    try {
      const coordsPayload =
        index === 3 && selected
          ? { lat: selected.lat, lon: selected.lon }
          : (index === 0 || index === 2) && userCoords
          ? { lat: userCoords.lat, lon: userCoords.lon }
          : {};
      const result = await api.sendChat({
        chat_id: chatId,
        text: prompt,
        language: lang,
        ...coordsPayload,
      });
      setResponse(result.text);
    } catch {
      setResponse("Could not reach the server. Check that the backend is running, then try again.");
    } finally {
      setSending(false);
    }
  };

  return (
    <main className="chat-sim">
      <header className="chat-sim__header">
        <div>
          <h1 className="page-title">Safety help</h1>
          <p className="page-subtitle">Choose a button. Responses use simulated data.</p>
        </div>
        <div className="chat-sim__header-right">
          <button
            type="button"
            className="btn btn--secondary"
            onClick={handleUseMyLocation}
            disabled={locating}
          >
            {locating ? "Locating…" : "Use my location"}
          </button>
          <SimBadge />
          <div className="lang-toggle-bar" role="group" aria-label="Select language">
            {LANGUAGES.map((language) => (
              <button
                key={language.code}
                className={`lang-toggle__btn ${lang === language.code ? "lang-toggle__btn--active" : ""}`}
                onClick={() => setLang(language.code)}
                type="button"
                title={language.name}
                aria-pressed={lang === language.code}
              >
                {language.label}
              </button>
            ))}
          </div>
        </div>
      </header>

      <section className="chat-sim__workspace" aria-label="Safety help menu">
        <div className="chat-sim__response" aria-live="polite">
          {userZone && (
            <div className="lf-notification-note" role="status" style={{ marginBottom: "0.75rem" }}>
              <strong>Your zone: {userZone.name}</strong>{" "}
              ({(userZone.level ?? "green").toUpperCase()})
              {userZone.divert_to
                ? ` · Divert to: ${ZONE_NAMES[userZone.divert_to] ?? userZone.divert_to}`
                : " · No diversion needed"}
            </div>
          )}
          <span className="chat-sim__response-label">{responseTitle}</span>
          <p>{response}</p>
          {showSosSetup && (
            <div className="chat-sim__sos-setup">
              <label htmlFor="sos-demo-location">Sample location</label>
              <select id="sos-demo-location" value={locationId} onChange={(event) => setLocationId(event.target.value)}>
                <option value="">Choose a location</option>
                {facilities.filter((facility) => facility.demo).map((facility) => (
                  <option key={facility.id} value={facility.id}>{facility.name}</option>
                ))}
              </select>
              <button className="btn btn--primary" onClick={() => void chooseAction(3)} disabled={sending || !locationId} type="button">
                {sending ? "Saving…" : "Record demo SOS"}
              </button>
            </div>
          )}
        </div>

        <nav className="chat-sim__menu" aria-label="Choose an action">
          <h2>What do you need?</h2>
          <div className="chat-sim__menu-grid">
            {MENU[lang].map((label, index) => (
              <button
                key={label}
                type="button"
                className="chat-sim__menu-button"
                onClick={() => void chooseAction(index)}
                disabled={sending}
              >
                <span className="chat-sim__menu-index">0{index + 1}</span>
                <span>{label}</span>
                {index < 4 && <span className="chat-sim__menu-arrow" aria-hidden="true">→</span>}
              </button>
            ))}
          </div>
          <form
            onSubmit={handleFreeTextSubmit}
            style={{ display: "flex", gap: "0.5rem", marginTop: "0.85rem", alignItems: "center" }}
          >
            <input
              id="chat-free-text"
              type="text"
              maxLength={500}
              placeholder="Ask in English or Hinglish, e.g. Moti Bazaar pe kitni bheed hai"
              value={freeText}
              onChange={(e) => setFreeText(e.target.value)}
              disabled={sending}
              style={{ flex: 1, padding: "0.55rem 0.75rem" }}
              aria-label="Ask safety assistant"
            />
            <button
              id="chat-free-send-btn"
              type="submit"
              className="btn btn--primary"
              disabled={sending || !freeText.trim()}
            >
              Send
            </button>
          </form>
          <button
            type="button"
            className="chat-sim__back-button"
            onClick={() => { setShowSosSetup(false); setResponseTitle("Welcome"); setResponse("Choose an action to see a short demo response."); }}
          >
            Back to menu
          </button>
        </nav>
      </section>
    </main>
  );
}
