import { ToneDetails } from "./ToneIndicator.jsx";

// annotate=true (verdict stage): flagged messages get a margin note on the opposite side.
export default function ChatView({
  messages,
  leftSpeaker,
  rightSpeaker,
  highlights = {},
  classById = {},
  annotate = false,
}) {
  return (
    <div className={`chat${annotate ? " chat--annotated" : ""}`}>
      <div className="chat-head">
        <div className="chat-pair">
          <strong>{leftSpeaker}</strong>
          <span>&amp;</span>
          <strong>{rightSpeaker}</strong>
        </div>
        <span className="chat-count">{messages.length} messages</span>
      </div>

      <div className="chat-body">
        {messages.map((m) => {
          const side = m.speaker === leftSpeaker ? "left" : "right";
          const reason = highlights[m.id];
          const c = classById[m.id];
          const problem = annotate && reason !== undefined;
          const soft = annotate && !problem && c && c.flagged;
          const sev = problem
            ? c && c.severity && c.severity !== "none"
              ? c.severity
              : "high"
            : c && c.severity && c.severity !== "none"
              ? c.severity
              : "low";

          return (
            <div key={m.id} className={`msg msg--${side}`}>
              <div className="msg-main">
                <span className="msg-speaker">{m.speaker}</span>
                <div
                  className={`msg-bubble${problem ? " is-flagged" : ""}${soft ? " is-soft" : ""}`}
                >
                  <span className="msg-text">{m.text}</span>
                  {m.uncertain && <span className="unclear">unclear</span>}
                </div>
              </div>

              {(problem || soft) && (
                <aside
                  className={`note note--${side === "left" ? "right" : "left"} sev-${sev}`}
                  aria-label={problem ? "Flagged message note" : "Classifier note"}
                >
                  <strong className="note-head">{problem ? "Flagged" : "Classifier flag"}</strong>
                  <p className="note-reason">
                    {problem
                      ? reason
                      : "Marked by the classifier, but not counted toward the verdict."}
                  </p>
                  <ToneDetails c={c} />
                </aside>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
