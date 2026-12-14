/**
 * Operator Console (/operator):
 * Authenticated via X-Operator-Key stored in sessionStorage.
 * Polls every 5s for:
 *   (a) incident queue with exact location, nearest facility, Acknowledge / Resolve / Cancel
 *   (b) match candidates with Confirm / Reject
 *   (c) simulator scenario selector and reset
 */
import { useCallback, useEffect, useState } from "react";
import {
  api,
  ApiError,
  type MatchCandidate,
  type OperatorIncident,
} from "../api/client";
import { SimBadge } from "../components/SimBadge";

const KEY_STORAGE = "kumbh_operator_key";
const REJECTED_STORAGE = "kumbh_rejected_candidates";

const SCENARIOS = [
  { id: "calm", label: "Calm (Default)" },
  { id: "peak_snan_morning", label: "Peak Snan: Morning" },
  { id: "evening_aarti", label: "Evening Aarti Rush" },
  { id: "stampede_risk", label: "Stampede Risk (Stress Test)" },
];

function loadRejectedIds(): number[] {
  try {
    const raw = sessionStorage.getItem(REJECTED_STORAGE);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.filter((x) => typeof x === "number") : [];
  } catch {
    return [];
  }
}

export function Operator() {
  const [operatorKey, setOperatorKey] = useState<string>(
    () => sessionStorage.getItem(KEY_STORAGE) ?? ""
  );
  const [keyInput, setKeyInput] = useState("");
  const [authError, setAuthError] = useState<string | null>(null);
  const [verifying, setVerifying] = useState(false);

  const [incidents, setIncidents] = useState<OperatorIncident[]>([]);
  const [candidates, setCandidates] = useState<MatchCandidate[]>([]);
  const [facilityNames, setFacilityNames] = useState<Record<string, string>>({});
  const [zoneNames, setZoneNames] = useState<Record<string, string>>({});
  const [rejectedIds, setRejectedIds] = useState<number[]>(loadRejectedIds);

  const [scenario, setScenario] = useState("calm");
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionStatus, setActionStatus] = useState<string | null>(null);
  const [lastUpdated, setLastUpdated] = useState<string | null>(null);

  const fetchAll = useCallback(async (key: string) => {
    if (!key) return;
    try {
      const [incData, candData, facData, zoneData] = await Promise.all([
        api.getIncidents(key),
        api.getMatchCandidates(key),
        api.getFacilities().catch(() => []),
        api.getZones().catch(() => []),
      ]);
      setIncidents(incData);
      setCandidates(candData);
      const facMap: Record<string, string> = {};
      facData.forEach((f) => {
        facMap[f.id] = `${f.name} (${f.type})`;
      });
      setFacilityNames(facMap);
      const zMap: Record<string, string> = {};
      zoneData.forEach((z) => {
        zMap[z.id] = z.name;
      });
      setZoneNames(zMap);
      setAuthError(null);
      setLastUpdated(new Date().toLocaleTimeString());
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        sessionStorage.removeItem(KEY_STORAGE);
        setOperatorKey("");
        setAuthError("Invalid operator key.");
      } else if (err instanceof ApiError && err.status === 503) {
        sessionStorage.removeItem(KEY_STORAGE);
        setOperatorKey("");
        setAuthError("OPERATOR_API_KEY is not configured on the backend.");
      } else {
        setActionError("Could not refresh operator queues.");
      }
    }
  }, []);

  useEffect(() => {
    if (!operatorKey) return;
    const initTimer = setTimeout(() => {
      void fetchAll(operatorKey);
    }, 0);
    const interval = setInterval(() => {
      void fetchAll(operatorKey);
    }, 5000);
    return () => {
      clearTimeout(initTimer);
      clearInterval(interval);
    };
  }, [operatorKey, fetchAll]);

  const handleUnlock = async (e: React.FormEvent) => {
    e.preventDefault();
    const candidate = keyInput.trim();
    if (!candidate) return;
    setVerifying(true);
    setAuthError(null);
    try {
      await api.getIncidents(candidate);
      sessionStorage.setItem(KEY_STORAGE, candidate);
      setOperatorKey(candidate);
      setKeyInput("");
    } catch (err) {
      if (err instanceof ApiError && err.status === 401) {
        setAuthError("Invalid operator key.");
      } else if (err instanceof ApiError && err.status === 503) {
        setAuthError("OPERATOR_API_KEY is not configured on the backend.");
      } else {
        setAuthError("Could not reach the backend.");
      }
    } finally {
      setVerifying(false);
    }
  };

  const handleSignOut = () => {
    sessionStorage.removeItem(KEY_STORAGE);
    setOperatorKey("");
    setIncidents([]);
    setCandidates([]);
    setAuthError(null);
  };

  const handleIncidentStatus = async (
    incidentId: number,
    status: "acknowledged" | "resolved" | "cancelled"
  ) => {
    setActionError(null);
    setActionStatus(null);
    try {
      await api.updateIncidentStatus(incidentId, status, operatorKey);
      setActionStatus(`Incident #${incidentId} marked ${status}.`);
      await fetchAll(operatorKey);
    } catch {
      setActionError(`Failed to update incident #${incidentId}.`);
    }
  };

  const handleConfirmCandidate = async (c: MatchCandidate) => {
    setActionError(null);
    setActionStatus(null);
    try {
      await api.confirmMatch(c.found_id, c.lost_id, operatorKey, "Verified via operator console");
      setActionStatus(`Confirmed match: Lost #${c.lost_id} & Found #${c.found_id}.`);
      await fetchAll(operatorKey);
    } catch {
      setActionError(`Failed to confirm match #${c.id}.`);
    }
  };

  const handleRejectCandidate = (candidateId: number) => {
    setRejectedIds((prev) => {
      const next = prev.includes(candidateId) ? prev : [...prev, candidateId];
      sessionStorage.setItem(REJECTED_STORAGE, JSON.stringify(next));
      return next;
    });
    setActionStatus(`Rejected candidate #${candidateId}.`);
  };

  const handleScenarioChange = async (nextScenario: string) => {
    setActionError(null);
    setActionStatus(null);
    try {
      await api.setScenario(nextScenario, operatorKey);
      setScenario(nextScenario);
      setActionStatus(`Scenario switched to ${nextScenario}.`);
    } catch {
      setActionError("Failed to change scenario.");
    }
  };

  const handleReset = async () => {
    setActionError(null);
    setActionStatus(null);
    try {
      await api.resetSim(operatorKey);
      setScenario("calm");
      setActionStatus("Simulator reset to calm baseline.");
    } catch {
      setActionError("Failed to reset simulator.");
    }
  };

  if (!operatorKey) {
    return (
      <div className="lost-found">
        <div className="lost-found__header">
          <div>
            <h1 className="page-title">Operator Console</h1>
            <p className="page-subtitle">Enter the operator key to view incident coordinates, match candidates, and simulator controls</p>
          </div>
          <SimBadge />
        </div>

        <div className="lf-form" style={{ maxWidth: "460px" }}>
          <form onSubmit={handleUnlock}>
            <div className="lf-form__field">
              <label htmlFor="op-key-input">Operator Key (X-Operator-Key)</label>
              <input
                id="op-key-input"
                type="password"
                value={keyInput}
                onChange={(e) => setKeyInput(e.target.value)}
                placeholder="Enter operator API key"
                required
              />
            </div>
            {authError && (
              <div className="lf-form__error" role="alert" style={{ marginTop: "0.75rem" }}>
                {authError}
              </div>
            )}
            <button
              id="op-unlock-btn"
              type="submit"
              className="btn btn--primary"
              disabled={verifying || !keyInput.trim()}
              style={{ marginTop: "1rem" }}
            >
              {verifying ? "Verifying…" : "Unlock Operator Console"}
            </button>
          </form>
        </div>
      </div>
    );
  }

  return (
    <div className="lost-found">
      <div className="lost-found__header">
        <div>
          <h1 className="page-title">Operator Console</h1>
          <p className="page-subtitle">
            Polling every 5 s{lastUpdated ? ` · Last updated ${lastUpdated}` : ""}
          </p>
        </div>
        <div style={{ display: "flex", gap: "0.75rem", alignItems: "center" }}>
          <SimBadge />
          <button type="button" className="btn btn--secondary" onClick={handleSignOut}>
            Lock / Clear Key
          </button>
        </div>
      </div>

      {actionError && (
        <div className="lf-form__error" role="alert" style={{ marginBottom: "1rem" }}>
          {actionError}
        </div>
      )}
      {actionStatus && (
        <div className="lf-notification-note" role="status" style={{ marginBottom: "1rem" }}>
          {actionStatus}
        </div>
      )}

      {/* (c) Scenario selector & reset */}
      <section className="lf-form" style={{ marginBottom: "1.5rem" }} aria-label="Simulator controls">
        <h2>Simulator Control</h2>
        <div style={{ display: "flex", gap: "0.75rem", flexWrap: "wrap", alignItems: "center", marginTop: "0.5rem" }}>
          <label htmlFor="op-scenario-select">Scenario</label>
          <select
            id="op-scenario-select"
            value={scenario}
            onChange={(e) => void handleScenarioChange(e.target.value)}
          >
            {SCENARIOS.map((s) => (
              <option key={s.id} value={s.id}>
                {s.label}
              </option>
            ))}
          </select>
          <button
            id="op-reset-sim-btn"
            type="button"
            className="btn btn--secondary"
            onClick={() => void handleReset()}
          >
            Reset Simulator
          </button>
        </div>
      </section>

      {/* (a) Incident Queue */}
      <section className="lf-form" style={{ marginBottom: "1.5rem" }} aria-label="Incident queue">
        <h2>SOS Incident Queue ({incidents.length})</h2>
        {incidents.length === 0 ? (
          <p className="lf-matches__empty">No SOS incidents recorded yet.</p>
        ) : (
          <ul className="lf-matches__list">
            {incidents.map((inc) => (
              <li key={inc.id} className="lf-match-card">
                <div className="lf-match-card__score">
                  <span className="lf-match-card__score-val">#{inc.id}</span>
                  <span className="lf-match-card__score-label">{inc.status}</span>
                </div>
                <dl className="lf-match-card__details">
                  <dt>Chat Ref</dt>
                  <dd>{inc.chat_ref}</dd>
                  <dt>Exact Location</dt>
                  <dd>
                    {inc.lat != null && inc.lon != null
                      ? `${inc.lat.toFixed(5)}, ${inc.lon.toFixed(5)}`
                      : "Not provided"}
                  </dd>
                  <dt>Nearest Facility</dt>
                  <dd>
                    {inc.nearest_facility_id
                      ? facilityNames[inc.nearest_facility_id] ?? inc.nearest_facility_id
                      : "None available (advise 112/108)"}
                  </dd>
                  <dt>Created</dt>
                  <dd>{new Date(inc.created_at).toLocaleString()}</dd>
                </dl>
                <div style={{ display: "flex", gap: "0.5rem", marginTop: "0.75rem", flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="btn btn--secondary"
                    disabled={inc.status !== "open"}
                    onClick={() => void handleIncidentStatus(inc.id, "acknowledged")}
                  >
                    Acknowledge
                  </button>
                  <button
                    type="button"
                    className="btn btn--primary"
                    disabled={inc.status === "resolved" || inc.status === "cancelled"}
                    onClick={() => void handleIncidentStatus(inc.id, "resolved")}
                  >
                    Resolve
                  </button>
                  <button
                    type="button"
                    className="btn btn--secondary"
                    disabled={inc.status === "resolved" || inc.status === "cancelled"}
                    onClick={() => void handleIncidentStatus(inc.id, "cancelled")}
                  >
                    Cancel
                  </button>
                </div>
              </li>
            ))}
          </ul>
        )}
      </section>

      {/* (b) Match Candidates */}
      <section className="lf-form" aria-label="Match candidates">
        <h2>Lost &amp; Found Match Candidates ({candidates.length})</h2>
        {candidates.length === 0 ? (
          <p className="lf-matches__empty">No close matches yet.</p>
        ) : (
          <ul className="lf-matches__list">
            {candidates.map((c) => {
              const effectiveStatus =
                c.status === "pending" && rejectedIds.includes(c.id) ? "rejected" : c.status;
              return (
                <li key={c.id} className="lf-match-card">
                  <div className="lf-match-card__score">
                    <span className="lf-match-card__score-val">
                      {(c.score * 100).toFixed(0)}%
                    </span>
                    <span className="lf-match-card__score-label">{effectiveStatus}</span>
                  </div>
                  <dl className="lf-match-card__details">
                    <dt>Lost Report</dt>
                    <dd>
                      #{c.lost_id} ({c.lost_name ?? "Unnamed"}) ·{" "}
                      {c.lost_zone_id ? zoneNames[c.lost_zone_id] ?? c.lost_zone_id : "-"}
                    </dd>
                    <dt>Found Report</dt>
                    <dd>
                      #{c.found_id} ({c.found_name ?? "Unnamed"}) ·{" "}
                      {c.found_zone_id ? zoneNames[c.found_zone_id] ?? c.found_zone_id : "-"}
                    </dd>
                    <dt>Created</dt>
                    <dd>{new Date(c.created_at).toLocaleString()}</dd>
                  </dl>
                  <div style={{ display: "flex", gap: "0.5rem", marginTop: "0.75rem" }}>
                    <button
                      type="button"
                      className="btn btn--primary"
                      disabled={effectiveStatus !== "pending"}
                      onClick={() => void handleConfirmCandidate(c)}
                    >
                      Confirm
                    </button>
                    <button
                      type="button"
                      className="btn btn--secondary"
                      disabled={effectiveStatus !== "pending"}
                      onClick={() => handleRejectCandidate(c.id)}
                    >
                      Reject
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </div>
  );
}
