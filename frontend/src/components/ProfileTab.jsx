import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { ErrLine } from "./Bits.jsx";

export default function ProfileTab() {
  const [profile, setProfile] = useState(null);
  const [missing, setMissing] = useState([]);
  const [cvName, setCvName] = useState("");
  const [prefs, setPrefs] = useState({});
  const [file, setFile] = useState(null);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [auth, setAuth] = useState([]);
  const [msg, setMsg] = useState("");

  const load = async () => {
    try {
      const data = await api("/profile");
      setProfile(data.profile);
      setMissing(data.missing_fields || []);
      setCvName(data.cv_filename || "");
      setPrefs(data.preferences || {});
      setAuth(
        (data.profile?.work_authorization || []).map((a) => ({ ...a }))
      );
    } catch (e) {
      setErr(e.message);
    }
  };
  useEffect(() => { load(); }, []);

  const upload = async () => {
    if (!file) return;
    setBusy(true); setErr(""); setMsg("");
    try {
      const form = new FormData();
      form.append("file", file);
      await api("/profile/cv", { method: "POST", form });
      setMsg("CV parsed. Check the summary below and fill anything marked missing.");
      await load();
    } catch (e) { setErr(e.message); }
    setBusy(false);
  };

  const saveAuth = async () => {
    setErr(""); setMsg("");
    try {
      await api("/profile/work-authorization", {
        method: "PUT",
        body: { work_authorization: auth.filter((a) => a.country && a.status) },
      });
      setMsg("Work authorization saved. The apply co-pilot will remind you of it on matching questions (it never answers them for you).");
      await load();
    } catch (e) { setErr(e.message); }
  };

  const savePrefs = async () => {
    setErr(""); setMsg("");
    try {
      await api("/profile/preferences", { method: "PUT", body: { preferences: prefs } });
      setMsg("Preferences saved.");
    } catch (e) { setErr(e.message); }
  };

  const p = profile?.personal || {};

  return (
    <>
      <section className="panel">
        <h2>1 · Your CV</h2>
        <p className="hint">
          Upload a PDF or DOCX. The parser extracts a structured profile; anything it
          can't find is listed for you to fill — it never guesses.
        </p>
        <div className="row">
          <div>
            <input
              type="file"
              accept=".pdf,.docx"
              onChange={(e) => setFile(e.target.files?.[0] || null)}
            />
          </div>
          <div className="narrow">
            <button className="btn primary" onClick={upload} disabled={!file || busy}>
              {busy ? "Parsing…" : cvName ? "Replace CV" : "Upload & parse"}
            </button>
          </div>
        </div>
        {cvName && <p className="small" style={{ marginTop: 8 }}>Current CV: <b>{cvName}</b></p>}
        {msg && <div className="banner ok">{msg}</div>}
        <ErrLine error={err} />
      </section>

      {profile && (
        <section className="panel">
          <h2>Parsed profile</h2>
          {missing.length > 0 && (
            <div className="banner attention">
              Missing (please provide, the system won't guess):{" "}
              <b>{missing.join(", ")}</b>
              {missing.includes("work_authorization") &&
                " — set your work authorization below; it's reused on application forms and must be correct."}
            </div>
          )}
          <div className="kv">
            <div><span className="k">Name</span><span>{p.full_name || "—"}</span></div>
            <div><span className="k">Email</span><span>{p.email || "—"}</span></div>
            <div><span className="k">Phone</span><span>{p.phone || "—"}</span></div>
            <div><span className="k">Location</span><span>{[p.city, p.country].filter(Boolean).join(", ") || "—"}</span></div>
            <div><span className="k">Skills</span><span>{(profile.skills || []).slice(0, 14).join(", ") || "—"}{(profile.skills || []).length > 14 ? " …" : ""}</span></div>
            <div><span className="k">Roles</span><span>{(profile.work_history || []).map((w) => `${w.title} @ ${w.company}`).slice(0, 4).join(" · ") || "—"}</span></div>
            <div><span className="k">Education</span><span>{(profile.education || []).map((e) => `${e.degree}, ${e.institution}`).slice(0, 3).join(" · ") || "—"}</span></div>
            <div><span className="k">Languages</span><span>{(profile.languages || []).map((l) => l.level ? `${l.language} (${l.level})` : l.language).join(", ") || "—"}</span></div>
          </div>

          <h3>Work authorization — stated by you, never inferred</h3>
          <p className="hint">
            One row per country. Example status: "citizen", "Permit B", "student visa,
            needs sponsorship". Sponsorship questions on forms are always flagged back
            to you with this as a reminder.
          </p>
          {auth.map((a, i) => (
            <div className="row" key={i}>
              <div>
                <label className="field">Country</label>
                <input type="text" value={a.country || ""} placeholder="Switzerland"
                  onChange={(e) => setAuth(auth.map((x, j) => j === i ? { ...x, country: e.target.value } : x))} />
              </div>
              <div>
                <label className="field">Status</label>
                <input type="text" value={a.status || ""} placeholder="Permit B (student)"
                  onChange={(e) => setAuth(auth.map((x, j) => j === i ? { ...x, status: e.target.value } : x))} />
              </div>
              <div className="narrow">
                <button className="btn quiet" onClick={() => setAuth(auth.filter((_, j) => j !== i))}>Remove</button>
              </div>
            </div>
          ))}
          <div className="btnrow">
            <button className="btn" onClick={() => setAuth([...auth, { country: "", status: "", stated_in_cv: false }])}>
              Add country
            </button>
            <button className="btn primary" onClick={saveAuth}>Save work authorization</button>
          </div>

          <h3>Preferences</h3>
          <div className="row">
            <div className="narrow">
              <label className="field">Weak-match threshold (fit score)</label>
              <input type="number" min="0" max="100"
                value={prefs.fit_weak_threshold ?? 55}
                onChange={(e) => setPrefs({ ...prefs, fit_weak_threshold: Number(e.target.value) })} />
            </div>
            <div className="narrow">
              <button className="btn" onClick={savePrefs}>Save preferences</button>
            </div>
          </div>
          <p className="hint">
            Ranked jobs below this score are flagged as weak matches ("draft anyway?").
          </p>
        </section>
      )}
    </>
  );
}
