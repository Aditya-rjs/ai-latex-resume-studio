import { Cpu, Lock, LockOpen, Sparkles, Wrench } from "lucide-react";
import type { ModelOption } from "../types/api";

interface TopBarProps {
  hasBaseTex: boolean;
  baseUpdatedAt: string | null;
  selectedModel: string;
  models: ModelOption[];
  tectonicAvailable: boolean | null;
  geminiConfigured: boolean | null;
  onModelChange: (modelId: string) => void;
  onOpenBaseModal: () => void;
}

export function TopBar({
  hasBaseTex,
  baseUpdatedAt,
  selectedModel,
  models,
  tectonicAvailable,
  geminiConfigured,
  onModelChange,
  onOpenBaseModal,
}: TopBarProps) {
  return (
    <header className="top-bar">
      <div className="brand-group">
        <div className="brand-icon" aria-hidden="true">
          <Sparkles size={17} />
        </div>
        <div>
          <h1 className="brand-title">LaTeX Resume Tailor</h1>
          <p className="brand-subtitle">
            Locked Base Source · Hash-Cached AI · Local Tectonic PDF
          </p>
        </div>
      </div>

      <div className="top-actions">
        <span
          className={`pill ${hasBaseTex ? "pill-emerald" : "pill-amber"}`}
          title={
            baseUpdatedAt
              ? `Locked Base LaTeX updated ${new Date(baseUpdatedAt).toLocaleString()}`
              : "No Base LaTeX saved yet"
          }
        >
          {hasBaseTex ? <Lock size={13} /> : <LockOpen size={13} />}
          {hasBaseTex ? "Base LaTeX Locked" : "Base LaTeX Not Set"}
        </span>

        {tectonicAvailable !== null && (
          <span
            className={`pill ${tectonicAvailable ? "pill-emerald" : "pill-rose"}`}
            title="Local Tectonic LaTeX compiler status"
          >
            <Wrench size={13} />
            {tectonicAvailable ? "Tectonic Ready" : "Tectonic Missing"}
          </span>
        )}

        {geminiConfigured === false && (
          <span
            className="pill pill-amber"
            title="Set GEMINI_API_KEY in backend .env to enable AI tailoring"
          >
            API Key Missing
          </span>
        )}

        <label
          style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 12 }}
        >
          <Cpu size={14} color="#94a3b8" />
          <select
            className="select-input"
            aria-label="Gemini model selector"
            value={selectedModel}
            onChange={(event) => onModelChange(event.target.value)}
          >
            {models.map((model) => (
              <option key={model.id} value={model.id}>
                {model.label}
              </option>
            ))}
          </select>
        </label>

        <button type="button" className="btn" onClick={onOpenBaseModal}>
          <Lock size={14} />
          Update Base LaTeX
        </button>
      </div>
    </header>
  );
}
