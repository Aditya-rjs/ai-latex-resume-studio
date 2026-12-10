import { useEffect, useRef, useState } from "react";
import Editor, { type BeforeMount } from "@monaco-editor/react";
import { FileCode2, Lock, Save, Upload, X } from "lucide-react";
import { registerLatexLanguage, STARTER_BASE_LATEX } from "../utils/latexLanguage";

interface BaseLatexModalProps {
  isOpen: boolean;
  initialBaseTex: string;
  isSaving: boolean;
  error: string | null;
  onClose: () => void;
  onSave: (newBaseTex: string) => Promise<void>;
}

export function BaseLatexModal({
  isOpen,
  initialBaseTex,
  isSaving,
  error,
  onClose,
  onSave,
}: BaseLatexModalProps) {
  const [draft, setDraft] = useState(initialBaseTex);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (isOpen) {
      setDraft(initialBaseTex);
    }
  }, [isOpen, initialBaseTex]);

  if (!isOpen) return null;

  const handleBeforeMount: BeforeMount = (monaco) => {
    registerLatexLanguage(monaco);
  };

  const handleUploadTex = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;
    const text = await file.text();
    setDraft(text);
    event.target.value = "";
  };

  return (
    <div className="modal-backdrop" role="dialog" aria-modal="true" aria-label="Update Base LaTeX">
      <div className="modal-card">
        <div className="modal-header">
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <Lock size={16} color="#10b981" />
            <strong style={{ fontSize: 15 }}>Locked Base LaTeX Source</strong>
          </div>
          <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
            <input
              ref={fileInputRef}
              type="file"
              accept=".tex,.txt"
              hidden
              onChange={handleUploadTex}
            />
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => fileInputRef.current?.click()}
            >
              <Upload size={13} />
              Import .tex
            </button>
            <button
              type="button"
              className="btn btn-sm"
              onClick={() => setDraft(STARTER_BASE_LATEX)}
            >
              <FileCode2 size={13} />
              Load Starter Template
            </button>
            <button
              type="button"
              className="btn btn-sm"
              aria-label="Close modal"
              onClick={onClose}
            >
              <X size={14} />
            </button>
          </div>
        </div>

        <div className="alert-banner alert-info">
          <Lock size={14} style={{ flexShrink: 0 }} />
          <span>
            Every new Job Description tailoring run reads strictly from this saved{" "}
            <code>base_tex</code>—never from previously tailored resumes. Only clicking{" "}
            <strong>Save Base LaTeX</strong> overwrites it.
          </span>
        </div>

        {error && (
          <div className="alert-banner alert-error">
            <span>{error}</span>
          </div>
        )}

        <div style={{ flex: 1, minHeight: 0, marginTop: 10 }}>
          <Editor
            height="100%"
            language="latex"
            theme="tailor-dark"
            value={draft}
            beforeMount={handleBeforeMount}
            onChange={(value) => setDraft(value ?? "")}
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

        <div className="modal-footer">
          <span style={{ fontSize: 12, color: "#94a3b8" }}>
            {draft.length.toLocaleString()} chars · Saved securely in local SQLite
          </span>
          <div style={{ display: "flex", gap: 8 }}>
            <button type="button" className="btn" onClick={onClose} disabled={isSaving}>
              Cancel
            </button>
            <button
              type="button"
              className="btn btn-primary"
              disabled={isSaving || !draft.trim()}
              onClick={() => void onSave(draft)}
            >
              <Save size={14} />
              {isSaving ? "Saving..." : "Save Base LaTeX"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
