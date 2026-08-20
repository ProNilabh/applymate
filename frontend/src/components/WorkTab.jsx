import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { ErrLine, StateBadge } from "./Bits.jsx";
import ApplicationDetail from "./ApplicationDetail.jsx";

export default function WorkTab({ mode, onChanged }) {
  const [items, setItems] = useState([]);
  const [activeId, setActiveId] = useState(null);
  const [err, setErr] = useState("");

  const load = async (keepActive = true) => {
    setErr("");
    try {
      const data =
        mode === "queue"
          ? await api("/applications/queue").then((d) => d.items)
          : await api("/applications").then((d) => d.applications);
      const list = data || [];
      setItems(list);
      if (!keepActive || !list.some((i) => i.id === activeId)) {
        setActiveId(list[0]?.id ?? null);
      }
    } catch (e) {
      setErr(e.message);
    }
  };

  useEffect(() => { load(false); /* eslint-disable-next-line */ }, [mode]);

  const changed = async () => {
    await load(true);
    onChanged && onChanged();
  };

  const next = () => {
    const idx = items.findIndex((i) => i.id === activeId);
    const nxt = items[idx + 1] || items[0];
    if (nxt) setActiveId(nxt.id);
  };

  return (
    <section className="panel">
      <h2>{mode === "queue" ? "4 · Review queue — your inbox" : "Pipeline — every application"}</h2>
      <p className="hint">
        {mode === "queue"
          ? "Everything waiting on a decision from you, oldest first. Each item says exactly what it needs."
          : "All applications with their state badges. Click one to work on it."}
      </p>
      <ErrLine error={err} />
      {items.length === 0 ? (
        <div className="banner info">
          {mode === "queue"
            ? "Inbox zero — nothing is waiting on you."
            : "No applications yet. Select jobs on the Ranked tab."}
        </div>
      ) : (
        <div className="two-pane">
          <div className="queue-list" role="list">
            {items.map((it) => (
              <button
                key={it.id}
                className={`queue-item ${it.id === activeId ? "active" : ""}`}
                onClick={() => setActiveId(it.id)}
              >
                <div className="qi-title">{it.job?.title || "(untitled)"}</div>
                <div className="qi-sub">{it.job?.company} · {it.job?.location || "—"}</div>
                <StateBadge state={it.state} />
                {it.human_prompt && <div className="qi-prompt">{it.human_prompt}</div>}
              </button>
            ))}
            {mode === "queue" && items.length > 1 && (
              <button className="btn" onClick={next}>Next item →</button>
            )}
          </div>
          <div>
            {activeId ? (
              <ApplicationDetail appId={activeId} onChanged={changed} />
            ) : (
              <div className="banner info">Pick an item on the left.</div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}
