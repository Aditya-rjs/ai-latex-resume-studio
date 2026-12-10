import { useRef, useState } from "react";
import {
  Check,
  ChevronDown,
  ChevronUp,
  FileText,
  Loader2,
  Sparkles,
  Trash2,
  Upload,
  Zap,
} from "lucide-react";
import type { JdStats, TokenUsage } from "../types/api";

export type TailorStage = "compacting" | "ai" | "compiling" | null;

interface JdInputPanelProps {
  jdText: string;
  jdFile: File | null;
  hasBaseTex: boolean;
  isTailoring: boolean;
  tailorStage: TailorStage;
  tailorError: string | null;
  lastUsage: TokenUsage | null;
  lastCached: boolean | null;
  lastJdStats: JdStats | null;
  lastCompactedJd: string | null;
  onJdTextChange: (value: string) => void;
  onJdFileChange: (file: File | null) => void;
  onTailor: () => void;
}

const ACCEPT_ATTR = ".txt,.md,.pdf,.docx,.jpg,.jpeg,.png";

export function JdInputPanel({
  jdText,
  jdFile,
  hasBaseTex,
  isTailoring,
  tailorStage,
  tailorError,
  lastUsage,
  lastCached,
  lastJdStats,
  lastCompactedJd,
  onJdTextChange,
  onJdFileChange,
  onTailor,
}: JdInputPanelProps) {
  const [isDragging, setIsDragging] = useState(false);
  const [showCompacted, setShowCompacted] = useState(false);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const canTailor = hasBaseTex && !isTailoring && (Boolean(jdText.trim()) || jdFile !== null);

  const handleDrop = (event: React.DragEvent<HTMLDivElement>) => {
    event.preventDefault();
    setIsDragging(false);
    const dropped = event.dataTransfer.files?.[0];
    if (dropped) {
      onJdFileChange(dropped);
    }
  };

  return (
    <section className="jd-section">
      <div className="section-header">
        <div className="section-title">
          <FileText size={14} color="#10b981" />
          Job Description Input
        </div>
        <button
          type="button"
          className="btn btn-primary btn-sm"
          disabled={!canTailor}
          onClick={onTailor}
          title={
            hasBaseTex
              ? "Tailor locked base_tex against compacted JD"
              : "Save your Base LaTeX first"
          }
        >
          {isTailoring ? (
            <>
              <Loader2 size={14} className="spin" />
              Tailoring...
            </>
          ) : (
            <>
              <Sparkles size={14} />
              Tailor Resume
            </>
          )}
        </button>
      </div>

      <div
        className={`dropzone ${isDragging ? "dragging" : ""}`}
        onClick={() => inputRef.current?.click()}
        onDragOver={(event) => {
          event.preventDefault();
          setIsDragging(true);
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={handleDrop}
      >
        <input
          ref={inputRef}
          type="file"
          accept={ACCEPT_ATTR}
          hidden
          onChange={(event) => {
            const file = event.target.files?.[0] ?? null;
            onJdFileChange(file);
            event.target.value = "";
          }}
        />
        <div style={{ display: "flex", alignItems: "center", gap: 8, minWidth: 0 }}>
          <Upload size={15} color="#22d3ee" style={{ flexShrink: 0 }} />
          <span
            style={{
              fontSize: 12.5,
              color: jdFile ? "#f8fafc" : "#94a3b8",
              overflow: "hidden",
              textOverflow: "ellipsis",
              whiteSpace: "nowrap",
            }}
          >
            {jdFile
              ? `${jdFile.name} (${Math.max(1, Math.round(jdFile.size / 1024))} KB)`
              : "Drop or select JD file (.txt, .pdf, .docx, .jpg, .png)"}
          </span>
        </div>
        {jdFile && (
          <button
            type="button"
            className="btn btn-sm"
            aria-label="Remove uploaded JD file"
            onClick={(event) => {
              event.stopPropagation();
              onJdFileChange(null);
            }}
          >
            <Trash2 size={12} />
          </button>
        )}
      </div>

      <textarea
        className="jd-textarea"
        placeholder="Or paste raw job description text here... (EEO, perks & fluff are stripped locally before calling AI)"
        value={jdText}
        onChange={(event) => onJdTextChange(event.target.value)}
      />

      {tailorStage && (
        <div className="pipeline-stepper" aria-live="polite">
          <span
            className={`step-chip ${
              tailorStage === "compacting" ? "active" : "done"
            }`}
          >
            {tailorStage === "compacting" ? (
              <span className="pulse-dot" />
            ) : (
              <Check size={12} />
            )}
            1. Compact JD
          </span>
          <span style={{ color: "#475569" }}>→</span>
          <span
            className={`step-chip ${
              tailorStage === "ai"
                ? "active"
                : tailorStage === "compiling"
                  ? "done"
                  : ""
            }`}
          >
            {tailorStage === "ai" ? (
              <span className="pulse-dot" />
            ) : tailorStage === "compiling" ? (
              <Check size={12} />
            ) : null}
            2. AI Tailor
          </span>
          <span style={{ color: "#475569" }}>→</span>
          <span className={`step-chip ${tailorStage === "compiling" ? "active" : ""}`}>
            {tailorStage === "compiling" && <span className="pulse-dot" />}
            3. Fit 1-Page PDF
          </span>
        </div>
      )}

      {tailorError && (
        <div
          className="alert-banner alert-error"
          style={{ margin: 0, padding: "6px 10px" }}
        >
          <span>{tailorError}</span>
        </div>
      )}

      {(lastJdStats || lastUsage) && (
        <div className="telemetry-strip">
          {lastCached !== null && (
            <span className={`pill ${lastCached ? "pill-emerald" : "pill-cyan"}`}>
              <Zap size={12} />
              {lastCached
                ? "SHA-256 Cache Hit · 0 AI Tokens"
                : `AI Used ${lastUsage?.total_tokens.toLocaleString() ?? 0} tokens`}
            </span>
          )}
          {lastJdStats && (
            <span className="pill">
              Compacted {lastJdStats.original_chars.toLocaleString()} →{" "}
              {lastJdStats.compacted_chars.toLocaleString()} chars (-
              {lastJdStats.reduction_pct}%)
            </span>
          )}
          {lastCompactedJd && (
            <button
              type="button"
              className="btn btn-sm"
              style={{ marginLeft: "auto" }}
              onClick={() => setShowCompacted((prev) => !prev)}
            >
              {showCompacted ? <ChevronUp size={12} /> : <ChevronDown size={12} />}
              {showCompacted ? "Hide Compacted JD" : "Inspect Compacted JD"}
            </button>
          )}
        </div>
      )}

      {showCompacted && lastCompactedJd && (
        <pre
          style={{
            margin: 0,
            maxHeight: 120,
            overflow: "auto",
            padding: 8,
            borderRadius: 8,
            background: "#050914",
            border: "1px solid rgba(148, 163, 184, 0.16)",
            fontSize: 11,
            lineHeight: 1.45,
            whiteSpace: "pre-wrap",
            color: "#cbd5e1",
          }}
        >
          {lastCompactedJd}
        </pre>
      )}
    </section>
  );
}
