import React, { useEffect, useState } from "react";
import { api } from "../api.js";
import { ErrLine } from "./Bits.jsx";

export default function OutreachTab() {
  const [company, setCompany] = useState("");
  const [titles, setTitles] = useState("Recruiter, Talent Acquisition, HR Manager, Hiring Manager");
  const [contacts, setContacts] = useState([]);
  const [drafts, setDrafts] = useState([]);
  const [apps, setApps] = useState([]);
  const [appId, setAppId] = useState("");
  const [angle, setAngle] = useState("");
  const [compliance, setCompliance] = useState("");
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");

  const loadDrafts = async () => {
    try {
      const d = await api("/emails");
      setDrafts(d.drafts || []);
      setCompliance(d.compliance_note || "");
    } catch (e) { setErr(e.message); }
  };

  useEffect(() => {
    loadDrafts();
    api("/applications?states=selected,drafting,needs_review,ready_to_submit,needs_human_input,blocked_anti_bot,submitted")
      .then((d) => setApps(d.applications || []))
      .catch(() => {});
  }, []);

  const search = async () => {
    setBusy("search"); setErr("");
    try {
      const d = await api("/contacts/search", {
        method: "POST",
        body: {
          company,
          titles: titles.split(",").map((s) => s.trim()).filter(Boolean),
        },
      });
      setContacts(d.contacts || []);
    } catch (e) { setErr(e.message); }
    setBusy("");
  };

  const reveal = async (id) => {
    setBusy(`reveal-${id}`); setErr("");
    try {
      const c = await api(`/contacts/${id}/reveal-email`, { method: "POST" });
      setContacts(contacts.map((x) => (x.id === id ? c : x)));
    } catch (e) { setErr(e.message); }
    setBusy("");
  };

  const draft = async (contactId) => {
    setBusy(`draft-${contactId}`); setErr("");
    try {
      await api("/emails/draft", {
        method: "POST",
        body: { contact_id: contactId, application_id: appId ? Number(appId) : null, angle },
      });
      await loadDrafts();
    } catch (e) { setErr(e.message); }
    setBusy("");
  };

  const saveDraft = async (d) => {
    setBusy(`save-${d.id}`); setErr("");
    try {
      await api(`/emails/${d.id}`, { method: "PUT", body: { subject: d.subject, body: d.body } });
      await loadDrafts();
    } catch (e) { setErr(e.message); }
    setBusy("");
  };

  const approve = async (d) => {
    setBusy(`app-${d.id}`); setErr("");
    try {
      await api(`/emails/${d.id}/approve`, { method: "POST" });
      await loadDrafts();
    } catch (e) { setErr(e.message); }
    setBusy("");
  };

  const setDraftField = (id, field, value) =>
    setDrafts(drafts.map((d) => (d.id === id ? { ...d, [field]: value } : d)));

  return (
    <>
      <section className="panel">
        <h2>5 · Contacts &amp; cold email — drafts only, you send</h2>
        {compliance && <div className="banner attention">{compliance}</div>}
        <div className="row">
          <div>
            <label className="field">Company</label>
            <input type="text" value={company} placeholder="Company name"
              onChange={(e) => setCompany(e.target.value)} />
          </div>
          <div>
            <label className="field">Target roles (comma-separated)</label>
            <input type="text" value={titles} onChange={(e) => setTitles(e.target.value)} />
          </div>
          <div className="narrow">
            <button className="btn primary" onClick={search} disabled={!company.trim() || busy === "search"}>
              {busy === "search" ? "Searching…" : "Find contacts"}
            </button>
          </div>
        </div>
        <p className="hint">
          Search is credit-free and returns no emails. Revealing a specific person's
          work email is a separate click because it consumes Apollo credits —
          low-volume and targeted, on purpose.
        </p>
        <ErrLine error={err} />

        {contacts.length > 0 && (
          <>
            <div className="row">
              <div>
                <label className="field">Tie drafts to an application (optional, gives role context)</label>
                <select value={appId} onChange={(e) => setAppId(e.target.value)}>
                  <option value="">— none —</option>
                  {apps.map((a) => (
                    <option key={a.id} value={a.id}>{a.job?.title} @ {a.job?.company}</option>
                  ))}
                </select>
              </div>
              <div>
                <label className="field">Angle (optional)</label>
                <input type="text" value={angle} placeholder="ask whether an internship application would be welcome"
                  onChange={(e) => setAngle(e.target.value)} />
              </div>
            </div>
            <table className="grid">
              <thead><tr><th>Person</th><th>Title</th><th>Email</th><th></th></tr></thead>
              <tbody>
                {contacts.map((c) => (
                  <tr key={c.id}>
                    <td>
                      <b>{c.name}</b>
                      {c.linkedin_url && (
                        <>{" "}<a href={c.linkedin_url} target="_blank" rel="noreferrer" className="small">profile</a></>
                      )}
                    </td>
                    <td className="small">{c.title}</td>
                    <td>
                      {c.email ? (
                        <>
                          <span>{c.email}</span>{" "}
                          <span className={`chip conf-${c.confidence}`}>{c.confidence || "?"}</span>
                        </>
                      ) : (
                        <button className="btn" disabled={busy === `reveal-${c.id}`} onClick={() => reveal(c.id)}>
                          {busy === `reveal-${c.id}` ? "Revealing…" : "Reveal email (uses credits)"}
                        </button>
                      )}
                    </td>
                    <td>
                      <button className="btn" disabled={busy === `draft-${c.id}`} onClick={() => draft(c.id)}>
                        {busy === `draft-${c.id}` ? "Drafting…" : "Draft email"}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
      </section>

      {drafts.length > 0 && (
        <section className="panel">
          <h2>Email drafts — nothing here can send</h2>
          {drafts.map((d) => (
            <div className="draft-card" key={d.id}>
              <p className="small">
                To: <b>{d.contact?.name}</b> ({d.contact?.title}, {d.contact?.company})
                {d.contact?.email ? ` — ${d.contact.email}` : " — email not revealed yet"}
                {"  "}
                <span className={`chip ${d.status === "approved" ? "conf-high" : "conf-medium"}`}>{d.status}</span>
              </p>
              <label className="field">Subject</label>
              <input type="text" value={d.subject}
                onChange={(e) => setDraftField(d.id, "subject", e.target.value)} />
              <label className="field">Body (sender identified + opt-out line are required and enforced)</label>
              <textarea value={d.body} style={{ minHeight: 170 }}
                onChange={(e) => setDraftField(d.id, "body", e.target.value)} />
              <div className="btnrow">
                <button className="btn" disabled={busy === `save-${d.id}`} onClick={() => saveDraft(d)}>Save edits</button>
                <button className="btn primary" disabled={busy === `app-${d.id}`} onClick={() => approve(d)}>Approve</button>
                <button className="btn" onClick={() => navigator.clipboard.writeText(`Subject: ${d.subject}\n\n${d.body}`)}>Copy</button>
                {d.contact?.email && (
                  <a className="btn" style={{ textDecoration: "none" }}
                    href={`mailto:${d.contact.email}?subject=${encodeURIComponent(d.subject)}&body=${encodeURIComponent(d.body)}`}>
                    Open in your mail app
                  </a>
                )}
              </div>
            </div>
          ))}
        </section>
      )}
    </>
  );
}
