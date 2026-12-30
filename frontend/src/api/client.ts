import type {
  BaseTexResponse,
  FitOnePageResponse,
  HealthResponse,
  RecompileResponse,
  TailorResponse,
  WorkingTexResponse,
} from "../types/api";

const API_BASE = (import.meta.env.VITE_API_BASE_URL as string | undefined)?.replace(/\/$/, "") ?? "";
const DEFAULT_TIMEOUT_MS = 30_000;
const TAILOR_TIMEOUT_MS = 85_000;
const COMPILE_TIMEOUT_MS = 90_000;
const STREAM_IDLE_TIMEOUT_MS = 55_000;

function isNetworkLikeError(err: unknown): boolean {
  return (
    err instanceof TypeError ||
    (err instanceof Error &&
      /network error|failed to fetch|networkerror|load failed|body stream|aborted|ended unexpectedly/i.test(
        err.message
      ))
  );
}

function toReadableNetworkError(err: unknown): Error {
  if (err instanceof DOMException && err.name === "AbortError") {
    return new Error(
      "Tailoring request timed out waiting for the server. Please retry."
    );
  }
  if (isNetworkLikeError(err)) {
    return new Error(
      "Connection to the backend dropped while tailoring. Please retry."
    );
  }
  return err instanceof Error ? err : new Error("Request failed.");
}

async function fetchWithTimeout(
  url: string,
  init: RequestInit | undefined,
  timeoutMs: number
): Promise<Response> {
  const controller = new AbortController();
  const timerId = window.setTimeout(() => controller.abort(), timeoutMs);

  try {
    return await fetch(url, { ...init, signal: controller.signal });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new Error(
        `Request timed out after ${Math.round(timeoutMs / 1000)}s. If the backend is waking from sleep, wait a moment and retry.`
      );
    }
    throw err;
  } finally {
    window.clearTimeout(timerId);
  }
}

async function requestJson<T>(
  path: string,
  init?: RequestInit,
  timeoutMs: number = DEFAULT_TIMEOUT_MS
): Promise<T> {
  const response = await fetchWithTimeout(`${API_BASE}${path}`, init, timeoutMs);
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
  return requestJson<HealthResponse>("/api/health", undefined, 15_000);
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

  return requestJson<TailorResponse>(
    "/api/tailor",
    {
      method: "POST",
      body: formData,
    },
    TAILOR_TIMEOUT_MS
  );
}

class StreamSseError extends Error {
  readonly isRetryableStreamFailure: boolean;

  constructor(message: string, isRetryableStreamFailure: boolean) {
    super(message);
    this.isRetryableStreamFailure = isRetryableStreamFailure;
  }
}

type StreamEvent =
  | { type: "stage"; stage: "compacting" | "ai" }
  | { type: "delta"; partial_tex: string }
  | ({ type: "done" } & TailorResponse)
  | { type: "error"; detail: string };

function isRetryableBackendStreamError(detail: string): boolean {
  return /gemini streaming call failed|continuation|timed out|connection|timeout/i.test(
    detail
  );
}

async function runTailorStreamOnce(params: {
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

  const controller = new AbortController();
  let idleTimer = window.setTimeout(() => controller.abort(), STREAM_IDLE_TIMEOUT_MS);

  const resetIdleTimer = () => {
    window.clearTimeout(idleTimer);
    idleTimer = window.setTimeout(() => controller.abort(), STREAM_IDLE_TIMEOUT_MS);
  };

  try {
    const response = await fetch(`${API_BASE}/api/tailor-stream`, {
      method: "POST",
      body: formData,
      signal: controller.signal,
    });

    if (!response.ok || !response.body) {
      let message = `Request failed with status ${response.status}`;
      try {
        const payload = (await response.json()) as { detail?: string };
        if (payload.detail) message = payload.detail;
      } catch {
        // Ignore non-JSON body
      }
      throw new StreamSseError(message, response.status >= 500);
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
        const rawLine = buffer.slice(0, nlIdx).trim();
        buffer = buffer.slice(nlIdx + 1);

        if (rawLine && !rawLine.startsWith(":")) {
          const jsonText = rawLine.startsWith("data:")
            ? rawLine.slice(5).trim()
            : rawLine;
          if (jsonText) {
            const event = JSON.parse(jsonText) as StreamEvent;
            // Only real progress events reset the stall timer; SSE ": keepalive" comments must not mask a hung Gemini call.
            resetIdleTimer();
            if (event.type === "stage") {
              params.onStage?.(event.stage);
            } else if (event.type === "delta") {
              params.onDelta?.(event.partial_tex);
            } else if (event.type === "error") {
              throw new StreamSseError(
                event.detail,
                isRetryableBackendStreamError(event.detail)
              );
            } else if (event.type === "done") {
              finalResult = event;
            }
          }
        }
        nlIdx = buffer.indexOf("\n");
      }
    }

    if (!finalResult) {
      throw new StreamSseError(
        "Tailoring stream ended unexpectedly before completion.",
        true
      );
    }
    return finalResult;
  } finally {
    window.clearTimeout(idleTimer);
  }
}

export async function tailorResumeStream(params: {
  jdText: string;
  jdFile: File | null;
  modelId: string;
  onStage?: (stage: "compacting" | "ai") => void;
  onDelta?: (partialTex: string) => void;
}): Promise<TailorResponse> {
  try {
    return await runTailorStreamOnce(params);
  } catch (err) {
    const canFallback =
      (err instanceof StreamSseError && err.isRetryableStreamFailure) ||
      (err instanceof DOMException && err.name === "AbortError") ||
      isNetworkLikeError(err);

    if (!canFallback) {
      throw err instanceof Error ? err : new Error("Tailoring failed.");
    }

    params.onStage?.("ai");
    try {
      return await tailorResume({
        jdText: params.jdText,
        jdFile: params.jdFile,
        modelId: params.modelId,
      });
    } catch (fallbackErr) {
      throw toReadableNetworkError(fallbackErr);
    }
  }
}

async function requestJsonWithRetry<T>(
  path: string,
  init: RequestInit,
  timeoutMs: number
): Promise<T> {
  try {
    return await requestJson<T>(path, init, timeoutMs);
  } catch (err) {
    const isTransientFetchError =
      err instanceof TypeError ||
      (err instanceof Error && /failed to fetch|networkerror/i.test(err.message));
    if (!isTransientFetchError) {
      throw err;
    }
    await new Promise((resolve) => setTimeout(resolve, 2000));
    return requestJson<T>(path, init, timeoutMs);
  }
}

export function recompileWorkingTex(workingTex: string): Promise<RecompileResponse> {
  return requestJsonWithRetry<RecompileResponse>(
    "/api/recompile",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ working_tex: workingTex }),
    },
    COMPILE_TIMEOUT_MS
  );
}

export function fitWorkingTexOnePage(workingTex: string): Promise<FitOnePageResponse> {
  return requestJsonWithRetry<FitOnePageResponse>(
    "/api/fit-one-page",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ working_tex: workingTex }),
    },
    COMPILE_TIMEOUT_MS
  );
}
