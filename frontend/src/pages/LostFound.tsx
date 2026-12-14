/**
 * LostFound : tab for submitting lost/found person reports and checking matches with a claim token.
 */
import { useEffect, useState } from "react";
import { api, type MatchResult, type ZoneResponse } from "../api/client";
import { SimBadge } from "../components/SimBadge";

type TabMode = "lost" | "found" | "lookup";

interface FormState {
  type: "lost" | "found";
  name: string;
  age: string;
  gender: "" | "male" | "female" | "other" | "unknown";
  height_band: "" | "child_small" | "child" | "teen" | "adult";
  language_spoken: string;
  distinguishing_marks: string;
  clothing_color: string;
  clothing_garment: string;
  zone_id: string;
  contact_phone: string;
}

const DEFAULT_FORM: FormState = {
  type: "lost",
  name: "",
  age: "",
  gender: "",
  height_band: "",
  language_spoken: "",
  distinguishing_marks: "",
  clothing_color: "",
  clothing_garment: "",
  zone_id: "",
  contact_phone: "",
};

export function LostFound() {
  const [zones, setZones] = useState<ZoneResponse[]>([]);
  const [tab, setTab] = useState<TabMode>("lost");
  const [form, setForm] = useState<FormState>(DEFAULT_FORM);
  const [submitting, setSubmitting] = useState(false);
  const [reportId, setReportId] = useState<number | null>(null);
  const [claimToken, setClaimToken] = useState<string | null>(null);
  const [lookupReportId, setLookupReportId] = useState("");
  const [lookupToken, setLookupToken] = useState("");
  const [matches, setMatches] = useState<MatchResult[] | null>(null);
  const [checkingMatches, setCheckingMatches] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [matchError, setMatchError] = useState<string | null>(null);
  const [success, setSuccess] = useState(false);

  useEffect(() => {
    api.getZones().then(setZones).catch(() => setZones([]));
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const res = await api.submitReport({
        type: form.type,
        reporter_chat_id: `web-${Date.now()}`,
        name: form.name || undefined,
        age: form.age ? parseInt(form.age, 10) : undefined,
        gender: form.gender || undefined,
        height_band: form.height_band || undefined,
        language_spoken: form.language_spoken || undefined,
        distinguishing_marks: form.distinguishing_marks || undefined,
        clothing_color: form.clothing_color || undefined,
        clothing_garment: form.clothing_garment || undefined,
        zone_id: form.zone_id || undefined,
        contact_phone: form.type === "lost" && form.contact_phone ? form.contact_phone : undefined,
      });
      setReportId(res.report_id);
      setClaimToken(res.claim_token);
      setLookupReportId(String(res.report_id));
      setLookupToken("");
      setMatches(null);
      setMatchError(null);
      setSuccess(true);
    } catch {
      setError("Failed to submit report. Is the backend running?");
    } finally {
      setSubmitting(false);
    }
  };

  const handleCheckMatches = async (e: React.FormEvent) => {
    e.preventDefault();
    const idNum = Number(lookupReportId.trim());
    const token = lookupToken.trim();
    if (!idNum || !token) {
      setMatchError("Enter both your Report ID and your Claim Token.");
      return;
    }
    setMatchError(null);
    setCheckingMatches(true);
    try {
      const m = await api.getMatches(idNum, token);
      setMatches(m);
    } catch {
      setMatches(null);
      setMatchError("Could not verify this Report ID and Claim Token. Please check your saved code.");
    } finally {
      setCheckingMatches(false);
    }
  };

  const handleReset = () => {
    setForm(DEFAULT_FORM);
    setTab("lost");
    setReportId(null);
    setClaimToken(null);
    setLookupReportId("");
    setLookupToken("");
    setMatches(null);
    setError(null);
    setMatchError(null);
    setSuccess(false);
  };

  const matchLookupSection = (
    <div className="lf-matches">
      <h2>Check Potential Matches</h2>
      <p className="lf-form__hint">
        Enter your Report ID and Claim Token to view possible matches. Nothing auto-resolves; help-point staff verify matches in person.
      </p>
      <form className="lf-form__grid" onSubmit={handleCheckMatches}>
        <div className="lf-form__field">
          <label htmlFor="lf-lookup-id">Report ID</label>
          <input
            id="lf-lookup-id"
            type="number"
            min={1}
            placeholder="e.g. 1"
            value={lookupReportId}
            onChange={(e) => setLookupReportId(e.target.value)}
            required
          />
        </div>
        <div className="lf-form__field">
          <label htmlFor="lf-lookup-token">Claim Token</label>
          <input
            id="lf-lookup-token"
            type="text"
            placeholder="Enter your 10-character code"
            value={lookupToken}
            onChange={(e) => setLookupToken(e.target.value)}
            required
          />
        </div>
        <div className="lf-form__field lf-form__field--full">
          <button
            id="lf-check-matches-btn"
            type="submit"
            className="btn btn--primary"
            disabled={checkingMatches}
          >
            {checkingMatches ? "Checking…" : "Check Matches"}
          </button>
        </div>
      </form>

      {matchError && <div className="lf-form__error" role="alert">{matchError}</div>}

      {matches !== null && (
        matches.length === 0 ? (
          <p className="lf-matches__empty">No close matches yet.</p>
        ) : (
          <ul className="lf-matches__list">
            {matches.map((m) => (
              <li key={m.found_report_id} className="lf-match-card">
                <div className="lf-match-card__score">
                  <span className="lf-match-card__score-val">
                    {(m.score * 100).toFixed(0)}%
                  </span>
                  <span className="lf-match-card__score-label">match</span>
                </div>
                <dl className="lf-match-card__details">
                  {m.name && <><dt>Name</dt><dd>{m.name}</dd></>}
                  {m.age != null && <><dt>Age</dt><dd>{m.age}</dd></>}
                  {m.gender && <><dt>Gender</dt><dd>{m.gender}</dd></>}
                  {m.height_band && <><dt>Height Band</dt><dd>{m.height_band}</dd></>}
                  {m.language_spoken && <><dt>Language</dt><dd>{m.language_spoken}</dd></>}
                  {m.clothing_color && <><dt>Color</dt><dd>{m.clothing_color}</dd></>}
                  {m.clothing_garment && <><dt>Garment</dt><dd>{m.clothing_garment}</dd></>}
                  {m.distinguishing_marks && <><dt>Marks</dt><dd>{m.distinguishing_marks}</dd></>}
                  {m.zone_id && <><dt>Found in</dt><dd>{zones.find((zone) => zone.id === m.zone_id)?.name ?? m.zone_id}</dd></>}
                  <dt>Reported</dt>
                  <dd>{new Date(m.reported_at).toLocaleString()}</dd>
                </dl>
                <div className="lf-match-card__breakdown">
                  {Object.entries(m.score_breakdown).map(([k, v]) => (
                    <span key={k} className="score-chip">
                      {k}: {(v * 100).toFixed(0)}%
                    </span>
                  ))}
                </div>
                <p className="lf-notification-note" role="status">
                  Possible match. Visit the nearest help point with ID to verify.
                </p>
              </li>
            ))}
          </ul>
        )
      )}
    </div>
  );

  return (
    <div className="lost-found">
      <div className="lost-found__header">
        <div>
          <h1 className="page-title">Lost &amp; Found</h1>
          <p className="page-subtitle">Report a missing person or a found wanderer</p>
        </div>
        <SimBadge />
      </div>

      {!success ? (
        <div className="lf-form">
          <div className="lf-form__type-tabs">
            {(["lost", "found", "lookup"] as const).map((t) => (
              <button
                key={t}
                type="button"
                id={`lf-type-${t}`}
                className={`lf-form__type-tab ${tab === t ? "lf-form__type-tab--active" : ""}`}
                onClick={() => {
                  setTab(t);
                  if (t === "lost" || t === "found") {
                    setForm({ ...form, type: t });
                  }
                }}
              >
                {t === "lost"
                  ? "Report Lost Person"
                  : t === "found"
                  ? "Report Found Person"
                  : "Check Matches"}
              </button>
            ))}
          </div>

          {tab === "lookup" ? (
            matchLookupSection
          ) : (
            <form onSubmit={handleSubmit} id="lf-form">
              <div className="lf-form__grid">
                <div className="lf-form__field">
                  <label htmlFor="lf-name">Name (if known)</label>
                  <input
                    id="lf-name"
                    type="text"
                    placeholder="e.g. Ramesh Kumar"
                    value={form.name}
                    onChange={(e) => setForm({ ...form, name: e.target.value })}
                  />
                </div>

                <div className="lf-form__field">
                  <label htmlFor="lf-age">Age (approx.)</label>
                  <input
                    id="lf-age"
                    type="number"
                    min={0}
                    max={120}
                    placeholder="e.g. 45"
                    value={form.age}
                    onChange={(e) => setForm({ ...form, age: e.target.value })}
                  />
                </div>

                <div className="lf-form__field">
                  <label htmlFor="lf-gender">Gender</label>
                  <select
                    id="lf-gender"
                    value={form.gender}
                    onChange={(e) =>
                      setForm({ ...form, gender: e.target.value as FormState["gender"] })
                    }
                  >
                    <option value="">Select gender</option>
                    <option value="male">Male</option>
                    <option value="female">Female</option>
                    <option value="other">Other</option>
                    <option value="unknown">Unknown</option>
                  </select>
                </div>

                <div className="lf-form__field">
                  <label htmlFor="lf-height">Height Band</label>
                  <select
                    id="lf-height"
                    value={form.height_band}
                    onChange={(e) =>
                      setForm({ ...form, height_band: e.target.value as FormState["height_band"] })
                    }
                  >
                    <option value="">Select height band</option>
                    <option value="child_small">Small Child</option>
                    <option value="child">Child</option>
                    <option value="teen">Teen</option>
                    <option value="adult">Adult</option>
                  </select>
                </div>

                <div className="lf-form__field">
                  <label htmlFor="lf-language">Language Spoken</label>
                  <input
                    id="lf-language"
                    type="text"
                    maxLength={60}
                    placeholder="e.g. Hindi, Bengali"
                    value={form.language_spoken}
                    onChange={(e) => setForm({ ...form, language_spoken: e.target.value })}
                  />
                </div>

                <div className="lf-form__field">
                  <label htmlFor="lf-marks">Distinguishing Marks</label>
                  <input
                    id="lf-marks"
                    type="text"
                    maxLength={120}
                    placeholder="e.g. scar on left cheek, spectacles"
                    value={form.distinguishing_marks}
                    onChange={(e) => setForm({ ...form, distinguishing_marks: e.target.value })}
                  />
                </div>

                <div className="lf-form__field">
                  <label htmlFor="lf-color">Clothing Color</label>
                  <input
                    id="lf-color"
                    type="text"
                    placeholder="e.g. saffron, white, blue"
                    value={form.clothing_color}
                    onChange={(e) => setForm({ ...form, clothing_color: e.target.value })}
                  />
                </div>

                <div className="lf-form__field">
                  <label htmlFor="lf-garment">Garment Type</label>
                  <input
                    id="lf-garment"
                    type="text"
                    placeholder="e.g. dhoti, kurta, saree"
                    value={form.clothing_garment}
                    onChange={(e) => setForm({ ...form, clothing_garment: e.target.value })}
                  />
                </div>

                {form.type === "lost" && (
                  <div className="lf-form__field lf-form__field--full">
                    <label htmlFor="lf-phone">Contact Phone (optional, operators only)</label>
                    <input
                      id="lf-phone"
                      type="tel"
                      placeholder="e.g. 9876543210"
                      value={form.contact_phone}
                      onChange={(e) => setForm({ ...form, contact_phone: e.target.value })}
                    />
                    <span className="lf-form__hint">
                      Optional. Visible only to authorized help-point operators, never shown on public pages.
                    </span>
                  </div>
                )}

                <div className="lf-form__field lf-form__field--full">
                  <label htmlFor="lf-zone">Last Seen Zone</label>
                  <select
                    id="lf-zone"
                    value={form.zone_id}
                    onChange={(e) => setForm({ ...form, zone_id: e.target.value })}
                  >
                    <option value="">Select zone</option>
                    {zones.map((z) => (
                      <option key={z.id} value={z.id}>{z.name}</option>
                    ))}
                  </select>
                </div>
              </div>

              {error && <div className="lf-form__error">{error}</div>}

              <p className="lf-notification-note">
                Telegram notices are opt-in. Start the bot, send /subscribe, then reply YES to receive generic lost-and-found updates. Names and clothing details are never sent in alerts.
              </p>

              <button
                id="lf-submit-btn"
                type="submit"
                className="btn btn--primary"
                disabled={submitting}
              >
                {submitting ? "Submitting…" : "Submit Report"}
              </button>
            </form>
          )}
        </div>
      ) : (
        <div className="lf-result">
          <div className="lf-result__success">
            Report #{reportId} submitted successfully
          </div>

          {form.type === "lost" && claimToken && (
            <div className="lf-notification-note" role="status">
              <strong>Save this code:</strong> <code>{claimToken}</code>
              <div>
                Your Report ID is <strong>#{reportId}</strong>. You will need both this Report ID and Claim Token to view potential matches. This code is shown only once.
              </div>
            </div>
          )}

          {form.type === "lost" && matchLookupSection}

          <button id="lf-new-report-btn" className="btn btn--secondary" onClick={handleReset}>
            + New Report
          </button>
        </div>
      )}
    </div>
  );
}
