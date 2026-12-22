const pct = (v) => Math.round(Math.max(0, Math.min(1, Number(v) || 0)) * 100);
const nice = (v) => String(v || "").replace(/_/g, " ");

function fmt(v) {
  const n = Number(v) || 0;
  return n.toFixed(2);
}

function titleize(v) {
  const s = nice(v).trim();
  return s ? s.charAt(0).toUpperCase() + s.slice(1) : "";
}

const STATS = [
  { label: "Misconduct", key: "misconduct" },
  { label: "Harm caused", key: "harm" },
  { label: "Hurt carried", key: "emotional_burden" },
  { label: "Repair credit", key: "repair" },
];

export default function AholeArena({ ahole }) {
  if (!ahole || !ahole.scores) return null;
  const entries = Object.entries(ahole.scores);
  if (!entries.length) return null;

  const likely = ahole.likely_ahole || "Neither";
  const lean = ahole.verdict_lean || "NAH";
  const confidence = pct(ahole.confidence);
  const both = likely === "Both";
  const neither = likely === "Neither";
  const maxStat = (key) =>
    Math.max(0.01, ...entries.map(([, s]) => Number(s[key]) || 0));
  const maxTotal = Math.max(0.01, ...entries.map(([, s]) => Number(s.total) || 0));
  const statMax = {
    misconduct: maxStat("misconduct"),
    harm: maxStat("harm"),
    emotional_burden: maxStat("emotional_burden"),
    repair: maxStat("repair"),
  };

  return (
    <div className={`tally lean-${lean}`}>
      <div className="tally-top">
        <div className="tally-finding">
          <span className="tally-label">At fault</span>
          <strong className="tally-name">
            {both ? "Both parties" : neither ? "Neither party" : likely}
          </strong>
        </div>
        <div className="tally-confidence">
          <span className="tally-label">Confidence</span>
          <strong>{confidence}%</strong>
        </div>
      </div>

      <div className="tally-track" aria-hidden="true">
        <i style={{ width: `${confidence}%` }} />
      </div>

      <dl className="tally-meta">
        <div>
          <dt>Likely A-hole</dt>
          <dd>{likely}</dd>
        </div>
        <div>
          <dt>Verdict lean</dt>
          <dd>{lean}</dd>
        </div>
        <div>
          <dt>Asker</dt>
          <dd>{ahole.asker}</dd>
        </div>
      </dl>

      <div className={`tally-grid count-${entries.length}`}>
        {entries.map(([sp, sc]) => {
          const atFault = both || (!neither && sp === likely);
          const totalW = Math.max(4, ((Number(sc.total) || 0) / maxTotal) * 100);
          return (
            <article key={sp} className={`ledger${atFault ? " is-fault" : ""}`}>
              <header className="ledger-head">
                <h3>{sp}</h3>
                <span className={`stamp${atFault ? "" : " stamp--clear"}`}>
                  {atFault ? "At fault" : "Cleared"}
                </span>
              </header>

              <div className="ledger-total">
                <span>Total</span>
                <strong>{fmt(sc.total)}</strong>
              </div>
              <div className="ledger-total-track" aria-hidden="true">
                <i style={{ width: `${totalW}%` }} />
              </div>

              <div className="stat-list">
                {STATS.map(({ label, key }) => {
                  const val = Number(sc[key]) || 0;
                  const width = Math.max(0, Math.min(100, (val / statMax[key]) * 100));
                  return (
                    <div key={key} className={`stat stat--${key}`}>
                      <span className="stat-label">{label}</span>
                      <span className="stat-track" aria-hidden="true">
                        <i style={{ width: `${width}%` }} />
                      </span>
                      <b>{fmt(val)}</b>
                    </div>
                  );
                })}
              </div>

              <dl className="ledger-facts">
                <div>
                  <dt>Flagged messages</dt>
                  <dd>{sc.flagged_messages || 0}</dd>
                </div>
                <div>
                  <dt>High severity</dt>
                  <dd>{sc.high_severity_messages || 0}</dd>
                </div>
                <div>
                  <dt>Reactive flags</dt>
                  <dd>{sc.reactive_flagged_messages || 0}</dd>
                </div>
                {(sc.dominant_tones || []).length > 0 && (
                  <div>
                    <dt>Dominant tones</dt>
                    <dd>{(sc.dominant_tones || []).map(titleize).join(" · ")}</dd>
                  </div>
                )}
              </dl>
            </article>
          );
        })}
      </div>

      {(ahole.reasons || []).length > 0 && (
        <section className="findings">
          <h3>Findings</h3>
          <ol>
            {(ahole.reasons || []).map((r, i) => (
              <li key={i}>{r}</li>
            ))}
          </ol>
        </section>
      )}

      {(ahole.math_read || ahole.emotional_read || ahole.formula) && (
        <details className="math">
          <summary>The arithmetic</summary>
          <div className="math-body">
            {ahole.math_read && (
              <p>
                <b>Math</b>
                {ahole.math_read}
              </p>
            )}
            {ahole.emotional_read && (
              <p>
                <b>Emotional read</b>
                {ahole.emotional_read}
              </p>
            )}
            {ahole.formula && (
              <pre>
                <code>{ahole.formula}</code>
              </pre>
            )}
          </div>
        </details>
      )}
    </div>
  );
}
