export interface ModelOption {
  id: string;
  label: string;
  description: string;
}

export interface HealthResponse {
  status: string;
  tectonic_available: boolean;
  tectonic_path: string;
  gemini_configured: boolean;
  default_model: string;
  models: ModelOption[];
  cache_stats: {
    cached_entries: number;
    total_cache_hits: number;
  };
}

export interface BaseTexResponse {
  base_tex: string;
  updated_at: string | null;
  has_base_tex: boolean;
}

export interface WorkingTexResponse {
  working_tex: string;
  updated_at: string | null;
}

export interface TokenUsage {
  input_tokens: number;
  output_tokens: number;
  thought_tokens: number;
  total_tokens: number;
}

export interface JdStats {
  source_type: string;
  original_chars: number;
  compacted_chars: number;
  reduction_pct: number;
  image_cache_hit: boolean;
}

export interface TailorResponse {
  working_tex: string;
  model_id: string;
  cache_hash: string;
  cached: boolean;
  usage: TokenUsage;
  jd_stats: JdStats;
  compacted_jd: string;
}

export interface RecompileResponse {
  success: boolean;
  pdf_base64: string | null;
  log: string;
  errors: string[];
  duration_ms: number;
  page_count?: number;
}

export interface FitOnePageResponse extends RecompileResponse {
  working_tex: string;
  adjusted: boolean;
  page_count: number;
}
