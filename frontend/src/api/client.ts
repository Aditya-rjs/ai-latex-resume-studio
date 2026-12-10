import type {
  BaseTexResponse,
  FitOnePageResponse,
  HealthResponse,
  RecompileResponse,
  TailorResponse,
  WorkingTexResponse,
} from "../types/api";

const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/$/, "") ?? "";

async function requestJson<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, init);
  if (!response.ok) {
    let message = `Request failed with status ${response.status}`;
    try {
      const payload = (await response.json()) as { detail?: string };
      if (payload.detail) {
        message = payload.detail;
      }
    } catch {
      // Ignore non-JSON error body
    }
    throw new Error(message);
  }
  return (await response.json()) as T;
}

export function fetchHealth(): Promise<HealthResponse> {
  return requestJson<HealthResponse>("/api/health");
}

export function fetchBaseTex(): Promise<BaseTexResponse> {
  return requestJson<BaseTexResponse>("/api/base-tex");
}

export function saveBaseTex(baseTex: string): Promise<BaseTexResponse> {
  return requestJson<BaseTexResponse>("/api/base-tex", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ base_tex: baseTex }),
  });
}

export function fetchWorkingTex(): Promise<WorkingTexResponse> {
  return requestJson<WorkingTexResponse>("/api/working-tex");
}

export function saveWorkingTex(workingTex: string): Promise<WorkingTexResponse> {
  return requestJson<WorkingTexResponse>("/api/working-tex", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ working_tex: workingTex }),
  });
}

export function tailorResume(params: {
  jdText: string;
  jdFile: File | null;
  modelId: string;
}): Promise<TailorResponse> {
  const formData = new FormData();
  if (params.jdText.trim()) {
    formData.append("jd_text", params.jdText);
  }
  if (params.jdFile) {
    formData.append("jd_file", params.jdFile);
  }
  formData.append("model_id", params.modelId);

  return requestJson<TailorResponse>("/api/tailor", {
    method: "POST",
    body: formData,
  });
}

type StreamEvent =
  | { type: "stage"; stage: "compacting" | "ai" }
  | { type: "delta"; partial_tex: string }
  | ({ type: "done" } & TailorResponse)
  | { type: "error"; detail: string };

export async function tailorResumeStream(params: {
  jdText: string;
  jdFile: File | null;
  modelId: string;
  onStage?: (stage: "compacting" | "ai") => void;
  onDelta?: (partialTex: string) => void;
}): Promise<TailorResponse> {
  const formData = new FormData();
  if (params.jdText.trim()) {
    formData.append("jd_text", params.jdText);
  }
  if (params.jdFile) {
    formData.append("jd_file", params.jdFile);
  }
  formData.append("model_id", params.modelId);

  const response = await fetch(`${API_BASE}/api/tailor-stream`, {
    method: "POST",
    body: formData,
  });

  if (!response.ok || !response.body) {
    let message = `Request failed with status ${response.status}`;
    try {
      const payload = (await response.json()) as { detail?: string };
      if (payload.detail) message = payload.detail;
    } catch {
      // Ignore non-JSON body
    }
    throw new Error(message);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  let finalResult: TailorResponse | null = null;

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });

    let nlIdx = buffer.indexOf("\n");
    while (nlIdx !== -1) {
      const line = buffer.slice(0, nlIdx).trim();
      buffer = buffer.slice(nlIdx + 1);
      if (line) {
        const event = JSON.parse(line) as StreamEvent;
        if (event.type === "stage") {
          params.onStage?.(event.stage);
        } else if (event.type === "delta") {
          params.onDelta?.(event.partial_tex);
        } else if (event.type === "error") {
          throw new Error(event.detail);
        } else if (event.type === "done") {
          finalResult = event;
        }
      }
      nlIdx = buffer.indexOf("\n");
    }
  }

  if (!finalResult) {
    throw new Error("Tailoring stream ended unexpectedly before completion.");
  }
  return finalResult;
}

export function recompileWorkingTex(workingTex: string): Promise<RecompileResponse> {
  return requestJson<RecompileResponse>("/api/recompile", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ working_tex: workingTex }),
  });
}

export function fitWorkingTexOnePage(workingTex: string): Promise<FitOnePageResponse> {
  return requestJson<FitOnePageResponse>("/api/fit-one-page", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ working_tex: workingTex }),
  });
}
