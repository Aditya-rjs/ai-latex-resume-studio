import { useEffect, useRef, useState } from "react";
import * as pdfjsLib from "pdfjs-dist";
import {
  CheckCircle2,
  Download,
  FileWarning,
  Loader2,
  Minimize2,
  Play,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { CompileConsoleDrawer } from "./CompileConsoleDrawer";

pdfjsLib.GlobalWorkerOptions.workerSrc = new URL(
  "pdfjs-dist/build/pdf.worker.min.mjs",
  import.meta.url
).toString();

interface PdfPreviewPaneProps {
  pdfBytes: Uint8Array | null;
  hasWorkingTex: boolean;
  isCompiling: boolean;
  compileSuccess: boolean | null;
  compileLog: string;
  compileErrors: string[];
  compileDurationMs: number | null;
  consoleOpen: boolean;
  onToggleConsole: () => void;
  onRecompile: () => void;
  onFitOnePage: () => void;
  onDownloadPdf: () => void;
}

export function PdfPreviewPane({
  pdfBytes,
  hasWorkingTex,
  isCompiling,
  compileSuccess,
  compileLog,
  compileErrors,
  compileDurationMs,
  consoleOpen,
  onToggleConsole,
  onRecompile,
  onFitOnePage,
  onDownloadPdf,
}: PdfPreviewPaneProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const [scale, setScale] = useState(1.15);
  const [pageCount, setPageCount] = useState(0);
  const [renderError, setRenderError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    const container = containerRef.current;
    if (!container) return;

    if (!pdfBytes || pdfBytes.length === 0) {
      container.innerHTML = "";
      setPageCount(0);
      setRenderError(null);
      return;
    }

    const renderPdf = async () => {
      try {
        setRenderError(null);
        // Copy bytes so pdf.js worker transfer cannot detach state buffer used for Download.
        const loadingTask = pdfjsLib.getDocument({ data: new Uint8Array(pdfBytes) });
        const pdfDoc = await loadingTask.promise;
        if (cancelled) return;

        setPageCount(pdfDoc.numPages);
        container.innerHTML = "";
        const dpr = window.devicePixelRatio || 1;

        for (let pageNum = 1; pageNum <= pdfDoc.numPages; pageNum += 1) {
          const page = await pdfDoc.getPage(pageNum);
          if (cancelled) return;

          const viewport = page.getViewport({ scale });
          const card = document.createElement("div");
          card.className = "pdf-page-card";

          const canvas = document.createElement("canvas");
          const context = canvas.getContext("2d");
          if (!context) continue;

          canvas.width = Math.floor(viewport.width * dpr);
          canvas.height = Math.floor(viewport.height * dpr);
          canvas.style.width = `${Math.floor(viewport.width)}px`;
          canvas.style.height = `${Math.floor(viewport.height)}px`;

          card.appendChild(canvas);
          container.appendChild(card);

          await page.render({
            canvasContext: context,
            viewport,
            transform: dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : undefined,
          }).promise;
        }
      } catch (err) {
        if (!cancelled) {
          setRenderError(
            err instanceof Error ? err.message : "Failed to render compiled PDF."
          );
        }
      }
    };

    void renderPdf();
    return () => {
      cancelled = true;
    };
  }, [pdfBytes, scale]);

  return (
    <div className="pane-right">
      <div className="pane-toolbar">
        <div style={{ display: "flex", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
          <button
            type="button"
            className="btn btn-indigo btn-sm"
            disabled={!hasWorkingTex || isCompiling}
            onClick={onRecompile}
            title="Compile working_tex locally with Tectonic (0 AI tokens)"
          >
            {isCompiling ? (
              <>
                <Loader2 size={14} className="spin" />
                Compiling...
              </>
            ) : (
              <>
                <Play size={14} />
                Recompile
              </>
            )}
          </button>

          <button
            type="button"
            className={`btn btn-sm ${pageCount > 1 ? "btn-glow-amber" : ""}`}
            disabled={!hasWorkingTex || isCompiling}
            onClick={onFitOnePage}
            title="Tighten LaTeX spacing locally to fit on 1 page (0 AI tokens, preserves all keywords)"
          >
            <Minimize2 size={14} />
            Fit 1 Page
          </button>

          <button
            type="button"
            className="btn btn-sm"
            disabled={!pdfBytes || isCompiling}
            onClick={onDownloadPdf}
          >
            <Download size={14} />
            Download PDF
          </button>

          {compileSuccess === true && (
            <span className={`pill ${pageCount > 1 ? "pill-amber" : "pill-emerald"}`}>
              <CheckCircle2 size={12} />
              Compiled{compileDurationMs !== null ? ` in ${compileDurationMs}ms` : ""}
              {pageCount > 0 ? ` · ${pageCount}p` : ""}
            </span>
          )}

          {compileSuccess === false && (
            <span className="pill pill-rose">
              <FileWarning size={12} />
              Compile Failed
            </span>
          )}
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
          <button
            type="button"
            className="btn btn-sm"
            aria-label="Zoom out"
            onClick={() => setScale((s) => Math.max(0.6, Number((s - 0.15).toFixed(2))))}
          >
            <ZoomOut size={13} />
          </button>
          <span style={{ fontSize: 12, color: "#94a3b8", minWidth: 42, textAlign: "center" }}>
            {Math.round(scale * 100)}%
          </span>
          <button
            type="button"
            className="btn btn-sm"
            aria-label="Zoom in"
            onClick={() => setScale((s) => Math.min(2.2, Number((s + 0.15).toFixed(2))))}
          >
            <ZoomIn size={13} />
          </button>
        </div>
      </div>

      <div className="pdf-viewport">
        {renderError && (
          <div className="alert-banner alert-error" style={{ margin: 0 }}>
            <span>PDF Viewer Error: {renderError}</span>
          </div>
        )}

        {isCompiling && (
          <div className="pdf-shimmer-card" aria-live="polite">
            <div style={{ display: "flex", alignItems: "center", gap: 8, color: "#a5b4fc", fontSize: 13, fontWeight: 600 }}>
              <Loader2 size={15} className="spin" />
              Compiling LaTeX → 1-Page PDF...
            </div>
            <div className="shimmer-bar" style={{ width: "42%", height: 18, marginTop: 6 }} />
            <div className="shimmer-bar" style={{ width: "70%" }} />
            <div className="shimmer-bar" style={{ width: "92%", marginTop: 12 }} />
            <div className="shimmer-bar" style={{ width: "86%" }} />
            <div className="shimmer-bar" style={{ width: "78%" }} />
            <div className="shimmer-bar" style={{ width: "90%", marginTop: 14 }} />
            <div className="shimmer-bar" style={{ width: "82%" }} />
            <div className="shimmer-bar" style={{ width: "68%" }} />
          </div>
        )}

        {!pdfBytes && !isCompiling && (
          <div className="pdf-empty">
            <Play size={28} color="#6366f1" />
            <div style={{ fontSize: 14, fontWeight: 600, color: "#e2e8f0" }}>
              Live PDF Preview
            </div>
            <p style={{ margin: 0, fontSize: 12.5, lineHeight: 1.5 }}>
              Click <strong>Recompile</strong> to compile your{" "}
              <code>working_tex</code> locally with Tectonic, or tailor your Base LaTeX
              against a Job Description first.
            </p>
          </div>
        )}

        <div
          ref={containerRef}
          style={{
            display: pdfBytes && !isCompiling ? "flex" : "none",
            flexDirection: "column",
            alignItems: "center",
            gap: 16,
          }}
        />
      </div>

      <CompileConsoleDrawer
        isOpen={consoleOpen}
        log={compileLog}
        errors={compileErrors}
        success={compileSuccess}
        onToggle={onToggleConsole}
      />
    </div>
  );
}
