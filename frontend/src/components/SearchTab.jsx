import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { ErrLine } from "./Bits.jsx";

const COUNTRIES = ["", "ch", "de", "at", "gb", "us", "in", "fr", "it", "nl", "es", "pl", "sg", "ca", "au"];

export default function SearchTab({ goRanked }) {
  const [sources, setSources] = useState([]);
  const [coverage, setCoverage] = useState("");
  const [role, setRole] = useState("");
  const [keywords, setKeywords] = useState("");
  const [exclusions, setExclusions] = useState("");
  const [remote, setRemote] = useState("any");
  const [seniority, setSeniority] = useState("any");
  const [locs, setLocs] = useState([{ city: "", country_code: "ch" }]);
  const [report, setReport] = useState(null);
  const [busy, setBusy] = useState(false);
  const [ranking, setRanking] = useState(false);
  const [err, setErr] = useState("");

  useEffect(() => {
    api("/sources/status")
      .then((d) => { setSources(d.sources || []); setCoverage(d.coverage_note || ""); })
      .catch((e) => setErr(e.message));
  }, []);

  const run = async () => {
    setBusy(true); setErr(""); setReport(null);
    try {
      const params = {
        role,
        keywords: keywords.split(",").map((s) => s.trim()).filter(Boolean),
        exclusions: exclusions.split(",").map((s) => s.trim()).filter(Boolean),
        locations: locs.filter((l) => l.city || l.country_code),
        remote,
        seniority,
      };
      const data = await api("/search/run", { method: "POST", body: params });
      setReport(data);
    } catch (e) { setErr(e.message); }
    setBusy(false);
  };

  const rank = async () => {
    setRanking(true); setErr("");
    try {
      await api("/rank", { method: "POST" });
      goRanked();
    } catch (e) { setErr(e.message); }
    setRanking(false);
  };

  return (
    <>
      <section className="panel">
        <h2>2 · Search across sources</h2>
        <p className="hint">{coverage}</p>

        <div className="row">
          <div>
            <label className="field">Role / category</label>
            <input type="text" value={role} placeholder="Data Analyst internship"
              onChange={(e) => setRole(e.target.value)} />
          </div>
          <div>
            <label className="field">Keywords (comma-separated)</label>
            <input type="text" value={keywords} placeholder="Python, forecasting"
              onChange={(e) => setKeywords(e.target.value)} />
          </div>
          <div>
            <label className="field">Exclude (comma-separated)</label>
            <input type="text" value={exclusions} placeholder="senior, PhD required"
              onChange={(e) => setExclusions(e.target.value)} />
          </div>
        </div>

        <div className="row">
          <div className="narrow">
            <label className="field">Work mode</label>
            <select value={remote} onChange={(e) => setRemote(e.target.value)}>
              <option value="any">any</option>
              <option value="remote">remote</option>
              <option value="hybrid">hybrid</option>
              <option value="onsite">onsite</option>
            </select>
          </div>
          <div className="narrow">
            <label className="field">Seniority</label>
            <select value={seniority} onChange={(e) => setSeniority(e.target.value)}>
              <option value="any">any</option>
              <option value="internship">internship</option>
              <option value="junior">junior</option>
              <option value="mid">mid</option>
              <option value="senior">senior</option>
            </select>
          </div>
        </div>

        <h3>Locations</h3>
        {locs.map((l, i) => (
          <div className="row" key={i}>
            <div>
              <label className="field">City</label>
              <input type="text" value={l.city} placeholder="Zurich"
                onChange={(e) => setLocs(locs.map((x, j) => j === i ? { ...x, city: e.target.value } : x))} />
            </div>
            <div className="narrow">
              <label className="field">Country</label>
              <select value={l.country_code}
                onChange={(e) => setLocs(locs.map((x, j) => j === i ? { ...x, country_code: e.target.value } : x))}>
                {COUNTRIES.map((c) => <option key={c} value={c}>{c || "—"}</option>)}
              </select>
            </div>
            <div className="narrow">
              <button className="btn quiet" onClick={() => setLocs(locs.filter((_, j) => j !== i))}>Remove</button>
            </div>
          </div>
        ))}
        <div className="btnrow">
          <button className="btn" onClick={() => setLocs([...locs, { city: "", country_code: "" }])}>Add location</button>
          <button className="btn primary" onClick={run} disabled={busy || !role.trim()}>
            {busy ? "Searching…" : "Search all configured sources"}
          </button>
        </div>
        <ErrLine error={err} />
      </section>

      <section className="panel">
        <h2>Sources</h2>
        <table className="grid">
          <thead>
            <tr><th>Source</th><th>Status</th><th>Notes</th></tr>
          </thead>
          <tbody>
            {sources.map((s) => (
              <tr key={s.name}>
                <td><span className="chip src">{s.name}</span></td>
                <td>{s.configured ? <span className="chip conf-high">configured</span> : <span className="chip conf-low">not configured</span>}</td>
                <td className="small">{s.configured ? s.note : s.how_to_enable}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      {report && (
        <section className="panel">
          <h2>Search report</h2>
          <p className="hint">
            {report.created} new listing(s), {report.updated} merged into existing ones
            (de-duplicated across sources) · {report.total_jobs} total in your database.
          </p>
          <table className="grid">
            <thead><tr><th>Source</th><th>Result</th><th>Detail</th></tr></thead>
            <tbody>
              {(report.sources || []).map((r) => (
                <tr key={r.name}>
                  <td><span className="chip src">{r.name}</span></td>
                  <td>{r.ok ? <span className="chip conf-high">{r.count} jobs</span> : <span className="chip conf-low">skipped</span>}</td>
                  <td className="small">{r.error || r.note}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <div className="btnrow">
            <button className="btn primary" onClick={rank} disabled={ranking}>
              {ranking ? "Ranking…" : "Rank jobs against my CV"}
            </button>
          </div>
          <p className="hint">
            Ranking scores every job 0–100 with a one-line reason, then stops.
            Nothing advances until you select it on the Ranked tab.
          </p>
        </section>
      )}
    </>
  );
}
