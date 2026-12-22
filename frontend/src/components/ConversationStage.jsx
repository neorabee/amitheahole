import ChatView from "./ChatView.jsx";
import ErrorBox from "./ErrorBox.jsx";
import VerdictButton from "./VerdictButton.jsx";

export default function ConversationStage({
  data,
  uploader,
  setUploader,
  analyzing,
  seconds,
  error,
  onAnalyze,
  onBack,
}) {
  const { conversation, speakers } = data;
  return (
    <section className="stage stage--narrow">
      <div className="sheet docket">
        <header className="docket-head">
          <h1 className="docket-title">Review</h1>
          <button type="button" className="btn btn-small btn-paper" onClick={onBack} disabled={analyzing}>
            Back to evidence
          </button>
        </header>

        <ChatView
          messages={conversation}
          leftSpeaker={speakers[0]}
          rightSpeaker={speakers[speakers.length - 1]}
        />

        <fieldset className="identity">
          <legend>Who are you?</legend>
          <div className="identity-options">
            {speakers.map((s) => (
              <label key={s} className={uploader === s ? "identity-option is-selected" : "identity-option"}>
                <input
                  type="radio"
                  name="uploader"
                  checked={uploader === s}
                  onChange={() => setUploader(s)}
                  disabled={analyzing}
                />
                <span className="identity-mark" aria-hidden="true" />
                <span className="identity-name">{s}</span>
              </label>
            ))}
          </div>
        </fieldset>

        <VerdictButton
          analyzing={analyzing}
          seconds={seconds}
          disabled={!uploader}
          onClick={onAnalyze}
        />

        <ErrorBox error={error} />
      </div>
    </section>
  );
}
