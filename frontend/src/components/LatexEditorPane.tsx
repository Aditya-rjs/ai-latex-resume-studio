import Editor, { type OnMount } from "@monaco-editor/react";
import { Code2, RotateCcw } from "lucide-react";
import { registerLatexLanguage } from "../utils/latexLanguage";

interface LatexEditorPaneProps {
  workingTex: string;
  hasBaseTex: boolean;
  isDirtySinceCompile: boolean;
  onChange: (value: string) => void;
  onResetToBase: () => void;
  onRecompileShortcut: () => void;
}

export function LatexEditorPane({
  workingTex,
  hasBaseTex,
  isDirtySinceCompile,
  onChange,
  onResetToBase,
  onRecompileShortcut,
}: LatexEditorPaneProps) {
  const handleMount: OnMount = (editor, monaco) => {
    registerLatexLanguage(monaco);
    editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.Enter, () => {
      onRecompileShortcut();
    });
    editor.addCommand(monaco.KeyMod.CtrlCmd | monaco.KeyCode.KeyS, () => {
      onRecompileShortcut();
    });
  };

  return (
    <div className="editor-pane">
      <div className="pane-toolbar">
        <div className="section-title">
          <Code2 size={14} color="#60a5fa" />
          Working Buffer (working_tex)
          {isDirtySinceCompile && (
            <span className="pill pill-amber" style={{ padding: "2px 7px", fontSize: 11 }}>
              Modified
            </span>
          )}
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <span style={{ fontSize: 11.5, color: "#64748b" }}>Ctrl+Enter to Recompile</span>
          <button
            type="button"
            className="btn btn-sm"
            disabled={!hasBaseTex}
            onClick={onResetToBase}
            title="Copy locked base_tex into working_tex (uses 0 AI tokens)"
          >
            <RotateCcw size={13} />
            Reset to Base
          </button>
        </div>
      </div>

      <div className="monaco-wrap">
        <Editor
          height="100%"
          language="latex"
          theme="tailor-dark"
          value={workingTex}
          onMount={handleMount}
          onChange={(value) => onChange(value ?? "")}
          options={{
            minimap: { enabled: false },
            fontSize: 13,
            wordWrap: "on",
            scrollBeyondLastLine: false,
            automaticLayout: true,
            tabSize: 2,
          }}
        />
      </div>
    </div>
  );
}
