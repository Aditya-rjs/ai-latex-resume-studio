import { AlertCircle, ChevronDown, ChevronUp, Terminal } from "lucide-react";

interface CompileConsoleDrawerProps {
  isOpen: boolean;
  log: string;
  errors: string[];
  success: boolean | null;
  onToggle: () => void;
}

export function CompileConsoleDrawer({
  isOpen,
  log,
  errors,
  success,
  onToggle,
}: CompileConsoleDrawerProps) {
  const hasErrors = errors.length > 0 || success === false;

  return (
    <div className="console-drawer">
      <div className="console-header" onClick={onToggle} role="button" tabIndex={0}>
        <div style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 12.5 }}>
          {hasErrors ? (
            <AlertCircle size={14} color="#f43f5e" />
          ) : (
            <Terminal size={14} color="#94a3b8" />
          )}
          <strong>Tectonic Compile Console</strong>
          {errors.length > 0 && (
            <span className="pill pill-rose" style={{ padding: "1px 8px", fontSize: 11 }}>
              {errors.length} {errors.length === 1 ? "error" : "errors"}
            </span>
          )}
        </div>
        {isOpen ? <ChevronDown size={15} /> : <ChevronUp size={15} />}
      </div>

      {isOpen && (
        <div className="console-body">
          {errors.map((err, idx) => (
            <div key={`${idx}-${err}`} className="error-line">
              {err}
            </div>
          ))}
          <pre style={{ margin: 0, whiteSpace: "pre-wrap", color: "#94a3b8" }}>
            {log || "No compile output yet. Click Recompile to build PDF locally."}
          </pre>
        </div>
      )}
    </div>
  );
}
