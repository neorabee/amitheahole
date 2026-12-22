import { useEffect, useRef, useState } from "react";
import ErrorBox from "./ErrorBox.jsx";

let counter = 0;

function MoveIcon({ direction }) {
  return (
    <svg viewBox="0 0 16 16" aria-hidden="true">
      <path
        d={direction === "up" ? "M8 2 3 7h3v7h4V7h3L8 2Z" : "M8 14 3 9h3V2h4v7h3L8 14Z"}
        fill="currentColor"
      />
    </svg>
  );
}

export default function UploadStage({
  files,
  setFiles,
  leftName,
  setLeftName,
  rightName,
  setRightName,
  extracting,
  error,
  orderInfo,
  onExtract,
  onExtractManual,
}) {
  const input = useRef(null);
  const noticeRef = useRef(null);
  const [drag, setDrag] = useState(false);
  const orderRequired = Boolean(orderInfo);

  useEffect(() => {
    if (orderRequired) {
      noticeRef.current?.scrollIntoView({ block: "center" });
    }
  }, [orderRequired]);

  function add(list) {
    const picked = Array.from(list)
      .filter((f) => f.type.startsWith("image/"))
      .map((file) => ({
        key: `${file.name}-${counter++}`,
        file,
        url: URL.createObjectURL(file),
      }));
    if (picked.length) setFiles((prev) => [...prev, ...picked]);
  }

  function remove(i) {
    setFiles((prev) => {
      URL.revokeObjectURL(prev[i].url);
      return prev.filter((_, k) => k !== i);
    });
  }

  function move(i, d) {
    setFiles((prev) => {
      const next = [...prev];
      const target = i + d;
      if (target < 0 || target >= next.length) return prev;
      [next[i], next[target]] = [next[target], next[i]];
      return next;
    });
  }

  function openPicker() {
    if (!extracting) input.current.click();
  }

  return (
    <section className="stage stage--narrow">
      <div className="sheet docket">
        <header className="docket-head">
          <h1 className="docket-title">Evidence</h1>
        </header>

        <div
          className={`dropzone${drag ? " is-over" : ""}`}
          role="button"
          tabIndex={0}
          aria-label="Add chat screenshots"
          onClick={openPicker}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") {
              e.preventDefault();
              openPicker();
            }
          }}
          onDragOver={(e) => {
            e.preventDefault();
            setDrag(true);
          }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDrag(false);
            add(e.dataTransfer.files);
          }}
        >
          <svg className="dropzone-icon" viewBox="0 0 72 72" aria-hidden="true">
            <rect x="6" y="10" width="60" height="46" fill="none" stroke="currentColor" strokeWidth="3" />
            <path d="M6 24h60M20 18h8M34 18h8" fill="none" stroke="currentColor" strokeWidth="3" />
            <path d="M36 30v16M28 38h16" fill="none" stroke="currentColor" strokeWidth="4" />
            <path d="M22 64h28" fill="none" stroke="currentColor" strokeWidth="3" />
          </svg>
          <span className="dropzone-main">Drop screenshots</span>
          <span className="dropzone-browse">Browse files</span>
          <input
            ref={input}
            type="file"
            accept="image/*"
            multiple
            hidden
            onChange={(e) => {
              add(e.target.files);
              e.target.value = "";
            }}
          />
        </div>

        {orderRequired && (
          <div className="order-callout" role="status" ref={noticeRef}>
            <span className="order-callout-mark" aria-hidden="true">!</span>
            <div className="order-callout-copy">
              <strong>Order the screenshots</strong>
              <p>
                Timestamps could not put every screenshot in a clear order. Put them oldest first, then extract.
              </p>
            </div>
          </div>
        )}

        {files.length > 0 && (
          <ol className="exhibits">
            {files.map((f, i) => (
              <li key={f.key} className="exhibit">
                <span className="exhibit-no">{String(i + 1).padStart(2, "0")}</span>
                <img className="exhibit-thumb" src={f.url} alt="" />
                <span className="exhibit-name">{f.file.name}</span>
                <div className="exhibit-actions">
                  <button
                    type="button"
                    className="icon-btn"
                    onClick={() => move(i, -1)}
                    disabled={i === 0}
                    aria-label={`Move ${f.file.name} up`}
                    title="Move up"
                  >
                    <MoveIcon direction="up" />
                  </button>
                  <button
                    type="button"
                    className="icon-btn"
                    onClick={() => move(i, 1)}
                    disabled={i === files.length - 1}
                    aria-label={`Move ${f.file.name} down`}
                    title="Move down"
                  >
                    <MoveIcon direction="down" />
                  </button>
                  <button
                    type="button"
                    className="text-btn text-btn--danger"
                    onClick={() => remove(i)}
                    aria-label={`Remove ${f.file.name}`}
                  >
                    Remove
                  </button>
                </div>
              </li>
            ))}
          </ol>
        )}

        <div className="fields">
          <label className="field">
            <span>Person on the left</span>
            <input
              type="text"
              value={leftName}
              onChange={(e) => setLeftName(e.target.value)}
              autoComplete="off"
            />
          </label>
          <label className="field">
            <span>Person on the right (you)</span>
            <input
              type="text"
              value={rightName}
              onChange={(e) => setRightName(e.target.value)}
              autoComplete="off"
            />
          </label>
        </div>

        <ErrorBox error={error} />

        <div className="form-actions">
          <button
            type="button"
            className="btn btn-brass"
            onClick={orderRequired ? onExtractManual : onExtract}
            disabled={files.length === 0 || extracting}
          >
            {extracting
              ? "Extracting"
              : orderRequired
                ? "Extract in this order"
                : "Extract conversation"}
          </button>
        </div>
      </div>
    </section>
  );
}
