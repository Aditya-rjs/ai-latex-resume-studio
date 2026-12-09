import { useCallback, useEffect, useRef, useState } from "react";
import {
  fetchBaseTex,
  fetchHealth,
  fetchWorkingTex,
  recompileWorkingTex,
  saveBaseTex,
  saveWorkingTex,
  tailorResume,
} from "./api/client";
import { BaseLatexModal } from "./components/BaseLatexModal";
import { JdInputPanel } from "./components/JdInputPanel";
import { LatexEditorPane } from "./components/LatexEditorPane";
import { PdfPreviewPane } from "./components/PdfPreviewPane";
import { TopBar } from "./components/TopBar";
import type { JdStats, ModelOption, TokenUsage } from "./types/api";

const FALLBACK_MODELS: ModelOption[] = [
  {
    id: "gemini-4-hydrogen",
    label: "Gemini 4 Hydrogen (Balanced Default)",
    description: "Fast, balanced frontier intelligence.",
  },
  {
    id: "gemini-3.8-flash",
    label: "Gemini 3.8 Flash (High Speed)",
    description: "Ultra-fast Flash model.",
  },
  {
    id: "gemini-4-neon",
    label: "Gemini 4 Neon (Frontier Fast)",
    description: "Frontier intelligence with rapid completion.",
  },
  {
    id: "gemini-4-carbon",
    label: "Gemini 4 Carbon (Deep Reasoning)",
    description: "Strongest reasoning model.",
  },
];

function decodeBase64ToBytes(b64: string): Uint8Array {
  const binary = atob(b64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes;
}

export function App() {
  const [baseTex, setBaseTex] = useState("");
  const [baseUpdatedAt, setBaseUpdatedAt] = useState<string | null>(null);
  const [hasBaseTex, setHasBaseTex] = useState(false);

  const [workingTex, setWorkingTex] = useState("");
  const [isDirtySinceCompile, setIsDirtySinceCompile] = useState(false);

  const [models, setModels] = useState<ModelOption[]>(FALLBACK_MODELS);
  const [selectedModel, setSelectedModel] = useState("gemini-4-hydrogen");
  const [tectonicAvailable, setTectonicAvailable] = useState<boolean | null>(null);
  const [geminiConfigured, setGeminiConfigured] = useState<boolean | null>(null);

  const [baseModalOpen, setBaseModalOpen] = useState(false);
  const [isSavingBase, setIsSavingBase] = useState(false);
  const [baseSaveError, setBaseSaveError] = useState<string | null>(null);

  const [jdText, setJdText] = useState("");
  const [jdFile, setJdFile] = useState<File | null>(null);
  const [isTailoring, setIsTailoring] = useState(false);
  const [tailorError, setTailorError] = useState<string | null>(null);
  const [lastUsage, setLastUsage] = useState<TokenUsage | null>(null);
  const [lastCached, setLastCached] = useState<boolean | null>(null);
  const [lastJdStats, setLastJdStats] = useState<JdStats | null>(null);
  const [lastCompactedJd, setLastCompactedJd] = useState<string | null>(null);

  const [isCompiling, setIsCompiling] = useState(false);
  const [pdfBytes, setPdfBytes] = useState<Uint8Array | null>(null);
  const [compileSuccess, setCompileSuccess] = useState<boolean | null>(null);
  const [compileLog, setCompileLog] = useState("");
  const [compileErrors, setCompileErrors] = useState<string[]>([]);
  const [compileDurationMs, setCompileDurationMs] = useState<number | null>(null);
  const [consoleOpen, setConsoleOpen] = useState(false);

  const [leftWidthPct, setLeftWidthPct] = useState(50);
  const [isResizing, setIsResizing] = useState(false);
  const workspaceRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const loadInitial = async () => {
      try {
        const [health, baseData, workingData] = await Promise.all([
          fetchHealth(),
          fetchBaseTex(),
          fetchWorkingTex(),
        ]);

        if (health.models.length > 0) {
          setModels(health.models);
        }
        setSelectedModel(health.default_model);
        setTectonicAvailable(health.tectonic_available);
        setGeminiConfigured(health.gemini_configured);

        setBaseTex(baseData.base_tex);
        setBaseUpdatedAt(baseData.updated_at);
        setHasBaseTex(baseData.has_base_tex);

        if (workingData.working_tex.trim()) {
          setWorkingTex(workingData.working_tex);
        } else if (baseData.has_base_tex) {
          setWorkingTex(baseData.base_tex);
        } else {
          setBaseModalOpen(true);
        }
      } catch (err) {
        setTailorError(
          err instanceof Error
            ? `Failed to connect to backend API: ${err.message}`
            : "Failed to connect to backend API."
        );
      }
    };

    void loadInitial();
  }, []);

  useEffect(() => {
    if (!isResizing) return;

    const handleMouseMove = (event: MouseEvent) => {
      const container = workspaceRef.current;
      if (!container) return;
      const rect = container.getBoundingClientRect();
      const pct = ((event.clientX - rect.left) / rect.width) * 100;
      setLeftWidthPct(Math.min(70, Math.max(30, pct)));
    };

    const handleMouseUp = () => setIsResizing(false);

    window.addEventListener("mousemove", handleMouseMove);
    window.addEventListener("mouseup", handleMouseUp);
    return () => {
      window.removeEventListener("mousemove", handleMouseMove);
      window.removeEventListener("mouseup", handleMouseUp);
    };
  }, [isResizing]);

  const handleRecompile = useCallback(
    async (texOverride?: string) => {
      const source = texOverride ?? workingTex;
      if (!source.trim()) return;

      setIsCompiling(true);
      try {
        const result = await recompileWorkingTex(source);
        setCompileSuccess(result.success);
        setCompileLog(result.log);
        setCompileErrors(result.errors);
        setCompileDurationMs(result.duration_ms);
        setIsDirtySinceCompile(false);

        if (result.success && result.pdf_base64) {
          setPdfBytes(decodeBase64ToBytes(result.pdf_base64));
        } else {
          setConsoleOpen(true);
        }
      } catch (err) {
        const msg = err instanceof Error ? err.message : "Compile request failed.";
        setCompileSuccess(false);
        setCompileErrors([msg]);
        setCompileLog(msg);
        setConsoleOpen(true);
      } finally {
        setIsCompiling(false);
      }
    },
    [workingTex]
  );

  const handleSaveBaseTex = async (newBaseTex: string) => {
    setIsSavingBase(true);
    setBaseSaveError(null);
    try {
      const saved = await saveBaseTex(newBaseTex);
      setBaseTex(saved.base_tex);
      setBaseUpdatedAt(saved.updated_at);
      setHasBaseTex(saved.has_base_tex);

      if (!workingTex.trim()) {
        setWorkingTex(saved.base_tex);
      }
      setBaseModalOpen(false);
    } catch (err) {
      setBaseSaveError(err instanceof Error ? err.message : "Failed to save Base LaTeX.");
    } finally {
      setIsSavingBase(false);
    }
  };

  const handleTailor = async () => {
    if (!hasBaseTex) {
      setBaseModalOpen(true);
      return;
    }
    setIsTailoring(true);
    setTailorError(null);
    try {
      const result = await tailorResume({
        jdText,
        jdFile,
        modelId: selectedModel,
      });
      setWorkingTex(result.working_tex);
      setIsDirtySinceCompile(true);
      setLastUsage(result.usage);
      setLastCached(result.cached);
      setLastJdStats(result.jd_stats);
      setLastCompactedJd(result.compacted_jd);

      // Auto-compile locally with Tectonic (never calls AI) if available
      if (tectonicAvailable !== false) {
        await handleRecompile(result.working_tex);
      }
    } catch (err) {
      setTailorError(err instanceof Error ? err.message : "Tailoring failed.");
    } finally {
      setIsTailoring(false);
    }
  };

  const handleResetToBase = () => {
    if (!baseTex) return;
    setWorkingTex(baseTex);
    setIsDirtySinceCompile(true);
    void saveWorkingTex(baseTex).catch(() => {
      // Non-fatal if offline; local editor state still reflects baseTex.
    });
  };

  const handleDownloadPdf = () => {
    if (!pdfBytes) return;
    const blob = new Blob([new Uint8Array(pdfBytes)], { type: "application/pdf" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = "tailored-resume.pdf";
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="app-shell">
      <TopBar
        hasBaseTex={hasBaseTex}
        baseUpdatedAt={baseUpdatedAt}
        selectedModel={selectedModel}
        models={models}
        tectonicAvailable={tectonicAvailable}
        geminiConfigured={geminiConfigured}
        onModelChange={setSelectedModel}
        onOpenBaseModal={() => {
          setBaseSaveError(null);
          setBaseModalOpen(true);
        }}
      />

      <main className="workspace-grid" ref={workspaceRef}>
        <div className="pane-left" style={{ width: `${leftWidthPct}%` }}>
          <JdInputPanel
            jdText={jdText}
            jdFile={jdFile}
            hasBaseTex={hasBaseTex}
            isTailoring={isTailoring}
            tailorError={tailorError}
            lastUsage={lastUsage}
            lastCached={lastCached}
            lastJdStats={lastJdStats}
            lastCompactedJd={lastCompactedJd}
            onJdTextChange={setJdText}
            onJdFileChange={setJdFile}
            onTailor={() => void handleTailor()}
          />

          <LatexEditorPane
            workingTex={workingTex}
            hasBaseTex={hasBaseTex}
            isDirtySinceCompile={isDirtySinceCompile}
            onChange={(value) => {
              setWorkingTex(value);
              setIsDirtySinceCompile(true);
            }}
            onResetToBase={handleResetToBase}
            onRecompileShortcut={() => void handleRecompile()}
          />
        </div>

        <div
          className={`pane-resizer ${isResizing ? "active" : ""}`}
          onMouseDown={() => setIsResizing(true)}
          role="separator"
          aria-orientation="vertical"
          aria-label="Resize editor and preview panes"
        />

        <PdfPreviewPane
          pdfBytes={pdfBytes}
          hasWorkingTex={Boolean(workingTex.trim())}
          isCompiling={isCompiling}
          compileSuccess={compileSuccess}
          compileLog={compileLog}
          compileErrors={compileErrors}
          compileDurationMs={compileDurationMs}
          consoleOpen={consoleOpen}
          onToggleConsole={() => setConsoleOpen((prev) => !prev)}
          onRecompile={() => void handleRecompile()}
          onDownloadPdf={handleDownloadPdf}
        />
      </main>

      <BaseLatexModal
        isOpen={baseModalOpen}
        initialBaseTex={baseTex}
        isSaving={isSavingBase}
        error={baseSaveError}
        onClose={() => setBaseModalOpen(false)}
        onSave={handleSaveBaseTex}
      />
    </div>
  );
}

export default App;
