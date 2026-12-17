import { useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { Alerts } from "./components/Alerts";
import { Assistant } from "./components/Assistant";
import { Edge } from "./components/Edge";
import { Kpis } from "./components/Kpis";
import { Maintenance } from "./components/Maintenance";
import { Quality } from "./components/Quality";
import { SignIn } from "./components/SignIn";
import { MotorDetail } from "./components/MotorDetail";
import { MotorTable } from "./components/MotorTable";
import { PredictionPanel } from "./components/PredictionPanel";
import { ApiError, fetchHistory, fetchMe, fetchOverview, signOut } from "./lib/api";
import { formatAge, motorStatus, sortMotors } from "./lib/format";
import { useTheme } from "./lib/theme";
import { useNow } from "./lib/useNow";

const RANGES = [
  { minutes: 15, label: "15m" },
  { minutes: 60, label: "1h" },
  { minutes: 1440, label: "24h" },
];

function SunIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" aria-hidden="true">
      <circle cx="12" cy="12" r="4" />
      <path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4" />
    </svg>
  );
}

function MoonIcon() {
  return (
    <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z" />
    </svg>
  );
}

const VIEWS = ["overview", "alerts", "quality", "maintenance", "edge", "assistant"] as const;
type View = (typeof VIEWS)[number];

function viewFromHash(): View {
  const hash = window.location.hash.slice(1);
  return (VIEWS as readonly string[]).includes(hash) ? (hash as View) : "overview";
}

/** The current view follows the URL hash, so links and the back button work. */
function useView(): View {
  const [view, setView] = useState<View>(viewFromHash);
  useEffect(() => {
    const onChange = () => setView(viewFromHash());
    window.addEventListener("hashchange", onChange);
    return () => window.removeEventListener("hashchange", onChange);
  }, []);
  return view;
}

/** Shows the sign-in page until the gateway confirms a session (ADR-016). */
export function App() {
  const queryClient = useQueryClient();
  const me = useQuery({ queryKey: ["me"], queryFn: ({ signal }) => fetchMe(signal), retry: false, staleTime: 60_000 });
  if (me.isPending) return null;
  if (me.isError) {
    if (me.error instanceof ApiError && me.error.status === 401) {
      return <SignIn onSignedIn={(user) => { queryClient.setQueryData(["me"], user); void queryClient.invalidateQueries(); }} />;
    }
    return <main className="signin"><p className="banner" role="alert">The API is not reachable. Is the stack running (make up)?</p></main>;
  }
  return (
    <Dashboard
      username={me.data.username}
      role={me.data.role}
      onSignOut={async () => { await signOut(); queryClient.clear(); void me.refetch(); }}
    />
  );
}

function Dashboard({ username, role, onSignOut }: { username: string; role: string; onSignOut: () => Promise<void> }) {
  const view = useView();
  const [theme, toggleTheme] = useTheme();
  const [selected, setSelected] = useState<string | null>(null);
  const [minutes, setMinutes] = useState(15);
  const now = useNow();
  useEffect(() => {
    document.title = `${view.charAt(0).toUpperCase()}${view.slice(1)} · IIoT Data Hub`;
  }, [view]);

  const overview = useQuery({ queryKey: ["overview"], queryFn: ({ signal }) => fetchOverview(signal), refetchInterval: 2000 });
  const motors = sortMotors(overview.data?.motors ?? []);
  const current = motors.find((m) => m.device_id === selected) ?? motors[0];

  // 15-minute vibration trend per motor for the table's sparklines
  const trends = useQueries({
    queries: motors.map((m) => ({
      queryKey: ["history", m.device_id, "vibration", 15],
      queryFn: ({ signal }: { signal: AbortSignal }) => fetchHistory(m.device_id, "vibration", 15, signal),
      refetchInterval: 10_000,
    })),
  });
  const vibrationTrend = Object.fromEntries(motors.map((m, i) => [m.device_id, trends[i]?.data?.points.map((p) => p.v) ?? []]));

  const attention = motors.filter((m) => ["critical", "watch"].includes(motorStatus(m))).length;
  const updatedAgo = overview.dataUpdatedAt ? Math.max(0, (now - overview.dataUpdatedAt) / 1000) : null;
  const liveState = overview.isError ? "down" : updatedAgo !== null && updatedAgo < 6 ? "live" : "stale";
  const liveText = overview.isError
    ? "API unreachable, retrying"
    : updatedAgo === null
      ? "Connecting…"
      : `Live · updated ${formatAge(updatedAgo)}`;

  return (
    <>
      <header className="topbar">
        <div className="brand">
          <svg width="28" height="28" viewBox="0 0 28 28" aria-hidden="true">
            <rect x="1" y="1" width="26" height="26" rx="7" fill="var(--text)" />
            <path d="M8 18 L12 12 L16 15 L20 9" stroke="var(--surface)" strokeWidth="2.2" fill="none" strokeLinecap="round" strokeLinejoin="round" />
          </svg>
          <span className="brand-name">IIoT Data Hub</span>
          <span className="brand-sep" aria-hidden="true" />
          <span className="muted">Plant 1 <span className="faint">/</span> Line A</span>
        </div>
        <div className="topbar-right">
          <span className="live" role="status">
            <span className="live-dot" data-state={liveState} aria-hidden="true" />
            <span className="num">{liveText}</span>
          </span>
          <span className="user-chip" title={`Signed in as ${username}`}>
            <span className="num">{username}</span>
            <span className="faint">· {role}</span>
          </span>
          <button type="button" className="btn" onClick={() => void onSignOut()}>Sign out</button>
          <button type="button" className="btn" onClick={toggleTheme} aria-label={theme === "dark" ? "Switch to light mode" : "Switch to dark mode"}>
            {theme === "dark" ? <SunIcon /> : <MoonIcon />}
            <span>{theme === "dark" ? "Light mode" : "Dark mode"}</span>
          </button>
        </div>
      </header>

      <div className="layout">
        <nav className="sidenav" aria-label="Main">
          <a className="navlink" href="#overview" aria-current={view === "overview" ? "page" : undefined}>Overview</a>
          <a className="navlink" href="#alerts" aria-current={view === "alerts" ? "page" : undefined}>
            Alerts {attention > 0 && <span className="count-badge num" aria-label={`${attention} motors need attention`}>{attention}</span>}
          </a>
          <a className="navlink" href="#quality" aria-current={view === "quality" ? "page" : undefined}>Quality</a>
          <a className="navlink" href="#maintenance" aria-current={view === "maintenance" ? "page" : undefined}>Maintenance</a>
          <a className="navlink" href="#edge" aria-current={view === "edge" ? "page" : undefined}>Edge</a>
          <a className="navlink" href="#assistant" aria-current={view === "assistant" ? "page" : undefined}>Assistant</a>
        </nav>

        <main className="main" id="main">
          {view === "alerts" ? (
            <Alerts now={now} />
          ) : view === "edge" ? (
            <Edge motors={motors} />
          ) : view === "quality" ? (
            <>
              <div className="page-head">
                <div>
                  <h1>Quality</h1>
                  <p>Every part from Line A is photographed and checked for scratches, spots and cracks.</p>
                </div>
              </div>
              <Quality />
            </>
          ) : view === "maintenance" ? (
            <>
              <div className="page-head">
                <div>
                  <h1>Maintenance</h1>
                  <p>What to do, which parts, and the work orders. Assistant proposals wait here for your approval.</p>
                </div>
              </div>
              <Maintenance motors={motors} />
            </>
          ) : view === "assistant" ? (
            <>
              <div className="page-head">
                <div>
                  <h1>Assistant</h1>
                  <p>Ask about the motors in plain language. Answers come from live plant data.</p>
                </div>
              </div>
              <Assistant />
            </>
          ) : (
          <>
          <div className="page-head">
            <div>
              <h1>Overview</h1>
              <p>{motors.length} motors on Line A · readings every second, predictions every 10 s</p>
            </div>
            <div className="segmented" role="group" aria-label="Time range for charts">
              {RANGES.map((r) => (
                <button key={r.minutes} type="button" aria-pressed={minutes === r.minutes} onClick={() => setMinutes(r.minutes)}>
                  {r.label}
                </button>
              ))}
            </div>
          </div>

          {overview.isError && !overview.data && (
            <div className="banner" role="alert">The API is not reachable. Is the stack running (<code>make up</code>)?</div>
          )}

          {overview.data && motors.length === 0 && (
            <div className="card empty-state">No motors are reporting yet. Data appears a few seconds after the simulator starts.</div>
          )}

          {motors.length > 0 && current && (
            <>
              <Kpis motors={motors} />
              <MotorTable motors={motors} selected={current.device_id} onSelect={setSelected} vibrationTrend={vibrationTrend} />
              <div className="detail-grid">
                <MotorDetail motor={current} minutes={minutes} />
                <PredictionPanel motor={current} />
              </div>
            </>
          )}
          </>
          )}
        </main>
      </div>
    </>
  );
}
