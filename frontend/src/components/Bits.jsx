import React from "react";

export function StateBadge({ state }) {
  const labels = {
    found: "found",
    ranked: "ranked",
    selected: "selected",
    drafting: "drafting…",
    needs_review: "needs review",
    needs_human_input: "needs your input",
    blocked_anti_bot: "blocked — take over",
    ready_to_submit: "ready — you submit",
    submitted: "submitted by you",
    rejected: "discarded",
  };
  return <span className={`chip state-${state}`}>{labels[state] || state}</span>;
}

export function ScoreChip({ score, threshold = 55 }) {
  if (score === null || score === undefined) return null;
  const cls = score >= threshold ? "" : score >= 30 ? "weak" : "poor";
  return <span className={`chip score ${cls}`}>fit {score}</span>;
}

export function ErrLine({ error }) {
  if (!error) return null;
  return <div className="errline">{String(error)}</div>;
}
