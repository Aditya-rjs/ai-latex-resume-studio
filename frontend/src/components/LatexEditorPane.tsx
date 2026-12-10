import { useEffect, useRef, useState } from "react";
import Editor, {
  DiffEditor,
  type BeforeMount,
  type OnMount,
} from "@monaco-editor/react";
import { Code2, Eraser, GitCompare, RotateCcw, Sparkles } from "lucide-react";
import { registerLatexLanguage } from "../utils/latexLanguage";

type MonacoEditorInstance = Parameters<OnMount>[0];
type MonacoDecorationsCollection = ReturnType<
  MonacoEditorInstance["createDecorationsCollection"]
>;

interface LatexEditorPaneProps {
  baseTex: string;
  workingTex: string;
  hasBaseTex: boolean;
  isDirtySinceCompile: boolean;
  isTailoring: boolean;
  aiChangedLines: number[];
  activeRevealLine: number | null;
  onChange: (value: string) => void;
  onResetToBase: () => void;
  onClearHighlights: () => void;
  onRecompileShortcut: () => void;
}

export function LatexEditorPane({
  baseTex,
  workingTex,
  hasBaseTex,
  isDirtySinceCompile,
  isTailoring,
  aiChangedLines,
  activeRevealLine,
  onChange,
  onResetToBase,
  onClearHighlights,
  onRecompileShortcut,
}: LatexEditorPaneProps) {
  const [showDiff, setShowDiff] = useState(false);
  const editorRef = useRef<MonacoEditorInstance | null>(null);
  const monacoRef = useRef<Parameters<BeforeMount>[0] | null>(null);
  const decorationsRef = useRef<MonacoDecorationsCollection | null>(null);

  const handleBeforeMount: BeforeMount = (monaco) => {
    registerLatexLanguage(monaco);
    monacoRef.current = monaco;
  };

  const handleMount: OnMount = (editor, monaco) => {
    registerLatexLanguage(monaco);
    editorRef.current = editor;
    monacoRef.current = monaco;
    decorationsRef.current = editor.createDecorationsCollection([]);

    editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.Enter, () => {
      onRecompileShortcut();
    });
    editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, () => {
      onRecompileShortcut();
    });
  };

  // Switch back to Code View automatically when a new AI tailor run starts
  useEffect(() => {
    if (isTailoring) {
      setShowDiff(false);
    }
  }, [isTailoring]);

  // Apply live glowing AI diff decorations & smoothly follow the active reveal line
  useEffect(() => {
    const editor = editorRef.current;
    const monaco = monacoRef.current;
    const collection = decorationsRef.current;
    if (!editor || !monaco || !collection || showDiff) return;

    if (aiChangedLines.length === 0) {
      collection.clear();
      return;
    }

    const lineCount = editor.getModel()?.getLineCount() ?? 0;
    const decorations = aiChangedLines
      .filter((line) => line >= 1 && line <= lineCount)
      .map((line) => {
        const isActive = line === activeRevealLine;
        return {
          range: new monaco.Range(line, 1, line, 1),
          options: {
            isWholeLine: true,
            className: isActive ? "ai-active-line" : "ai-changed-line",
            linesDecorationsClassName: isActive
              ? "ai-active-gutter"
              : "ai-changed-gutter",
          },
        };
      });

    collection.set(decorations);

    if (activeRevealLine && activeRevealLine <= lineCount) {
      editor.revealLineInCenterIfOutsideViewport(activeRevealLine, 0);
    }
  }, [aiChangedLines, activeRevealLine, showDiff, workingTex]);

  const hasChanges = hasBaseTex && baseTex.trim() !== workingTex.trim();

  return (
    <div className="editor-pane">
      <div className="pane-toolbar">
        <div className="section-title">
          <Code2 size={14} color="#38bdf8" />
          Working Buffer
          {isDirtySinceCompile && (
            <span className="pill pill-amber" style={{ padding: "2px 7px", fontSize: 11 }}>
              Modified
            </span>
          )}
          {aiChangedLines.length > 0 && (
            <span className="pill pill-cyan" style={{ padding: "2px 8px", fontSize: 11 }}>
              <Sparkles size={11} />
              {aiChangedLines.length} lines tailored
            </span>
          )}
        </div>

        <div style={{ display: "flex", alignItems: "center", gap: 6, flexWrap: "wrap" }}>
          {aiChangedLines.length > 0 && !showDiff && (
            <button
              type="button"
              className="btn btn-sm"
              onClick={onClearHighlights}
              title="Clear AI change highlights"
            >
              <Eraser size={12} />
              Clear Glow
            </button>
          )}

          {hasChanges && (
            <button
              type="button"
              className={`btn btn-sm ${showDiff ? "btn-active-cyan" : ""}`}
              onClick={() => setShowDiff((prev) => !prev)}
              title="Compare locked base_tex vs AI-tailored working_tex"
            >
              <GitCompare size={13} />
              {showDiff ? "Back to Editor" : "AI Diff"}
            </button>
          )}

          <button
            type="button"
            className="btn btn-sm"
            disabled={!hasBaseTex}
            onClick={onResetToBase}
            title="Copy locked base_tex into working_tex (uses 0 AI tokens)"
          >
            <RotateCcw size={13} />
            Reset
          </button>
        </div>
      </div>

      <div className="monaco-wrap">
        {isTailoring && (
          <div className="ai-scan-overlay" aria-live="polite">
            <div className="ai-scan-beam" />
            <div className="ai-scan-hud">
              <Sparkles size={15} color="#22d3ee" className="spin" />
              <span>AI is tailoring LaTeX bullets &amp; ATS keywords...</span>
            </div>
          </div>
        )}

        {showDiff ? (
          <DiffEditor
            height="100%"
            language="latex"
            theme="tailor-dark"
            original={baseTex}
            modified={workingTex}
            beforeMount={handleBeforeMount}
            options={{
              readOnly: true,
              renderSideBySide: false,
              minimap: { enabled: false },
              fontSize: 13,
              wordWrap: "on",
              scrollBeyondLastLine: false,
              automaticLayout: true,
            }}
          />
        ) : (
          <Editor
            height="100%"
            language="latex"
            theme="tailor-dark"
            value={workingTex}
            beforeMount={handleBeforeMount}
            onMount={handleMount}
            onChange={(value) => onChange(value ?? "")}
            options={{
              minimap: { enabled: false },
              fontSize: 13,
              lineHeight: 20,
              wordWrap: "on",
              scrollBeyondLastLine: false,
              automaticLayout: true,
              tabSize: 2,
              smoothScrolling: true,
              cursorBlinking: "smooth",
            }}
          />
        )}
      </div>
    </div>
  );
}
