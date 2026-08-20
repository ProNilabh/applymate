import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { ErrLine, ScoreChip } from "./Bits.jsx";

export default function RankedTab({ onSelected }) {
  const [apps, setApps] = useState([]);
  const [checked, setChecked] = useState({});
  const [threshold, setThreshold] = useState(55);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");

  const load = async () => {
    setErr("");
    try {
      const [a, p] = await Promise.all([
        api("/applications?states=ranked"),
        api("/profile"),
      ]);
      setApps(a.applications || []);
      setThreshold(p.preferences?.fit_weak_threshold ?? 55);
    } catch (e) { setErr(e.message); }
  };
  useEffect(() => { load(); }, []);

  const ids = Object.keys(checked).filter((k) => checked[k]).map(Number);

  const pursue = async () => {
    setBusy(true); setErr("");
    try {
      await api("/applications/select", { method: "POST", body: { application_ids: ids } });
      setChecked({});
      await load();
      onSelected();
    } catch (e) { setErr(e.message); }
    setBusy(false);
  };

  const reject = async (id) => {
    try {
      await api(`/applications/${id}/reject`, { method: "POST" });
      await load();
    } catch (e) { setErr(e.message); }
  };

  return (
    <section className="panel">
      <h2>3 · Ranked jobs — you choose what to pursue</h2>
      <p className="hint">
        The machine's work stops here on purpose. Tick the jobs worth your time and
        press "Pursue". Scores below <b>{threshold}</b> are marked as weak matches
        — you can still pursue them ("draft anyway?").
      </p>
      <ErrLine error={err} />
      {apps.length === 0 ? (
        <div className="banner info">
          Nothing ranked yet. Run a search on "Find jobs", then "Rank jobs against my CV".
        </div>
      ) : (
        <>
          <table className="grid">
            <thead>
              <tr>
                <th></th><th>Fit</th><th>Job</th><th>Location</th><th>Why</th><th></th>
              </tr>
            </thead>
            <tbody>
              {apps.map((a) => {
                const weak = (a.fit_score ?? 0) < threshold;
                return (
                  <tr key={a.id} className={weak ? "weakrow" : ""}>
                    <td>
                      <input
                        type="checkbox"
                        checked={!!checked[a.id]}
                        aria-label={`Select ${a.job?.title}`}
                        onChange={(e) => setChecked({ ...checked, [a.id]: e.target.checked })}
                      />
                    </td>
                    <td><ScoreChip score={a.fit_score} threshold={threshold} /></td>
                    <td>
                      <div style={{ fontWeight: 600 }}>
                        {a.job?.url
                          ? <a href={a.job.url} target="_blank" rel="noreferrer">{a.job?.title}</a>
                          : a.job?.title}
                      </div>
                      <div className="small">
                        {a.job?.company}
                        {" "}
                        {(a.job?.sources || []).map((s) => <span className="chip src" key={s}>{s}</span>)}
                        {a.job?.requires_cover_letter && <span className="chip letter">letter expected</span>}
                      </div>
                    </td>
                    <td className="small">{a.job?.location || (a.job?.remote ? "remote" : "—")}</td>
                    <td className="small">
                      {a.fit_reason}
                      {weak && <div><b>Weak match — draft anyway?</b></div>}
                    </td>
                    <td><button className="btn quiet" onClick={() => reject(a.id)}>Discard</button></td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          <div className="btnrow">
            <button className="btn primary" onClick={pursue} disabled={busy || ids.length === 0}>
              {busy ? "Moving…" : `Pursue ${ids.length || ""} selected`}
            </button>
          </div>
        </>
      )}
    </section>
  );
}
