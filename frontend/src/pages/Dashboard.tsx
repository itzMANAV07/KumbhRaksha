/**
 * Dashboard for the KumbhRaksha simulated crowd-safety prototype.
 * Features:
 * - Hero reveal animation
 * - Social proof compliance & authority benchmarks
 * - Bento Grid architecture (Map, Divert Radar, Event Stream, Telegram Bot, Lost & Found)
 * - Single-line horizontal process stepper (01 Sense -> 02 Predict -> 03 Divert -> 04 Dispatch -> 05 Reunite)
 * - Interactive Cursor Demo Tour
 * - One Primary Action per screen (dynamic high-contrast CTA)
 * - Skeleton state preview
 * - Ink & greys aesthetic with single saffron accent
 * - Slide-in Zone Inspector & Rise-for-task cards
 */
import { useCallback, useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ZoneMap, type Incident } from "../components/ZoneMap";
import { AlertFeed, type Alert } from "../components/AlertFeed";
import { ScenarioSelector } from "../components/ScenarioSelector";
import { HeroSection } from "../components/HeroSection";
import { ProcessStepper } from "../components/ProcessStepper";
import { SkeletonLayout } from "../components/SkeletonLayout";
import { useSSE, type SSEEvent } from "../hooks/useSSE";
import { api, type ZoneResponse } from "../api/client";

interface ZoneRuntimeState {
  count: number;
  density: number;
  level: string;
  forecast_minutes: number | null;
  divert_to: string | null;
  data_source?: "sim" | "live";
}

const ZONE_NAMES: Record<string, string> = {};

export function Dashboard() {
  const navigate = useNavigate();
  const [zones, setZones] = useState<ZoneResponse[]>([]);
  const [runtimeState, setRuntimeState] = useState<Record<string, ZoneRuntimeState>>({});
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [incidents] = useState<Incident[]>([]);
  const [incidentTotal, setIncidentTotal] = useState(0);
  const [demoMode, setDemoMode] = useState(false);
  const [nowMs, setNowMs] = useState(() => Date.now());
  const [mountTime] = useState(() => Date.now());
  const [selectedZoneId, setSelectedZoneId] = useState<string | null>(null);
  const [userZoneId, setUserZoneId] = useState<string | null>(null);
  const [locating, setLocating] = useState(false);
  const [locationNotice, setLocationNotice] = useState<string | null>(null);
  const [scenario, setScenario] = useState("calm");
  const [alertCount, setAlertCount] = useState(0);
  const [activeStep, setActiveStep] = useState<string>("predict");
  const [isLoading, setIsLoading] = useState<boolean>(true);

  // Load backend config (demo_mode) and zone geometry
  useEffect(() => {
    api.getConfig()
      .then((cfg) => setDemoMode(Boolean(cfg.demo_mode)))
      .catch(() => setDemoMode(false));

    api.getZones()
      .then((data) => {
        setZones(data);
        data.forEach((z) => {
          ZONE_NAMES[z.id] = z.name;
        });
        setTimeout(() => setIsLoading(false), 300);
      })
      .catch((err) => {
        console.error(err);
        setIsLoading(false);
      });
  }, []);

  // Poll public zone-level incident summary every 10 s (no coordinates exposed)
  useEffect(() => {
    const fetchSummary = () => {
      api
        .getIncidentsSummary()
        .then((summary) => {
          setIncidentTotal(summary.total ?? 0);
        })
        .catch(() => {});
    };
    fetchSummary();
    const interval = setInterval(fetchSummary, 10_000);
    return () => clearInterval(interval);
  }, []);

  // Track elapsed time for 15 s STALE DATA banner
  useEffect(() => {
    const timer = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(timer);
  }, []);

  const handleSSEMessage = useCallback((event: SSEEvent) => {
    if (event.type === "init" || event.type === "tick") {
      const currentScenario = (event as SSEEvent & { scenario?: string }).scenario;
      if (currentScenario) setScenario(currentScenario);
      const zonesList = event.zones as Array<{
        zone_id: string;
        count: number;
        density: number;
        level: string;
        forecast_minutes: number | null;
        divert_to: string | null;
        data_source?: "sim" | "live";
      }>;

      if (event.type === "tick") {
        const highestDensity = Math.max(0, ...zonesList.map((zone) => zone.density));
        const scenarioName = currentScenario;
        setActiveStep(scenarioName === "calm" ? "sense" : highestDensity >= 2.5 ? "divert" : "predict");
      }

      setRuntimeState((prev) => {
        const next = { ...prev };
        const newAlerts: Alert[] = [];

        zonesList.forEach((z) => {
          const prevLevel = prev[z.zone_id]?.level;
          next[z.zone_id] = {
            count: z.count,
            density: z.density,
            level: z.level,
            forecast_minutes: z.forecast_minutes,
            divert_to: z.divert_to,
            data_source: z.data_source,
          };

          if (
            event.type === "tick" &&
            prevLevel !== z.level &&
            (z.level === "orange" || z.level === "red")
          ) {
            setAlertCount((c) => c + 1);
            newAlerts.push({
              id: `${z.zone_id}-${Date.now()}`,
              zone_id: z.zone_id,
              zone_name: ZONE_NAMES[z.zone_id] ?? z.zone_id,
              level: z.level,
              message:
                z.level === "red"
                  ? `Simulated density reached the critical threshold (${z.density.toFixed(2)} people/m²).`
                  : `Simulated density is elevated (${z.density.toFixed(2)} people/m²).`,
              forecast_minutes: z.forecast_minutes,
              divert_to: z.divert_to,
              timestamp: Date.now(),
            });
          }
        });

        if (newAlerts.length > 0) {
          setAlerts((p) => [...newAlerts, ...p].slice(0, 50));
        }

        return next;
      });
    } else if (event.type === "incident") {
      const inc = event.incident as {
        id: number;
        zone_id?: string | null;
        status: string;
        created_at: string;
      };
      const zoneLabel = inc.zone_id ? (ZONE_NAMES[inc.zone_id] ?? inc.zone_id) : "Zone not matched";
      setIncidentTotal((t) => t + 1);
      setAlertCount((c) => c + 1);
      setAlerts((prev) => [
        {
          id: `sos-${inc.id}-${Date.now()}`,
          zone_id: inc.zone_id ?? "sos",
          zone_name: `SOS · ${zoneLabel}`,
          level: "red",
          message: `Demo incident #${inc.id} recorded (${inc.status}).`,
          forecast_minutes: null,
          divert_to: null,
          timestamp: Date.now(),
        },
        ...prev,
      ].slice(0, 50));
    } else if (event.type === "reset") {
      setRuntimeState({});
      setAlerts([]);
      setAlertCount(0);
    }
  }, []);

  const { connected, lastEventAt } = useSSE(handleSSEMessage);
  const isStale = nowMs - (lastEventAt ?? mountTime) > 15_000;

  // Merge runtime state into zone objects
  const zonesWithState: ZoneResponse[] = zones.map((z) => ({
    ...z,
    ...(runtimeState[z.id] ?? {}),
  }));

  // Identify highest risk zone
  const highestRiskZone = zonesWithState.reduce<ZoneResponse | null>((worst, cur) => {
    if (!worst) return cur;
    return (cur.density ?? 0) > (worst.density ?? 0) ? cur : worst;
  }, null);

  const selectedZone = selectedZoneId
    ? zonesWithState.find((z) => z.id === selectedZoneId) ?? null
    : null;

  const userZone = userZoneId
    ? zonesWithState.find((z) => z.id === userZoneId) ?? null
    : null;

  const handleUseMyLocation = () => {
    if (!("geolocation" in navigator)) {
      setLocationNotice("Browser geolocation is unavailable.");
      return;
    }
    setLocating(true);
    setLocationNotice(null);
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        try {
          const zone = await api.getZoneAt(pos.coords.latitude, pos.coords.longitude);
          setUserZoneId(zone.id);
          setSelectedZoneId(zone.id);
          const divertName = zone.divert_to
            ? ZONE_NAMES[zone.divert_to] ?? zone.divert_to
            : null;
          setLocationNotice(
            divertName
              ? `You are in ${zone.name}. Divert to: ${divertName}.`
              : `You are in ${zone.name}. No diversion active.`
          );
        } catch {
          setUserZoneId(null);
          setLocationNotice("Your location is outside the 6 simulated Mela zones.");
        } finally {
          setLocating(false);
        }
      },
      () => {
        setLocating(false);
        setLocationNotice("Could not access browser location.");
      },
      { enableHighAccuracy: true, timeout: 8000 }
    );
  };

  const totalCrowd = zonesWithState.reduce((acc, z) => acc + (z.count ?? 0), 0);

  // Calculate dynamic primary action per screen
  const isSurge = Boolean(
    scenario === "peak_snan_morning" ||
    scenario === "stampede_risk" ||
    (highestRiskZone && (highestRiskZone.level === "orange" || highestRiskZone.level === "red"))
  );

  let primaryActionLabel = demoMode
    ? "Run Peak Snan Surge Simulation"
    : "Open Safety Chat Assistant";
  if (selectedZone && selectedZone.divert_to) {
    primaryActionLabel = `Execute Corridor Divert: Avoid ${selectedZone.name}`;
  } else if (highestRiskZone && (highestRiskZone.level === "orange" || highestRiskZone.level === "red")) {
    primaryActionLabel = `Inspect Danger Zone: ${highestRiskZone.name}`;
  } else if (isSurge) {
    primaryActionLabel = `Monitor Influx: ${highestRiskZone?.name ?? "Haridwar Perimeter"}`;
  }

  const handlePrimaryAction = () => {
    if (selectedZone && selectedZone.divert_to) {
      setSelectedZoneId(selectedZone.divert_to);
      setActiveStep("divert");
    } else if (highestRiskZone && (highestRiskZone.level === "orange" || highestRiskZone.level === "red")) {
      setSelectedZoneId(highestRiskZone.id);
      setActiveStep("predict");
    } else if (isSurge) {
      if (highestRiskZone) setSelectedZoneId(highestRiskZone.id);
      setActiveStep("predict");
    } else if (demoMode) {
      api.setScenario("peak_snan_morning").then(() => setScenario("peak_snan_morning"));
      setActiveStep("predict");
    } else {
      navigate("/chat");
    }
  };

  const handleStepClick = (stepId: string) => {
    setActiveStep(stepId);
    if (stepId === "dispatch") {
      navigate("/operator");
    } else if (stepId === "reunite") {
      navigate("/lost-found");
    } else if (stepId === "sense" && zonesWithState.length > 0) {
      setSelectedZoneId(null);
    } else if (stepId === "predict" && highestRiskZone) {
      setSelectedZoneId(highestRiskZone.id);
    } else if (stepId === "divert" && highestRiskZone?.divert_to) {
      setSelectedZoneId(highestRiskZone.divert_to);
    }
  };

  return (
    <div className="dashboard-page">
      {/* 1. HERO REVEAL & SOCIAL PROOF : Full width, no padding */}
      <HeroSection
        primaryActionLabel={primaryActionLabel}
        onPrimaryAction={handlePrimaryAction}
        isSimulating={isSurge}
        totalCrowd={totalCrowd}
        criticalZoneName={
          highestRiskZone && (highestRiskZone.level === "red" || highestRiskZone.level === "orange")
            ? highestRiskZone.name
            : null
        }
      />

      <div className="dashboard-root">
      {/* 2. ONE-LINE STEP BY STEP PROCESS PIPELINE */}
      <section className="stepper-section-wrap">
        <ProcessStepper activeStep={activeStep} onStepClick={handleStepClick} />
      </section>

      {/* 3. SCENARIO RADAR CONTROLS */}
      <div className="dashboard-control-strip">
        <div className="control-strip-left">
          {demoMode && (
            <>
              <span className="control-label">SIMULATION SCENARIO:</span>
              <ScenarioSelector current={scenario} onChange={(nextScenario) => {
                setScenario(nextScenario);
                setActiveStep(nextScenario === "calm" ? "sense" : "predict");
              }} />
            </>
          )}
          <button
            type="button"
            className="btn btn--secondary"
            onClick={handleUseMyLocation}
            disabled={locating}
          >
            {locating ? "Locating…" : "Use my location"}
          </button>
          {userZone ? (
            <span className="legend-chip" role="status">
              Your zone: {userZone.name}
              {userZone.data_source === "live" ? " · live" : ""}
              {userZone.divert_to
                ? ` · Divert: ${ZONE_NAMES[userZone.divert_to] ?? userZone.divert_to}`
                : " · Safe"}
            </span>
          ) : (
            locationNotice && (
              <span className="legend-chip" role="status">
                {locationNotice}
              </span>
            )
          )}
        </div>

        <div className="control-strip-right">
          <div className="density-legend-bar">
            <span className="legend-title">RISK INDEX:</span>
            <span className="legend-chip legend-chip--green">NORMAL &lt;1.0</span>
            <span className="legend-chip legend-chip--yellow">ELEVATED 1.0-2.5</span>
            <span className="legend-chip legend-chip--orange">HIGH RISK 2.5-4.0</span>
            <span className="legend-chip legend-chip--red">CRITICAL &ge;4.0</span>
          </div>

          <div
            className={`connection-dot ${connected ? "connection-dot--on" : "connection-dot--off"}`}
            title={connected ? "Streaming Live SSE Events" : "Connecting..."}
          >
            {connected ? "● LIVE 5s STREAM" : "○ RECONNECTING"}
          </div>
        </div>
      </div>

      {isStale && (
        <div className="lf-form__error" role="alert" style={{ marginBottom: "1rem" }}>
          <strong>STALE DATA:</strong> No telemetry update received in the last 15 seconds.
        </div>
      )}

      {/* 4. SKELETON / BENTO GRID LAYOUT */}
      {isLoading ? (
        <SkeletonLayout />
      ) : (
        <div className="bento-container">
          {/* Bento Cell 1: Main Leaflet Spatial GIS Radar */}
          <div className="bento-card bento-card--map">
            <div className="bento-card-header">
              <div className="bento-header-left">
                <svg className="bento-radar-icon" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d="m3 6 5.5-2 7 2.5L21 4v14l-5.5 2-7-2.5L3 20z"/><path d="M8.5 4v13.5M15.5 6.5V20"/></svg>
                <div>
                  <h2 className="bento-title">Crowd density by zone</h2>
                  <span className="bento-subtitle">Six sample zones · simulated counts</span>
                </div>
              </div>
              <div className="bento-header-badges">
                {zonesWithState
                  .filter((z) => z.data_source === "live")
                  .map((z) => (
                    <span key={z.id} className="legend-chip legend-chip--green" title="Live telemetry active">
                      {z.name}: live
                    </span>
                  ))}
                {incidentTotal > 0 && (
                  <span className="sos-beacon-badge">
                    {incidentTotal} INCIDENT RECORD{incidentTotal > 1 ? "S" : ""}
                  </span>
                )}
                <span className="bento-live-badge">SIMULATED TELEMETRY</span>
              </div>
            </div>

            <div className="bento-map-canvas">
              <ZoneMap
                zones={zonesWithState}
                incidents={incidents}
                selectedZoneId={selectedZoneId}
                onZoneClick={(id) => setSelectedZoneId(id)}
              />
            </div>
          </div>

          {/* Bento Cell 2: Threat & Divert Radar (Rise for task) */}
          <div className="bento-card bento-card--divert rise-for-task">
            <div className="bento-card-header">
              <div className="bento-header-left">
                <svg className="bento-radar-icon" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d="M12 3 21 20H3z"/><path d="M12 9v4M12 17h.01"/></svg>
                <div>
                  <h3 className="bento-title">Risk summary</h3>
                  <span className="bento-subtitle">Short-horizon threshold estimate</span>
                </div>
              </div>
              <span className={`bento-risk-pill bento-risk-pill--${highestRiskZone?.level ?? "green"}`}>
                {(highestRiskZone?.level ?? "GREEN").toUpperCase()}
              </span>
            </div>

            <div className="divert-body">
              {highestRiskZone ? (
                <>
                  <div className="threat-stat-row">
                    <div className="threat-stat">
                      <span className="threat-stat-label">MAX CONCENTRATION</span>
                      <span className="threat-stat-val">
                        {highestRiskZone.name}
                        {highestRiskZone.data_source === "live" && (
                          <span className="legend-chip legend-chip--green" style={{ marginLeft: "0.4rem" }}>
                            live
                          </span>
                        )}
                      </span>
                    </div>
                    <div className="threat-stat">
                      <span className="threat-stat-label">CURRENT DENSITY</span>
                      <span className="threat-stat-val threat-stat-val--accent">
                        {highestRiskZone.density?.toFixed(2) ?? "0.10"} p/m²
                      </span>
                    </div>
                  </div>

                  {highestRiskZone.forecast_minutes != null ? (
                    <div className="forecast-banner rise-for-task">
                      <span className="forecast-icon forecast-icon--warn" aria-hidden="true" />
                      <div className="forecast-text">
                        <strong>Estimated critical threshold in about {Math.round(highestRiskZone.forecast_minutes)} sim-min</strong>
                        <span>Linear estimate from simulated counts</span>
                      </div>
                    </div>
                  ) : (
                    <div className="forecast-banner forecast-banner--safe">
                      <span className="forecast-icon forecast-icon--ok" aria-hidden="true" />
                      <div className="forecast-text">
                        <strong>No threshold estimate available</strong>
                        <span>Counts are not currently rising toward the threshold</span>
                      </div>
                    </div>
                  )}

                  <div className="divert-recommendation-card">
                    <span className="divert-lead-label">LOWEST-RISK ADJACENT ZONE:</span>
                    <div className="divert-target-row">
                      <span className="divert-arrow-icon" aria-hidden="true">&#8594;</span>
                      <span className="divert-zone-name">
                        {highestRiskZone.divert_to
                          ? ZONE_NAMES[highestRiskZone.divert_to] ?? highestRiskZone.divert_to
                          : "No adjacent zone below critical risk"}
                      </span>
                      {highestRiskZone.divert_to && (
                        <button
                          className="divert-inspect-btn"
                          onClick={() => setSelectedZoneId(highestRiskZone.divert_to ?? null)}
                          type="button"
                        >
                          View Zone
                        </button>
                      )}
                    </div>
                  </div>
                </>
              ) : (
                <div className="empty-telemetry">Monitoring zone state...</div>
              )}
            </div>
          </div>

          {/* Bento Cell 3: Telegram Live Assistant Dispatch */}
          <div className="bento-card bento-card--telegram rise-for-task">
            <div className="bento-card-header">
              <div className="bento-header-left">
                <svg className="bento-radar-icon" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d="M21 11.5a8.5 8.5 0 0 1-12.6 7.4L3 21l2.1-5.2A8.5 8.5 0 1 1 21 11.5Z"/><path d="M8 12h8M8 9h5"/></svg>
                <div>
                  <h3 className="bento-title">Safety Chat</h3>
                  <span className="bento-subtitle">Chat simulator · seven interface languages</span>
                </div>
              </div>
              <span className="telegram-status-pill">WEB DEMO</span>
            </div>

            <div className="telegram-card-body">
              <p className="telegram-desc">
                Ask about simulated zone density, adjacent-zone suggestions, SOS logging,
                and text-only lost-and-found matching.
              </p>

              <div className="sample-prompts-tray">
                <span className="prompt-pill">"Har Ki Pauri crowd"</span>
                <span className="prompt-pill">"Suggest an adjacent zone"</span>
                <span className="prompt-pill">"help / bachao"</span>
              </div>

              <div className="telegram-action-row">
                <Link to="/chat" className="telegram-open-btn">
                  <span>Open Safety Assistant</span>
                  <span>&#8594;</span>
                </Link>

              </div>
            </div>
          </div>

          {/* Bento Cell 4: Explainable Lost & Found Gateway */}
          <div className="bento-card bento-card--lostfound">
            <div className="bento-card-header">
              <div className="bento-header-left">
                <svg className="bento-radar-icon" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/></svg>
                <div>
                  <h3 className="bento-title">Lost &amp; Found Radar</h3>
                  <span className="bento-subtitle">Text descriptor matching</span>
                </div>
              </div>
              <Link to="/lost-found" className="bento-link-action">
                Report &amp; Match ↗
              </Link>
            </div>

            <div className="lostfound-card-body">
              <div className="scoring-formula-strip">
                <span className="formula-tag">0.30 Clothing</span>
                <span className="formula-tag">0.20 Age</span>
                <span className="formula-tag">0.15 Gender</span>
                <span className="formula-tag">0.15 Zone</span>
                <span className="formula-tag">0.10 Time</span>
                <span className="formula-tag">0.10 Marks/Ht</span>
                <span className="formula-threshold">&ge; 0.6 MATCH</span>
              </div>
              <p className="lostfound-sub-info">
                Matches normalize clothing colours/garments, age bands, gender, zone, time, and
                marks. Use demo data only.
              </p>
              <div className="lostfound-action-bar">
                <Link to="/lost-found" className="lostfound-primary-btn">
                  Launch Lost &amp; Found Portal →
                </Link>
              </div>
            </div>
          </div>

          {/* Bento Cell 5: Live Streaming Alerts Feed (Rise for task) */}
          <div className="bento-card bento-card--alerts rise-for-task">
            <div className="bento-card-header">
              <div className="bento-header-left">
                <svg className="bento-radar-icon" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round"><path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9"/><path d="M10 21h4"/></svg>
                <div>
                  <h3 className="bento-title">Zone and incident updates</h3>
                  <span className="bento-subtitle">Generated from simulated state changes</span>
                </div>
              </div>
              {alertCount > 0 && <span className="alert-count-pill">{alertCount} NEW</span>}
            </div>

            <div className="bento-alerts-body">
              <AlertFeed alerts={alerts} />
            </div>
          </div>
        </div>
      )}

      {/* 5. SLIDE TO DRILL IN: ZONE INSPECTOR DRAWER */}
      <div
        className={`zone-inspector-drawer ${selectedZone ? "zone-inspector-drawer--open" : ""}`}
        role="dialog"
        aria-label="Zone Inspector Drawer"
      >
        {selectedZone && (
          <div className="zone-inspector-inner">
            <div className="drawer-header">
              <div>
                <span className="drawer-pretitle">SPATIAL SECTOR DETAIL</span>
                <h2 className="drawer-title">
                  {selectedZone.name}
                  {selectedZone.data_source === "live" && (
                    <span className="legend-chip legend-chip--green" style={{ marginLeft: "0.5rem" }}>
                      live
                    </span>
                  )}
                </h2>
              </div>
              <button
                className="drawer-close-btn"
                onClick={() => setSelectedZoneId(null)}
                aria-label="Close sector details"
                type="button"
              >
                &times;
              </button>
            </div>

            <div className={`drawer-risk-ribbon drawer-risk-ribbon--${selectedZone.level ?? "green"}`}>
              <span>CURRENT STATUS: {(selectedZone.level ?? "GREEN").toUpperCase()}</span>
              <span className="drawer-density-badge">
                {selectedZone.density?.toFixed(2) ?? "0.10"} p/m²
              </span>
            </div>

            <div className="drawer-metrics-grid">
              <div className="drawer-metric-card">
                <span className="drawer-metric-label">ESTIMATED COUNT</span>
                <span className="drawer-metric-val">
                  {selectedZone.count?.toLocaleString() ?? "-"}
                </span>
              </div>
              <div className="drawer-metric-card">
                <span className="drawer-metric-label">SECTOR CAPACITY</span>
                <span className="drawer-metric-val">
                  {selectedZone.capacity_assumed.toLocaleString()}
                </span>
              </div>
              <div className="drawer-metric-card">
                <span className="drawer-metric-label">SURFACE AREA</span>
                <span className="drawer-metric-val">{selectedZone.area_m2.toLocaleString()} m²</span>
              </div>
              <div className="drawer-metric-card">
                <span className="drawer-metric-label">TIME TO RED</span>
                <span className="drawer-metric-val drawer-metric-val--alert">
                  {selectedZone.forecast_minutes != null
                    ? `about ${Math.round(selectedZone.forecast_minutes)} sim-min`
                    : "Stable"}
                </span>
              </div>
            </div>

            {selectedZone.divert_to && (
              <div className="drawer-corridor-box">
                <span className="corridor-label">SAFE ESCAPE CORRIDOR:</span>
                <div className="corridor-dest">
                  <span className="corridor-dest-arrow" aria-hidden="true">&#8594;</span>
                  <span className="corridor-dest-name">
                    {ZONE_NAMES[selectedZone.divert_to] ?? selectedZone.divert_to}
                  </span>
                </div>
                <button
                  className="corridor-switch-btn"
                  onClick={() => setSelectedZoneId(selectedZone.divert_to ?? null)}
                  type="button"
                >
                  Inspect Corridor Sector &#8594;
                </button>
              </div>
            )}

            <div className="drawer-adjacency-wrap">
              <span className="drawer-subhead">ADJACENT PERIMETER SECTORS</span>
              <div className="adjacency-chips">
                {selectedZone.adjacency.map((adj) => (
                  <button
                    key={adj}
                    className="adj-chip"
                    onClick={() => setSelectedZoneId(adj)}
                    type="button"
                  >
                    <span>{ZONE_NAMES[adj] ?? adj}</span>
                    <span className="adj-chip-arrow">→</span>
                  </button>
                ))}
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Drawer Overlay Backdrop */}
      {selectedZone && (
        <div
          className="drawer-backdrop"
          onClick={() => setSelectedZoneId(null)}
          aria-hidden="true"
        />
      )}
      </div>{/* end dashboard-root */}
    </div>
  );
}
