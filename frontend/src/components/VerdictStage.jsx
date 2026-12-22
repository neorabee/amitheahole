import ChatView from "./ChatView.jsx";
import AholeArena from "./AholeArena.jsx";
import { ToneFlowBoard } from "./ToneIndicator.jsx";

const MEANINGS = {
  NTA: "Not the A-hole",
  YTA: "You're the A-hole",
  ESH: "Everyone sucks here",
  NAH: "No A-holes here",
};

function SectionBar({ children }) {
  return (
    <header className="section-bar">
      <h2>{children}</h2>
    </header>
  );
}

function DownloadIcon() {
  return (
    <svg viewBox="0 0 20 20" aria-hidden="true">
      <path
        d="M9 2h2v8.2l3.1-3.1 1.4 1.4L10 14 4.5 8.5l1.4-1.4L9 10.2V2ZM3 15h14v2H3v-2Z"
        fill="currentColor"
      />
    </svg>
  );
}

export default function VerdictStage({ result, conversation, speakers, onReset }) {
  const code = result.verdict || "";
  const highlights = {};
  (result.problematic_messages || []).forEach((p) => {
    highlights[p.id] = p.reason;
  });
  const classById = {};
  ((result.classification && result.classification.messages) || []).forEach((m) => {
    classById[m.id] = m;
  });
  const perspectives = Object.entries(result.perspectives || {});
  const summary = result.classification && result.classification.summary;
  const network = result.classification && result.classification.tone_network;
  const ahole = result.classification && result.classification.ahole;
  const hasTally = Boolean(ahole && ahole.scores && Object.keys(ahole.scores).length);

  function download() {
    const blob = new Blob([result.verdict_text || ""], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = "verdict.txt";
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
  }

  return (
    <section className="stage stage--wide verdict-stage">
      <div className="judgment">
        <div className={`verdict-plaque v-${code}`}>
          <div className="verdict-plaque-inner">
            <span className="verdict-caption">Verdict</span>
            <div className="verdict-code" role="heading" aria-level="1">
              {code}
            </div>
            <div className="verdict-meaning">{MEANINGS[code] || "Verdict"}</div>
          </div>
        </div>

        <article className="sheet opinion">
          <header className="docket-head">
            <h2 className="docket-title docket-title--small">Reasoning</h2>
          </header>
          <p className="explanation">{result.explanation}</p>
        </article>
      </div>

      {result.classification && hasTally && (
        <>
          <SectionBar>The tally</SectionBar>
          <div className="sheet content-sheet">
            <AholeArena ahole={ahole} />
          </div>
        </>
      )}

      <SectionBar>The transcript</SectionBar>
      <div className="sheet content-sheet chat-sheet">
        <ChatView
          messages={conversation}
          leftSpeaker={speakers[0]}
          rightSpeaker={speakers[speakers.length - 1]}
          highlights={highlights}
          classById={classById}
          annotate
        />
      </div>

      {network && (
        <>
          <SectionBar>The tone ledger</SectionBar>
          <div className="sheet content-sheet">
            <ToneFlowBoard network={network} />
          </div>
        </>
      )}

      {perspectives.length > 0 && (
        <>
          <SectionBar>Both sides</SectionBar>
          <div className="perspectives">
            {perspectives.map(([name, text]) => (
              <article key={name} className="sheet perspective">
                <h3>{name}</h3>
                <p>{text}</p>
              </article>
            ))}
          </div>
        </>
      )}

      {summary && (
        <div className="sheet closing-sheet">
          <p>{summary}</p>
        </div>
      )}

      <div className="endbar">
        <button type="button" className="btn btn-brass" onClick={download}>
          <DownloadIcon />
          Download verdict
        </button>
        <button type="button" className="btn btn-paper" onClick={onReset}>
          Start over
        </button>
      </div>
    </section>
  );
}
