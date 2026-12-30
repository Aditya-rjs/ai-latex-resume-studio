import { useCallback, useEffect, useRef, useState } from "react";
import {
  fetchBaseTex,
  fetchHealth,
  fetchWorkingTex,
  fitWorkingTexOnePage,
  recompileWorkingTex,
  saveBaseTex,
  saveWorkingTex,
  tailorResumeStream,
} from "./api/client";
import { BaseLatexModal } from "./components/BaseLatexModal";
import { JdInputPanel, type TailorStage } from "./components/JdInputPanel";
import { LatexEditorPane } from "./components/LatexEditorPane";
import { PdfPreviewPane } from "./components/PdfPreviewPane";
import { TopBar } from "./components/TopBar";
import type { JdStats, ModelOption, TokenUsage } from "./types/api";
import { computeChangedLineNumbers } from "./utils/lineDiff";

const FALLBACK_MODELS: ModelOption[] = [
  {
    id: "gemini-helium",
    label: "Gemini Helium (Balanced Default)",
    description: "Fast, token-efficient balanced default.",
  },
  {
    id: "gemini-4-hydrogen",
    label: "Gemini 4 Hydrogen (Balanced · 2nd Default)",
    description: "Balanced Gemini 4 secondary default.",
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

const LOCAL_BASE_KEY = "lrt_base_tex";
const LOCAL_WORKING_KEY = "lrt_working_tex";
const LOCAL_MODEL_KEY = "lrt_selected_model";

function readLocal(key: string): string {
  try {
    return window.localStorage.getItem(key) ?? "";
  } catch {
    return "";
  }
}

function writeLocal(key: string, value: string): void {
  try {
    window.localStorage.setItem(key, value);
  } catch {
    // Ignore storage quota or private-browsing errors
  }
}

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
  const [selectedModel, setSelectedModel] = useState("gemini-helium");
  const [tectonicAvailable, setTectonicAvailable] = useState<boolean | null>(null);
  const [geminiConfigured, setGeminiConfigured] = useState<boolean | null>(null);

  const [baseModalOpen, setBaseModalOpen] = useState(false);
  const [isSavingBase, setIsSavingBase] = useState(false);
  const [baseSaveError, setBaseSaveError] = useState<string | null>(null);

  const [jdText, setJdText] = useState("");
  const [jdFile, setJdFile] = useState<File | null>(null);
  const [isTailoring, setIsTailoring] = useState(false);
  const [tailorStage, setTailorStage] = useState<TailorStage>(null);
  const [tailorError, setTailorError] = useState<string | null>(null);
  const [aiChangedLines, setAiChangedLines] = useState<number[]>([]);
  const [activeRevealLine, setActiveRevealLine] = useState<number | null>(null);
  const revealTimersRef = useRef<number[]>([]);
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
    let cancelled = false;

    const loadInitial = async () => {
      const maxAttempts = 12;
      for (let attempt = 1; attempt <= maxAttempts; attempt += 1) {
        try {
          if (attempt > 1) {
            setTailorError(
              `Waking up backend server (attempt ${attempt}/${maxAttempts}, free-tier cold start can take ~45s)...`
            );
          }

          const [health, baseData, workingData] = await Promise.all([
            fetchHealth(),
            fetchBaseTex(),
            fetchWorkingTex(),
          ]);
          if (cancelled) return;

          setTailorError(null);

          if (health.models.length > 0) {
            setModels(health.models);
          }
          const savedModel = readLocal(LOCAL_MODEL_KEY);
          const validSaved = health.models.some((m) => m.id === savedModel);
          setSelectedModel(validSaved ? savedModel : health.default_model);
          setTectonicAvailable(health.tectonic_available);
          setGeminiConfigured(health.gemini_configured);

          const cachedLocalBase = readLocal(LOCAL_BASE_KEY);
          const cachedLocalWorking = readLocal(LOCAL_WORKING_KEY);

          if (baseData.has_base_tex) {
            setBaseTex(baseData.base_tex);
            setBaseUpdatedAt(baseData.updated_at);
            setHasBaseTex(true);
            writeLocal(LOCAL_BASE_KEY, baseData.base_tex);
          } else if (cachedLocalBase.trim()) {
            // Auto-restore base_tex after ephemeral free-tier backend restart
            const restored = await saveBaseTex(cachedLocalBase);
            if (cancelled) return;
            setBaseTex(restored.base_tex);
            setBaseUpdatedAt(restored.updated_at);
            setHasBaseTex(restored.has_base_tex);
          } else {
            setBaseTex("");
            setHasBaseTex(false);
            setBaseModalOpen(true);
          }

          if (workingData.working_tex.trim()) {
            setWorkingTex(workingData.working_tex);
            writeLocal(LOCAL_WORKING_KEY, workingData.working_tex);
          } else if (cachedLocalWorking.trim()) {
            setWorkingTex(cachedLocalWorking);
          } else if (baseData.has_base_tex) {
            setWorkingTex(baseData.base_tex);
          } else if (cachedLocalBase.trim()) {
            setWorkingTex(cachedLocalBase);
          }
          return;
        } catch (err) {
          if (cancelled) return;
          if (attempt < maxAttempts) {
            await new Promise((resolve) => setTimeout(resolve, 4000));
            continue;
          }
          setTailorError(
            err instanceof Error
              ? `Failed to connect to backend API: ${err.message}`
              : "Failed to connect to backend API."
          );
        }
      }
    };

    void loadInitial();
    return () => {
      cancelled = true;
    };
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

  const handleFitOnePage = useCallback(
    async (texOverride?: string): Promise<string | null> => {
      const source = texOverride ?? workingTex;
      if (!source.trim()) return null;

      setIsCompiling(true);
      try {
        const result = await fitWorkingTexOnePage(source);
        setWorkingTex(result.working_tex);
        writeLocal(LOCAL_WORKING_KEY, result.working_tex);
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
        return result.working_tex;
      } catch (err) {
        const msg = err instanceof Error ? err.message : "1-page fit failed.";
        setCompileSuccess(false);
        setCompileErrors([msg]);
        setCompileLog(msg);
        setConsoleOpen(true);
        return null;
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
      writeLocal(LOCAL_BASE_KEY, saved.base_tex);

      if (!workingTex.trim()) {
        setWorkingTex(saved.base_tex);
        writeLocal(LOCAL_WORKING_KEY, saved.base_tex);
      }
      setBaseModalOpen(false);
    } catch (err) {
      setBaseSaveError(err instanceof Error ? err.message : "Failed to save Base LaTeX.");
    } finally {
      setIsSavingBase(false);
    }
  };

  const clearRevealAnimation = useCallback(() => {
    for (const id of revealTimersRef.current) {
      window.clearTimeout(id);
    }
    revealTimersRef.current = [];
    setActiveRevealLine(null);
  }, []);

  useEffect(() => () => clearRevealAnimation(), [clearRevealAnimation]);

  const animateChangedLines = useCallback(
    (changedLines: number[]) => {
      clearRevealAnimation();
      if (changedLines.length === 0) {
        setAiChangedLines([]);
        return;
      }

      setAiChangedLines([]);
      const maxAnimate = Math.min(changedLines.length, 32);
      const stepMs = Math.max(24, Math.min(55, Math.floor(1300 / maxAnimate)));

      for (let idx = 0; idx < maxAnimate; idx += 1) {
        const timerId = window.setTimeout(() => {
          const line = changedLines[idx];
          setAiChangedLines(changedLines.slice(0, idx + 1));
          setActiveRevealLine(line);
        }, idx * stepMs);
        revealTimersRef.current.push(timerId);
      }

      const finalTimerId = window.setTimeout(() => {
        setAiChangedLines(changedLines);
        setActiveRevealLine(null);
      }, maxAnimate * stepMs + 280);
      revealTimersRef.current.push(finalTimerId);
    },
    [clearRevealAnimation]
  );

  const resetWorkingToBase = useCallback(
    (persist: boolean = false) => {
      if (!baseTex) return;
      clearRevealAnimation();
      setAiChangedLines([]);
      setWorkingTex(baseTex);
      writeLocal(LOCAL_WORKING_KEY, baseTex);
      setIsDirtySinceCompile(false);
      if (persist) {
        void saveWorkingTex(baseTex).catch(() => {
          // Non-fatal if offline; local editor state still reflects baseTex.
        });
      }
    },
    [baseTex, clearRevealAnimation]
  );

  const handleTailor = async () => {
    if (!hasBaseTex) {
      setBaseModalOpen(true);
      return;
    }
    resetWorkingToBase(false);
    setIsTailoring(true);
    setTailorStage("compacting");
    setTailorError(null);
    let streamedLive = false;

    try {
      const result = await tailorResumeStream({
        jdText,
        jdFile,
        modelId: selectedModel,
        onStage: (stage) => {
          setTailorStage(stage);
        },
        onDelta: (partialTex) => {
          streamedLive = true;
          setWorkingTex(partialTex);
          const liveChanged = computeChangedLineNumbers(baseTex, partialTex);
          setAiChangedLines(liveChanged);
          setActiveRevealLine(
            liveChanged.length > 0 ? liveChanged[liveChanged.length - 1] : null
          );
        },
      });

      let finalTex = result.working_tex;
      setWorkingTex(finalTex);
      writeLocal(LOCAL_WORKING_KEY, finalTex);
      setIsDirtySinceCompile(true);
      setLastUsage(result.usage);
      setLastCached(result.cached);
      setLastJdStats(result.jd_stats);
      setLastCompactedJd(result.compacted_jd);

      // Auto-compile locally and keep tailored output on 1 page without extra AI tokens
      if (tectonicAvailable !== false) {
        setTailorStage("compiling");
        const fitted = await handleFitOnePage(finalTex);
        if (fitted) {
          finalTex = fitted;
        }
      }

      const finalChanged = computeChangedLineNumbers(baseTex, finalTex);
      if (streamedLive) {
        setActiveRevealLine(null);
        setAiChangedLines(finalChanged);
      } else {
        // Cache hit: replay smooth cascade highlight animation across changed lines
        animateChangedLines(finalChanged);
      }
    } catch (err) {
      setTailorError(err instanceof Error ? err.message : "Tailoring failed.");
    } finally {
      setTailorStage(null);
      setIsTailoring(false);
    }
  };

  const handleResetToBase = () => {
    resetWorkingToBase(true);
  };

  const handleDownloadPdf = () => {
    if (!pdfBytes) return;
    const buffer = new ArrayBuffer(pdfBytes.byteLength);
    new Uint8Array(buffer).set(pdfBytes);
    const blob = new Blob([buffer], { type: "application/pdf" });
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
        onModelChange={(modelId) => {
          setSelectedModel(modelId);
          writeLocal(LOCAL_MODEL_KEY, modelId);
        }}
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
            tailorStage={tailorStage}
            tailorError={tailorError}
            lastUsage={lastUsage}
            lastCached={lastCached}
            lastJdStats={lastJdStats}
            lastCompactedJd={lastCompactedJd}
            onJdTextChange={setJdText}
            onJdFileChange={(file) => {
              setJdFile(file);
              if (file && hasBaseTex) {
                resetWorkingToBase(false);
              }
            }}
            onTailor={() => void handleTailor()}
          />

          <LatexEditorPane
            baseTex={baseTex}
            workingTex={workingTex}
            hasBaseTex={hasBaseTex}
            isDirtySinceCompile={isDirtySinceCompile}
            isTailoring={isTailoring}
            aiChangedLines={aiChangedLines}
            activeRevealLine={activeRevealLine}
            onChange={(value) => {
              setWorkingTex(value);
              writeLocal(LOCAL_WORKING_KEY, value);
              setIsDirtySinceCompile(true);
            }}
            onResetToBase={handleResetToBase}
            onClearHighlights={() => {
              clearRevealAnimation();
              setAiChangedLines([]);
            }}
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
          onFitOnePage={() => void handleFitOnePage()}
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
