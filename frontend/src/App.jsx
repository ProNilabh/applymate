import React, { useCallback, useEffect, useState } from "react";
import { api } from "./api.js";
import ProfileTab from "./components/ProfileTab.jsx";
import SearchTab from "./components/SearchTab.jsx";
import RankedTab from "./components/RankedTab.jsx";
import WorkTab from "./components/WorkTab.jsx";
import OutreachTab from "./components/OutreachTab.jsx";

const TABS = [
  { id: "profile", label: "Profile" },
  { id: "search", label: "Find jobs" },
  { id: "ranked", label: "Ranked" },
  { id: "queue", label: "Review queue" },
  { id: "pipeline", label: "Pipeline" },
  { id: "outreach", label: "Outreach" },
];

export default function App() {
  const [tab, setTab] = useState("profile");
  const [queueCount, setQueueCount] = useState(0);

  const refreshQueue = useCallback(async () => {
    try {
      const data = await api("/applications/queue");
      setQueueCount((data.items || []).length);
    } catch {
      /* backend not up yet */
    }
  }, []);

  useEffect(() => {
    refreshQueue();
    const t = setInterval(refreshQueue, 25000);
    return () => clearInterval(t);
  }, [refreshQueue]);

  return (
    <div className="shell">
      <header className="masthead">
        <h1>ApplyMate</h1>
        <span className="tagline">
          the machine prepares, <strong>you decide</strong> — it never submits, never sends
        </span>
      </header>

      <nav className="tabs" aria-label="Sections">
        {TABS.map((t) => (
          <button
            key={t.id}
            className={tab === t.id ? "active" : ""}
            onClick={() => setTab(t.id)}
          >
            {t.label}
            {t.id === "queue" && queueCount > 0 && (
              <span className="count">{queueCount}</span>
            )}
          </button>
        ))}
      </nav>

      {tab === "profile" && <ProfileTab />}
      {tab === "search" && <SearchTab goRanked={() => setTab("ranked")} />}
      {tab === "ranked" && (
        <RankedTab onSelected={() => { refreshQueue(); setTab("pipeline"); }} />
      )}
      {tab === "queue" && (
        <WorkTab mode="queue" onChanged={refreshQueue} />
      )}
      {tab === "pipeline" && (
        <WorkTab mode="pipeline" onChanged={refreshQueue} />
      )}
      {tab === "outreach" && <OutreachTab />}
    </div>
  );
}
