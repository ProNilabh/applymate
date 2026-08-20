import React, { useEffect, useRef, useState } from "react";
import { api } from "../api.js";
import { ErrLine, ScoreChip, StateBadge } from "./Bits.jsx";

const LETTER_STATES = ["selected", "drafting", "needs_review"];
const APPLY_STATES = ["ready_to_submit", "needs_human_input", "blocked_anti_bot", "submitted"];

export default function ApplicationDetail({ appId, onChanged }) {
  const [app, setApp] = useState(null);
  const [letter, setLetter] = useState("");
  const [tone, setTone] = useState("professional");
  const [length, setLength] = useState("standard");
  const [instructions, setInstructions] = useState("");
  const [answers, setAnswers] = useState({});
  const [applyLive, setApplyLive] = useState(null);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const pollRef = useRef(null);

  const load = async () => {
    setErr("");
    try {
      const data = await api(`/applications/${appId}`);
      setApp(data);
      setLetter(data.cover_letter || "");
      setAnswers({});
    } catch (e) { setErr(e.message); }
  };
  useEffect(() => { load(); /* eslint-disable-next-line */ }, [appId]);

  // Poll the co-pilot while a browser session is live.
  useEffect(() => {
    const poll = async () => {
      try {
        const s = await api(`/applications/${appId}/apply/status`);
        setApplyLive(s);
        if (s.state !== app?.state) {
          const data = await api(`/applications/${appId}`);
          setApp(data);
          onChanged && onChanged();
        }
        if (!s.browser_open && pollRef.current) {
          clearInterval(pollRef.current);
          pollRef.current = null;
        }
      } catch { /* transient */ }
    };
    if (applyLive?.browser_open && !pollRef.current) {
      pollRef.current = setInterval(poll, 3000);
    }
    return () => { if (pollRef.current) { clearInterval(pollRef.current); pollRef.current = null; } };
    // eslint-disable-next-line
  }, [applyLive?.browser_open, appId]);

  if (!app) return <div className="banner info">Loading…{err && ` (${err})`}</div>;

  const act = async (label, path, opts = {}) => {
    setBusy(label); setErr("");
    try {
      const res = await api(path, opts);
      if (path.includes("/apply/")) setApplyLive(res.status !== undefined ? { ...applyLive, ...res } : applyLive);
      await load();
      onChanged && onChanged();
      if (path.endsWith("/apply/start") || path.endsWith("/apply/resume")) {
        // kick polling
        const s = await api(`/applications/${appId}/apply/status`);
        setApplyLive(s);
      }
    } catch (e) { setErr(e.message); }
    setBusy("");
  };

  const saveLetter = async () => {
    setBusy("save"); setErr("");
    try {
      await api(`/applications/${appId}/cover-letter`, { method: "PUT", body: { text: letter } });
      await load();
    } catch (e) { setErr(e.message); }
    setBusy("");
  };

  const showLetter = LETTER_STATES.includes(app.state) || app.cover_letter;
  const showApply = APPLY_STATES.includes(app.state);
  const flagged = app.flagged_fields || [];
  const filled = app.form_map || [];
  const live = applyLive || {};

  return (
    <div>
      <h2 style={{ marginTop: 0 }}>
        {app.job?.url
          ? <a href={app.job.url} target="_blank" rel="noreferrer">{app.job?.title}</a>
          : app.job?.title}
      </h2>
      <p className="small" style={{ marginTop: 2 }}>
        {app.job?.company} · {app.job?.location || "—"} ·{" "}
        {(app.job?.sources || []).map((s) => <span className="chip src" key={s}>{s}</span>)}
      </p>
      <p>
        <StateBadge state={app.state} /> <ScoreChip score={app.fit_score} />{" "}
        {app.cover_letter_status !== "none" && (
          <span className="chip letter">letter: {app.cover_letter_status}</span>
        )}
      </p>
      {app.fit_reason && <p className="small">{app.fit_reason}</p>}
      {app.human_prompt && <div className="banner attention">{app.human_prompt}</div>}
      <ErrLine error={err} />

      {/* ── Cover letter (Component D) ─────────────────────────────── */}
      {showLetter && (
        <>
          <h3>Cover letter — your words, your call</h3>
          {app.job?.requires_cover_letter && app.cover_letter_status === "none" && (
            <div className="banner info">This posting mentions a cover/motivation letter.</div>
          )}
          <div className="row">
            <div className="narrow">
              <label className="field">Tone</label>
              <select value={tone} onChange={(e) => setTone(e.target.value)}>
                <option value="professional">professional</option>
                <option value="warm">warm</option>
                <option value="direct">direct</option>
              </select>
            </div>
            <div className="narrow">
              <label className="field">Length</label>
              <select value={length} onChange={(e) => setLength(e.target.value)}>
                <option value="standard">standard</option>
                <option value="short">short</option>
              </select>
            </div>
            <div>
              <label className="field">Extra instructions (optional)</label>
              <input type="text" value={instructions} placeholder="mention the Zurich team, keep it humble"
                onChange={(e) => setInstructions(e.target.value)} />
            </div>
          </div>
          <div className="btnrow">
            {["selected", "needs_review"].includes(app.state) && (
              <button className="btn primary" disabled={!!busy}
                onClick={() => act("gen", `/applications/${appId}/cover-letter/generate`, {
                  method: "POST", body: { tone, length, instructions },
                })}>
                {busy === "gen" ? "Drafting…" : app.cover_letter ? "Regenerate draft" : "Draft cover letter"}
              </button>
            )}
            {app.state === "selected" && (
              <button className="btn" disabled={!!busy}
                onClick={() => act("skip", `/applications/${appId}/skip-letter`, { method: "POST" })}>
                No letter needed — continue
              </button>
            )}
          </div>
          {(app.cover_letter || app.state === "needs_review") && (
            <>
              <label className="field">Editable draft (edits are saved verbatim — the AI never rewrites you)</label>
              <textarea value={letter} onChange={(e) => setLetter(e.target.value)} />
              <div className="btnrow">
                <button className="btn" onClick={saveLetter} disabled={!!busy}>
                  {busy === "save" ? "Saving…" : "Save edits"}
                </button>
                {app.state === "needs_review" && (
                  <button className="btn primary" disabled={!!busy || !letter.trim()}
                    onClick={() => act("approve", `/applications/${appId}/cover-letter/approve`, { method: "POST" })}>
                    Approve letter → ready to apply
                  </button>
                )}
              </div>
            </>
          )}
        </>
      )}

      {/* ── Apply co-pilot (Component E) ────────────────────────────── */}
      {showApply && (
        <>
          <h3>Apply co-pilot — it pre-fills, you submit</h3>
          <p className="hint">
            Opens a real browser window <b>on the machine running the backend</b>,
            pre-fills what it confidently can (green outline), attaches your CV
            {app.cover_letter_status === "approved" ? " and approved letter" : ""},
            and flags the rest in orange. It cannot and will not click submit —
            that button is yours.
          </p>
          {app.state !== "submitted" && (
            <div className="btnrow">
              <button className="btn primary" disabled={!!busy}
                onClick={() => act("start", `/applications/${appId}/apply/start`, { method: "POST" })}>
                {busy === "start" ? "Opening…" : "Open page & pre-fill"}
              </button>
              {app.state === "blocked_anti_bot" && (
                <button className="btn" disabled={!!busy}
                  onClick={() => act("resume", `/applications/${appId}/apply/resume`, { method: "POST" })}>
                  I cleared it — resume pre-fill
                </button>
              )}
              <button className="btn quiet" disabled={!!busy}
                onClick={() => act("close", `/applications/${appId}/apply/close`, { method: "POST" })}>
                Close browser
              </button>
            </div>
          )}
          {(live.live_status || app.apply_status) && (
            <p className="small">Co-pilot: <b>{live.live_status || app.apply_status}</b></p>
          )}

          {filled.length > 0 && (
            <>
              <h3>Pre-filled ({filled.length}) — verify before submitting</h3>
              <ul className="filled-list">
                {filled.map((f, i) => (
                  <li key={i}><b>{f.label}</b>: {String(f.value).slice(0, 90)}</li>
                ))}
              </ul>
            </>
          )}

          {flagged.length > 0 && app.state !== "submitted" && (
            <>
              <h3>Needs you ({flagged.length})</h3>
              {flagged.map((f) => (
                <div className="flagged-field" key={f.amId}>
                  <div className="ff-label">{f.label}</div>
                  <div className="ff-reason">{f.reason}</div>
                  {f.type === "select" && (f.options || []).length > 0 ? (
                    <select value={answers[f.amId] || ""}
                      onChange={(e) => setAnswers({ ...answers, [f.amId]: e.target.value })}>
                      <option value="">— choose in the browser, or pick here —</option>
                      {(f.options || []).map((o) => <option key={o} value={o}>{o}</option>)}
                    </select>
                  ) : ["checkbox", "radio", "file"].includes(f.type) ? (
                    <div className="small">Handle this one directly in the browser window.</div>
                  ) : (
                    <input type="text" value={answers[f.amId] || ""}
                      placeholder="Your answer (optional — you can also type it in the browser)"
                      onChange={(e) => setAnswers({ ...answers, [f.amId]: e.target.value })} />
                  )}
                </div>
              ))}
              <div className="btnrow">
                <button className="btn primary" disabled={!!busy}
                  onClick={() => act("answers", `/applications/${appId}/human-input`, {
                    method: "POST", body: { answers },
                  })}>
                  {busy === "answers" ? "Saving…" : "Save answers & type them into the form"}
                </button>
              </div>
            </>
          )}

          {app.state !== "submitted" && (
            <>
              <div className="banner info">
                Final step is manual by design: review the whole form in the browser,
                fix anything, and click the site's submit button yourself.
              </div>
              <div className="btnrow">
                <button className="btn primary" disabled={!!busy}
                  onClick={() => {
                    if (window.confirm("Confirm: YOU clicked submit on the site's form?")) {
                      act("submitted", `/applications/${appId}/mark-submitted`, { method: "POST" });
                    }
                  }}>
                  I submitted it — record as submitted
                </button>
              </div>
            </>
          )}
          {app.state === "submitted" && (
            <div className="banner ok">Submitted by you. Nice work — it's recorded.</div>
          )}
        </>
      )}

      {!["submitted", "rejected"].includes(app.state) && (
        <div className="btnrow" style={{ marginTop: 20 }}>
          <button className="btn quiet" disabled={!!busy}
            onClick={() => act("reject", `/applications/${appId}/reject`, { method: "POST" })}>
            Discard this application
          </button>
        </div>
      )}
    </div>
  );
}
