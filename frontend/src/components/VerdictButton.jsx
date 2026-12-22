export default function VerdictButton({ analyzing, seconds, disabled, onClick }) {
  return (
    <button
      type="button"
      className={`verdict-btn${analyzing ? " is-working" : ""}`}
      onClick={onClick}
      disabled={disabled || analyzing}
      aria-label={analyzing ? "Deliberating on the verdict" : "Deliver verdict"}
    >
      <svg
        className="verdict-scene"
        viewBox="0 -12 280 202"
        aria-hidden="true"
        focusable="false"
      >
        <defs>
          <linearGradient id="vb-handle" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#e0a15d" />
            <stop offset="0.5" stopColor="#b06b36" />
            <stop offset="1" stopColor="#6e3c1d" />
          </linearGradient>
          <linearGradient id="vb-head" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#a45f31" />
            <stop offset="0.45" stopColor="#753f1e" />
            <stop offset="1" stopColor="#472312" />
          </linearGradient>
          <linearGradient id="vb-brass" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#f3d180" />
            <stop offset="0.48" stopColor="#c9963f" />
            <stop offset="1" stopColor="#7e5622" />
          </linearGradient>
          <linearGradient id="vb-top" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#d39a59" />
            <stop offset="1" stopColor="#a56a37" />
          </linearGradient>
          <linearGradient id="vb-front" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0" stopColor="#8d5229" />
            <stop offset="0.55" stopColor="#6b3a1c" />
            <stop offset="1" stopColor="#482412" />
          </linearGradient>
          <linearGradient id="vb-side" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0" stopColor="#572d16" />
            <stop offset="1" stopColor="#2d150b" />
          </linearGradient>
        </defs>

        <ellipse cx="176" cy="172" rx="102" ry="9" fill="rgba(0,0,0,0.45)" />

        <g className="vb-bench">
          {/* base */}
          <rect x="112" y="153" width="142" height="14" fill="url(#vb-front)" stroke="#190b06" strokeWidth="2.5" />
          <polygon points="104,145 246,145 254,153 112,153" fill="url(#vb-top)" stroke="#190b06" strokeWidth="2.5" strokeLinejoin="round" />
          <polygon points="104,145 112,153 112,167 104,159" fill="url(#vb-side)" stroke="#190b06" strokeWidth="2.5" strokeLinejoin="round" />
          <path d="M118 160h128" fill="none" stroke="rgba(20,8,3,0.45)" strokeWidth="1.5" />

          {/* striking block */}
          <rect x="130" y="127" width="120" height="20" fill="url(#vb-front)" stroke="#190b06" strokeWidth="2.5" />
          <polygon points="118,115 238,115 250,127 130,127" fill="url(#vb-top)" stroke="#190b06" strokeWidth="2.5" strokeLinejoin="round" />
          <polygon points="118,115 130,127 130,147 118,135" fill="url(#vb-side)" stroke="#190b06" strokeWidth="2.5" strokeLinejoin="round" />
          <path d="M128 121.5 240 121.5" fill="none" stroke="rgba(255,220,160,0.35)" strokeWidth="1.5" />

          <rect x="164" y="131.5" width="52" height="10" fill="url(#vb-brass)" stroke="#432a12" strokeWidth="1.2" />
          <circle cx="169.5" cy="136.5" r="1.5" fill="#432a12" />
          <circle cx="210.5" cy="136.5" r="1.5" fill="#432a12" />
        </g>

        <g className="vb-impact">
          <path d="M156 104 147 88" fill="none" stroke="#f6d88e" strokeWidth="3.2" strokeLinecap="round" />
          <path d="M164 101 166 82" fill="none" stroke="#f6d88e" strokeWidth="3.2" strokeLinecap="round" />
          <path d="M173 104 189 91" fill="none" stroke="#f6d88e" strokeWidth="3.2" strokeLinecap="round" />
          <path d="M148 111 129 106" fill="none" stroke="#e8b65c" strokeWidth="2.8" strokeLinecap="round" />
          <polygon points="140,97 146,92 148,99" fill="#e8b65c" />
          <polygon points="177,94 184,96 179,101" fill="#e8b65c" />
          <polygon points="169,109 174,112 168,114" fill="#f6d88e" />
        </g>

        <g transform="translate(36 102)">
          <g className="vb-gavel">
            <path d="M0 0 136 -23" fill="none" stroke="#190b06" strokeWidth="16" strokeLinecap="round" />
            <path d="M0 0 136 -23" fill="none" stroke="url(#vb-handle)" strokeWidth="10.5" strokeLinecap="round" />
            <path d="M10 -2 126 -23" fill="none" stroke="rgba(255,224,170,0.4)" strokeWidth="2" strokeLinecap="round" />

            <line x1="122" y1="-20.5" x2="133" y2="-22.4" stroke="#190b06" strokeWidth="16" strokeLinecap="butt" />
            <line x1="123" y1="-20.5" x2="132" y2="-22" stroke="url(#vb-brass)" strokeWidth="10.5" strokeLinecap="butt" />

            <g transform="translate(140 -22) rotate(80)">
              <rect x="-36" y="-20" width="72" height="40" rx="8" fill="url(#vb-head)" stroke="#190b06" strokeWidth="3" />
              <rect x="-29" y="-20" width="5.5" height="40" fill="url(#vb-brass)" stroke="#190b06" strokeWidth="1.4" />
              <rect x="23.5" y="-20" width="5.5" height="40" fill="url(#vb-brass)" stroke="#190b06" strokeWidth="1.4" />
              <line x1="-18" y1="-20" x2="-18" y2="20" stroke="rgba(25,11,6,0.55)" strokeWidth="2" />
              <line x1="18" y1="-20" x2="18" y2="20" stroke="rgba(25,11,6,0.55)" strokeWidth="2" />
              <rect x="-15" y="-14" width="30" height="4.5" rx="2" fill="rgba(255,218,160,0.3)" />
            </g>

            <circle cx="0" cy="0" r="9" fill="#190b06" />
            <circle cx="0" cy="0" r="6.2" fill="url(#vb-brass)" />
          </g>
        </g>
      </svg>

      <span className="verdict-btn-copy" aria-live="polite">
        <span className="verdict-btn-label">{analyzing ? "Deliberating" : "Deliver verdict"}</span>
        {analyzing && (
          <span className="verdict-btn-timer" aria-hidden="true">
            {seconds}s
          </span>
        )}
      </span>
    </button>
  );
}
