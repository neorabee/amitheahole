const nice = (v) => String(v || "").replace(/_/g, " ");
const pct = (v) => Math.round(Math.max(0, Math.min(1, Number(v) || 0)) * 100);

function titleize(v) {
  const s = nice(v).trim();
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : "";
}

function canonicalForTone(tone) {
  const map = {
    hostile: "hostile",
    manipulative: "manipulative",
    dismissive: "dismissive",
    critical: "critical",
    pressuring: "pressuring",
    frustrated: "frustrated",
    boundary: "boundary",
    playful: "playful",
    positive: "positive",
    neutral: "neutral",
  };
  return map[tone] || "neutral";
}

function clusterForCanonical(canon) {
  if (canon === "positive" || canon === "playful") return "warm";
  if (canon === "neutral" || canon === "boundary") return "neutral";
  return "friction";
}

function severityLabel(sev, flagged) {
  const word = { high: "High", medium: "Medium", low: "Low", none: "No" }[sev] || titleize(sev);
  if (flagged) return `Flagged · ${word}`;
  return sev === "none" ? "Not flagged" : `${word} severity`;
}

export function ToneDetails({ c }) {
  if (!c) return null;
  const rawTones = Array.isArray(c.tones) ? c.tones : [];
  const fallbackCanonical = canonicalForTone(c.tone);
  const tones = rawTones.length
    ? rawTones
    : c.tone
      ? [
          {
            label: c.tone,
            score: c.tone_intensity ?? 0.3,
            canonical: fallbackCanonical,
            description: "",
            why: "",
          },
        ]
      : [];
  const primary = tones[0];
  const dropped = c.tone_validation && Array.isArray(c.tone_validation.dropped) ? c.tone_validation.dropped : [];
  const notes = (c.tone_context && Array.isArray(c.tone_context.notes) && c.tone_context.notes) || [];

  if (!primary && !c.flags?.length && !notes.length) return null;

  return (
    <div className="tone-details">
      {primary && (
        <dl className="tone-facts">
          <div>
            <dt>Tone</dt>
            <dd>{titleize(primary.label)}</dd>
          </div>
          <div>
            <dt>Intensity</dt>
            <dd>{pct(c.tone_intensity ?? primary.score)}%</dd>
          </div>
        </dl>
      )}
      {tones.length > 1 && (
        <p className="note-line">
          <b>All tones</b>
          {tones
            .slice(0, 4)
            .map((t) => `${titleize(t.label)} ${pct(t.score)}%`)
            .join(" · ")}
        </p>
      )}
      {primary && (primary.why || primary.description) && (
        <p className="note-line note-why">{primary.why || primary.description}</p>
      )}
      {(c.flags || []).length > 0 && (
        <p className="note-line">
          <b>Signals</b>
          {(c.flags || []).map(nice).join(" · ")}
        </p>
      )}
      {notes.length > 0 && (
        <p className="note-line">
          <b>Context</b>
          {notes.map(nice).join(" · ")}
        </p>
      )}
      {dropped.length > 0 && (
        <details className="note-filtered">
          <summary>{dropped.length} filtered {dropped.length === 1 ? "tone" : "tones"}</summary>
          <ul>
            {dropped.slice(0, 5).map((d, i) => (
              <li key={`${d.label}-${i}`}>
                <b>{titleize(d.label)}</b> — {d.reason}
              </li>
            ))}
          </ul>
        </details>
      )}
    </div>
  );
}

export function ToneFlowBoard({ network }) {
  if (!network) return null;
  const nodes = network.nodes || [];
  const edges = network.edges || [];
  const edgeInto = {};
  edges
    .filter((e) => e && e.kind === "sequence")
    .forEach((e) => {
      edgeInto[e.to_id] = e;
    });
  const profiles = network.speaker_profiles || {};
  const relationCounts = Object.entries(network.relation_counts || {}).sort((a, b) => b[1] - a[1]);
  const escalation = network.escalation_chains || [];
  const repairArcs = network.repair_arcs || [];
  const dynamic = network.dynamic || "neutral_exchange";

  return (
    <div className="tone-ledger">
      <div className="tone-verdict">
        <h2 className="tone-dynamic">{titleize(dynamic)}</h2>
        {network.summary && <p className="tone-summary">{network.summary}</p>}
      </div>

      {relationCounts.length > 0 && (
        <section className="tone-section">
          <h3 className="subhead">Relations</h3>
          <ul className="relation-list">
            {relationCounts.slice(0, 8).map(([rel, count]) => (
              <li key={rel}>
                <span>{titleize(rel)}</span>
                <b>× {count}</b>
              </li>
            ))}
          </ul>
        </section>
      )}

      {nodes.length > 0 && (
        <section className="tone-section">
          <h3 className="subhead">Message flow</h3>
          <div className="flow-scroll" tabIndex={0} role="region" aria-label="Message tone sequence">
            <ol className="flow">
              {nodes.map((n) => {
                const edge = edgeInto[n.id];
                const canon = canonicalForTone(n.top_tone || n.tone);
                const cluster = n.cluster || clusterForCanonical(canon);
                const sev = n.severity || "none";
                const intensity = pct(n.intensity);
                return (
                  <li key={n.id} className={`flow-step cluster-${cluster}${n.flagged ? " is-flagged" : ""}`}>
                    <article className="flow-cell">
                      <div className="flow-cell-top">
                        <span>#{n.id} · {n.speaker}</span>
                        <span className="flow-sev">{severityLabel(sev, n.flagged)}</span>
                      </div>
                      <div className="flow-tone">{titleize(n.top_tone || n.tone)}</div>
                      <div className="flow-meter">
                        <div className="flow-meter-line">
                          <span>Intensity</span>
                          <b>{intensity}%</b>
                        </div>
                        <div className="flow-track">
                          <i style={{ width: `${Math.max(2, intensity)}%` }} />
                        </div>
                      </div>
                      {edge && (
                        <div className="flow-rel">
                          <span>After</span> {nice(edge.relation)}
                        </div>
                      )}
                    </article>
                  </li>
                );
              })}
            </ol>
          </div>
        </section>
      )}

      {Object.keys(profiles).length > 0 && (
        <section className="tone-section">
          <h3 className="subhead">Speaker profiles</h3>
          <div className="profiles">
            {Object.entries(profiles).map(([sp, p]) => {
              const clusters = Object.entries(p.clusters || {});
              const dominant = (p.dominant || []).map(titleize).join(", ");
              return (
                <article key={sp} className="profile">
                  <h4>{sp}</h4>
                  <dl>
                    <div>
                      <dt>Average intensity</dt>
                      <dd>{pct(p.avg_intensity)}%</dd>
                    </div>
                    <div>
                      <dt>Flagged messages</dt>
                      <dd>{p.flagged || 0}</dd>
                    </div>
                    <div>
                      <dt>Dominant tones</dt>
                      <dd>{dominant || "None"}</dd>
                    </div>
                    <div>
                      <dt>Clusters</dt>
                      <dd>
                        {clusters.length ? clusters.map(([cl, n]) => `${titleize(cl)} × ${n}`).join(" · ") : "None"}
                      </dd>
                    </div>
                  </dl>
                </article>
              );
            })}
          </div>
        </section>
      )}

      {(escalation.length > 0 || repairArcs.length > 0) && (
        <section className="tone-section">
          <h3 className="subhead">Arcs</h3>
          <ul className="arc-list">
            {escalation.map((ch, i) => (
              <li key={`esc-${i}`} className="arc--escalation">
                <b>Escalation</b>
                <span>
                  #{(ch.message_ids || []).join(" → #")} · {nice(ch.start_tone)} → {nice(ch.end_tone)}
                </span>
              </li>
            ))}
            {repairArcs.map((arc, i) => (
              <li key={`rep-${i}`} className="arc--repair">
                <b>Repair</b>
                <span>
                  #{arc.from_id} → #{arc.to_id} · {nice(arc.relation)} into {nice(arc.to_tone)}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
