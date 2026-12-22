import { useEffect, useState } from "react";
import { extractConversation, analyzeConversation } from "./api.js";
import BrandLogo from "./components/BrandLogo.jsx";
import UploadStage from "./components/UploadStage.jsx";
import ConversationStage from "./components/ConversationStage.jsx";
import VerdictStage from "./components/VerdictStage.jsx";

const STEPS = [
  { numeral: "I", label: "Evidence" },
  { numeral: "II", label: "Review" },
  { numeral: "III", label: "Verdict" },
];

export default function App() {
  const [files, setFiles] = useState([]); // [{ key, file }]
  const [leftName, setLeftName] = useState("Them");
  const [rightName, setRightName] = useState("You");

  const [extracting, setExtracting] = useState(false);
  const [extractError, setExtractError] = useState(null);
  const [extracted, setExtracted] = useState(null); // { conversation, speakers, metadata }
  const [orderInfo, setOrderInfo] = useState(null); // set when timestamps cannot order every image

  const [uploader, setUploader] = useState("");
  const [analyzing, setAnalyzing] = useState(false);
  const [seconds, setSeconds] = useState(0);
  const [analyzeError, setAnalyzeError] = useState(null);
  const [result, setResult] = useState(null);

  useEffect(() => {
    if (!analyzing) return;
    setSeconds(0);
    const timer = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(timer);
  }, [analyzing]);

  // Adding or removing files changes the set of images, so any previous
  // "order required" result is stale. Reordering keeps the same count and
  // therefore keeps the prompt open.
  useEffect(() => {
    setOrderInfo(null);
  }, [files.length]);

  async function handleExtract(orderMode = "auto") {
    setExtracting(true);
    setExtractError(null);
    setAnalyzeError(null);
    setResult(null);
    // Keep a manual-order prompt open during a manual retry so a failed
    // request does not make the user lose the reordered list instructions.
    if (orderMode === "auto") setOrderInfo(null);
    try {
      const data = await extractConversation(
        files.map((f) => f.file),
        leftName.trim() || "Them",
        rightName.trim() || "You",
        orderMode
      );
      if (data && data.needs_order) {
        setExtracted(null);
        setOrderInfo(data.ordering || { method: "manual_required", images: [] });
        return;
      }
      setOrderInfo(null);
      setExtracted(data);
      // The backend may have sorted by timestamps. Mirror that order in the
      // upload list so "Back to evidence" shows the same chronological order.
      const order = data.metadata && data.metadata.ordering && data.metadata.ordering.order;
      if (Array.isArray(order) && order.length === files.length) {
        setFiles((prev) => {
          if (prev.length !== order.length) return prev;
          const next = order.map((idx) => prev[idx - 1]);
          return next.every(Boolean) ? next : prev;
        });
      }
      const speakers = data.speakers || [];
      setUploader(speakers[speakers.length - 1] || "");
    } catch (err) {
      setExtracted(null);
      setExtractError(err);
    } finally {
      setExtracting(false);
    }
  }

  async function handleAnalyze() {
    setAnalyzing(true);
    setAnalyzeError(null);
    setResult(null);
    try {
      const data = await analyzeConversation(
        extracted.conversation,
        extracted.speakers,
        uploader
      );
      setResult(data);
    } catch (err) {
      setAnalyzeError(err);
    } finally {
      setAnalyzing(false);
    }
  }

  function handleBackToEvidence() {
    setExtracted(null);
    setResult(null);
    setAnalyzeError(null);
  }

  function handleReset() {
    files.forEach((f) => URL.revokeObjectURL(f.url));
    setFiles([]);
    setLeftName("Them");
    setRightName("You");
    setExtracted(null);
    setExtractError(null);
    setOrderInfo(null);
    setUploader("");
    setAnalyzeError(null);
    setResult(null);
  }

  const step = result ? 3 : extracted ? 2 : 1;

  return (
    <div className={`page page--stage-${step}`}>
      <header className="masthead">
        <div className="masthead-inner">
          <BrandLogo />
          <ol className="steps" aria-label="Case progress">
            {STEPS.map((s, i) => (
              <li
                key={s.label}
                className={step === i + 1 ? "step is-active" : step > i + 1 ? "step is-done" : "step"}
                aria-current={step === i + 1 ? "step" : undefined}
              >
                <span className="step-numeral">{s.numeral}</span>
                <span className="step-label">{s.label}</span>
              </li>
            ))}
          </ol>
        </div>
      </header>

      <main className="shell">
        {step === 1 && (
          <UploadStage
            files={files}
            setFiles={setFiles}
            leftName={leftName}
            setLeftName={setLeftName}
            rightName={rightName}
            setRightName={setRightName}
            extracting={extracting}
            error={extractError}
            orderInfo={orderInfo}
            onExtract={() => handleExtract("auto")}
            onExtractManual={() => handleExtract("manual")}
          />
        )}

        {step === 2 && extracted && (
          <ConversationStage
            data={extracted}
            uploader={uploader}
            setUploader={setUploader}
            analyzing={analyzing}
            seconds={seconds}
            error={analyzeError}
            onAnalyze={handleAnalyze}
            onBack={handleBackToEvidence}
          />
        )}

        {step === 3 && extracted && result && (
          <VerdictStage
            result={result}
            conversation={extracted.conversation}
            speakers={extracted.speakers}
            onReset={handleReset}
          />
        )}
      </main>
    </div>
  );
}
