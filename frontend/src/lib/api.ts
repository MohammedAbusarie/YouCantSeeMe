export type BuiltinPresetName =
  | 'light'
  | 'balanced'
  | 'maximum'
  | 'search_proof'
  | 'visual_exact'
  | 'pdf_poison';
export type PresetName = BuiltinPresetName | 'custom';
export type BidiMode = 'overrides' | 'isolates';
export type TrackedChangesMode = 'encode' | 'strip' | 'skip';

export interface LayerAConfig {
  enabled: boolean;
  intensity: number;
  chunk_mode: 'whole' | 'nested';
  bidi_mode: BidiMode;
  min_word_length: number;
}

export interface LayerBConfig {
  enabled: boolean;
  intensity: number;
  selectors_per_letter: number;
  use_supplemental_plane: boolean;
  max_expansion_ratio: number;
  max_total_chars: number;
}

export interface LayerCConfig {
  enabled: boolean;
  intensity: number;
  enable_homoglyphs: boolean;
  enable_zero_width: boolean;
  zero_width_rate: number;
  equations_homoglyphs: boolean;
}

export interface LayerDConfig {
  enabled: boolean;
  acknowledge_uncopyable: boolean;
  intensity: number;
}

export interface WordSwapPair {
  original: string;
  poisoned: string;
  enabled: boolean;
}

export interface LayerEConfig {
  enabled: boolean;
  e1_number_poisoning: boolean;
  e2_word_swaps: boolean;
  e2_approved_swaps: WordSwapPair[];
  e3_letter_cipher: boolean;
  e3_marked_words: string[];
  switch_to_open_font: boolean;
  exclude_styles: string[];
}

export interface ScopeConfig {
  exclude_styles: string[];
  exclude_monospace: boolean;
  monospace_fonts: string[];
  exclude_words: string[];
  encode_headings: boolean;
  encode_headers_footers: boolean;
  encode_footnotes_endnotes: boolean;
  encode_tables: boolean;
  encode_textboxes: boolean;
  encode_equations: boolean;
  encode_alt_text: boolean;
  clear_metadata: boolean;
  tracked_changes_mode: TrackedChangesMode;
}

export interface EncodeConfig {
  preset: PresetName;
  seed?: number | null;
  layer_a: LayerAConfig;
  layer_b: LayerBConfig;
  layer_c: LayerCConfig;
  layer_d: LayerDConfig;
  layer_e: LayerEConfig;
  scope: ScopeConfig;
  extra_font_dirs?: string[];
}

export interface HealthResponse {
  status: string;
  libreoffice: boolean;
  word: boolean;
  version: string;
}

export interface ViewerMatrixEntry {
  viewer: string;
  category: string;
  status: 'safe' | 'unsafe' | 'partial' | string;
  notes: string;
  mitigation: string;
}

export interface PresetsResponse {
  presets: Record<BuiltinPresetName, EncodeConfig>;
  default_word_swaps: WordSwapPair[];
  viewer_matrix: ViewerMatrixEntry[];
}

export interface E2Candidate {
  word: string;
  original?: string;
  suggested_poisoned?: string;
  poisoned?: string;
  count?: number;
  context?: string;
  contexts?: string[];
}

export interface FileInspection {
  is_docm: boolean;
  fonts: string[];
  proprietary_fonts?: string[];
  rtl_runs_count: number;
  tracked_changes: number | boolean;
  comments_count: number;
  charts_count: number;
  smartart_count: number;
  ole_count: number;
  e2_candidates: E2Candidate[];
  warnings: string[];
}

export interface UploadedFileEntry {
  file_id: string;
  filename: string;
  size_bytes: number;
  inspection: FileInspection;
}

export interface UploadResponse {
  session_id: string;
  files: UploadedFileEntry[];
}

export interface SimilarityMetrics {
  exact_match_rate: number;
  word_overlap: number;
  char_ngram_jaccard: number;
  winnowing_shingle_similarity: number;
  levenshtein_similarity: number;
  word_recovery_rate: number;
  char_error_rate: number;
}

export interface TokenizerEntry {
  tokens_before: number;
  tokens_after: number;
  bloat_factor: number;
  exact_tokenizer?: boolean;
}

export interface TokenMetrics {
  tokenizers?: Record<string, TokenizerEntry>;
  cl100k_before: number;
  cl100k_after: number;
  cl100k_bloat: number;
  o200k_before: number;
  o200k_after: number;
  o200k_bloat: number;
  secondary_tokenizer?: string;
  secondary_before?: number;
  secondary_after?: number;
  secondary_bloat?: number;
  char_count_before: number;
  char_count_after: number;
  char_expansion_ratio: number;
  text_field_warning: boolean;
  text_field_limit?: number;
}

export interface NormalizationMetrics {
  stages?: Record<string, SimilarityMetrics>;
  raw_word_recovery: number;
  nfkc_word_recovery: number;
  strip_ignorables_word_recovery: number;
  skeleton_word_recovery: number;
  combined_word_recovery: number;
  max_word_recovery: number;
  resistance_score: number;
}

export interface MachineViewParagraph {
  index: number;
  original: string;
  encoded: string;
  tokens_before: number;
  tokens_after: number;
}

export interface PoisonedNumberEntry {
  original: string;
  poisoned: string;
  context?: string;
  paragraph_index?: number;
}

export interface EncodeFileResult {
  file_id: string;
  filename: string;
  encode_result: {
    paragraphs_encoded?: number;
    runs_encoded?: number;
    seed?: number;
    poisoned_numbers?: PoisonedNumberEntry[];
    poisoned_answer_key?: Record<string, unknown> | PoisonedNumberEntry[];
    layer_e_summary?: {
      e1_count?: number;
      e2_count?: number;
      e3_count?: number;
      font_switched?: Record<string, string>;
      poisoned_numbers?: PoisonedNumberEntry[];
      [key: string]: unknown;
    };
    warnings?: string[];
    [key: string]: unknown;
  };
  similarity: SimilarityMetrics;
  tokens: TokenMetrics;
  normalization: NormalizationMetrics;
  machine_view: MachineViewParagraph[];
  downloads: {
    encoded: string;
    key: string;
    accessible?: string;
  };
}

export interface EncodeResponse {
  session_id: string;
  results: EncodeFileResult[];
}

export interface PreviewPage {
  page_number: number;
  ssim: number;
  diff_pixel_percent: number;
  original_url: string;
  encoded_url: string;
  diff_url: string;
  side_by_side_url?: string;
}

export interface OffendingParagraph {
  index?: number;
  page?: number;
  reason?: string;
  text?: string;
  ssim?: number;
}

export interface PreviewResponse {
  file_id: string;
  passed: boolean;
  page_count_match: boolean;
  original_page_count: number;
  encoded_page_count: number;
  min_ssim: number;
  pages: PreviewPage[];
  offending_paragraphs: (OffendingParagraph | string)[];
}

export interface CleanerResult {
  cleaner_id: string;
  name: string;
  route: string;
  status: string;
  word_recovery_rate: number | null;
  exact_match_rate?: number | null;
  chain_amplification?: number | null;
  best_single_step_recovery?: number | null;
  notes?: string;
}

export interface AdversarialSuite {
  results: Record<string, CleanerResult>;
  strong_preset_passed: boolean;
  max_evaluated_recovery: number;
  worst_cleaner_id: string | null;
  failure_reasons: string[];
}

export interface LeakMatrixRow {
  cleaner_id: string;
  name: string;
  route: string;
  recovery_pct: Record<string, number>;
}

export interface LeakMatrixData {
  layers: string[];
  cleaners: { cleaner_id: string; name: string; route: string }[];
  matrix: Record<string, Record<string, number>>;
  rows: LeakMatrixRow[];
  layer_summary: Record<
    string,
    {
      strong_preset_passed: boolean;
      max_recovery_pct: number;
      worst_cleaner_id: string | null;
      failure_count: number;
    }
  >;
}

export interface TestResponse {
  structural: {
    passed?: boolean;
    xml_valid?: boolean;
    relationships_valid?: boolean;
    roundtrip_exact?: boolean;
    checks?: Record<string, boolean | string>;
    errors?: string[];
    [key: string]: unknown;
  };
  parsers: Record<
    string,
    {
      available?: boolean;
      status?: string;
      word_recovery_rate?: number;
      exact_match_rate?: number;
      char_count?: number;
      error?: string;
      [key: string]: unknown;
    }
  >;
  adversarial_suite: AdversarialSuite;
  is_strong_preset: boolean;
  leak_matrix?: LeakMatrixData | null;
  downloads: {
    report_html?: string;
    report_json?: string;
  };
}

export interface LlmTestRequest {
  file_id?: string;
  opt_in: true;
  provider: string;
  api_key: string;
  model: string;
  question_number: number;
}

export interface LlmTestResponse {
  provider?: string;
  model?: string;
  question_number?: number;
  confused?: boolean;
  verdict?: string;
  original_answer?: string;
  encoded_answer?: string;
  similarity?: number;
  error?: string;
  [key: string]: unknown;
}

// ---------------------------------------------------------------------------
// Defaults & Fallbacks
// ---------------------------------------------------------------------------

export const PROPRIETARY_FONT_MAP: Record<string, string> = {
  calibri: 'Carlito',
  cambria: 'Caladea',
  'times new roman': 'Liberation Serif',
  arial: 'Liberation Sans',
  'courier new': 'Liberation Mono',
};

export const DEFAULT_SCOPE_CONFIG: ScopeConfig = {
  exclude_styles: ['Code', 'Answer Key', 'AnswerKey', 'Macro Text'],
  exclude_monospace: true,
  monospace_fonts: [
    'Consolas',
    'Courier New',
    'Courier',
    'Liberation Mono',
    'DejaVu Sans Mono',
    'Cascadia Code',
    'Cascadia Mono',
    'Fira Code',
    'Menlo',
    'Monaco',
    'Lucida Console',
  ],
  exclude_words: [],
  encode_headings: true,
  encode_headers_footers: true,
  encode_footnotes_endnotes: true,
  encode_tables: true,
  encode_textboxes: true,
  encode_equations: true,
  encode_alt_text: false,
  clear_metadata: false,
  tracked_changes_mode: 'encode',
};

export const DEFAULT_CS_WORD_SWAPS: WordSwapPair[] = [
  { original: 'safe', poisoned: 'unsafe', enabled: true },
  { original: 'unsafe', poisoned: 'safe', enabled: true },
  { original: 'preemptive', poisoned: 'non-preemptive', enabled: true },
  { original: 'non-preemptive', poisoned: 'preemptive', enabled: true },
  { original: 'FCFS', poisoned: 'SJF', enabled: true },
  { original: 'SJF', poisoned: 'FCFS', enabled: true },
  { original: 'maximum', poisoned: 'minimum', enabled: true },
  { original: 'minimum', poisoned: 'maximum', enabled: true },
  { original: 'deadlock', poisoned: 'starvation', enabled: true },
  { original: 'starvation', poisoned: 'deadlock', enabled: true },
  { original: 'with', poisoned: 'without', enabled: true },
  { original: 'without', poisoned: 'with', enabled: true },
  { original: 'increase', poisoned: 'decrease', enabled: true },
  { original: 'decrease', poisoned: 'increase', enabled: true },
  { original: 'true', poisoned: 'false', enabled: true },
  { original: 'false', poisoned: 'true', enabled: true },
];

export const DEFAULT_VIEWER_MATRIX: ViewerMatrixEntry[] = [
  {
    viewer: 'Microsoft Word (Desktop Windows/macOS)',
    category: 'Desktop Office',
    status: 'safe',
    notes: 'Renders embedded open fonts accurately when Font Embedding is enabled.',
    mitigation: 'Distribute as .docx or export PDF directly from Word.',
  },
  {
    viewer: 'LibreOffice Writer (Desktop)',
    category: 'Desktop Office',
    status: 'safe',
    notes: 'Supports embedded OpenType fonts and GSUB ligatures.',
    mitigation: 'Verified via local headless LibreOffice visual diff.',
  },
  {
    viewer: 'PDF Exported from Word / LibreOffice',
    category: 'PDF Readers',
    status: 'safe',
    notes: 'Embedded subset font glyphs survive PDF export; copy-paste yields poisoned text.',
    mitigation: 'Best distribution route when Layer E is enabled.',
  },
  {
    viewer: 'Google Docs / Drive Preview',
    category: 'Cloud Viewer',
    status: 'unsafe',
    notes: 'Ignores embedded .docx fonts and substitutes cloud fonts, exposing poisoned values!',
    mitigation: 'Do NOT distribute Layer E .docx via Google Docs; export to PDF first.',
  },
  {
    viewer: 'Word for the Web / OneDrive Preview',
    category: 'Cloud Viewer',
    status: 'unsafe',
    notes: 'May ignore custom embedded fonts in browser preview.',
    mitigation: 'Require desktop Word or distribute PDF exported from Word.',
  },
  {
    viewer: 'Apple Pages / iOS QuickLook',
    category: 'Mobile / macOS',
    status: 'unsafe',
    notes: 'Does not reliably load embedded .docx fonts; may show poisoned numbers.',
    mitigation: 'Export to PDF before sharing with iOS/macOS students.',
  },
  {
    viewer: 'Canvas / Moodle / Blackboard Inline Preview',
    category: 'LMS Preview',
    status: 'partial',
    notes: 'Inline document renderers often strip embedded fonts unless uploaded as PDF.',
    mitigation: 'Disable inline .docx preview or upload exported PDF.',
  },
];

export function makeDefaultPreset(preset: PresetName): EncodeConfig {
  const baseLayerE: LayerEConfig = {
    enabled: false,
    e1_number_poisoning: true,
    e2_word_swaps: false,
    e2_approved_swaps: [],
    e3_letter_cipher: false,
    e3_marked_words: [],
    switch_to_open_font: true,
    exclude_styles: ['Answer Key', 'AnswerKey', 'Header', 'Footer'],
  };

  if (preset === 'light') {
    return {
      preset,
      seed: null,
      layer_a: { enabled: true, intensity: 0.35, chunk_mode: 'nested', bidi_mode: 'overrides', min_word_length: 4 },
      layer_b: { enabled: true, intensity: 0.3, selectors_per_letter: 1, use_supplemental_plane: false, max_expansion_ratio: 6.0, max_total_chars: 500000 },
      layer_c: { enabled: true, intensity: 0.35, enable_homoglyphs: true, enable_zero_width: true, zero_width_rate: 0.25, equations_homoglyphs: false },
      layer_d: { enabled: false, acknowledge_uncopyable: false, intensity: 0.5 },
      layer_e: baseLayerE,
      scope: { ...DEFAULT_SCOPE_CONFIG },
    };
  }
  if (preset === 'maximum') {
    return {
      preset,
      seed: null,
      layer_a: { enabled: true, intensity: 1.0, chunk_mode: 'nested', bidi_mode: 'overrides', min_word_length: 2 },
      layer_b: { enabled: true, intensity: 1.0, selectors_per_letter: 4, use_supplemental_plane: false, max_expansion_ratio: 6.0, max_total_chars: 500000 },
      layer_c: { enabled: true, intensity: 1.0, enable_homoglyphs: true, enable_zero_width: true, zero_width_rate: 0.85, equations_homoglyphs: false },
      layer_d: { enabled: false, acknowledge_uncopyable: false, intensity: 0.5 },
      layer_e: { ...baseLayerE, enabled: true, e1_number_poisoning: true },
      scope: { ...DEFAULT_SCOPE_CONFIG },
    };
  }
  if (preset === 'search_proof') {
    return {
      preset,
      seed: null,
      layer_a: { enabled: false, intensity: 0.75, chunk_mode: 'nested', bidi_mode: 'overrides', min_word_length: 4 },
      layer_b: { enabled: false, intensity: 0.65, selectors_per_letter: 2, use_supplemental_plane: false, max_expansion_ratio: 6.0, max_total_chars: 500000 },
      layer_c: { enabled: true, intensity: 0.85, enable_homoglyphs: true, enable_zero_width: true, zero_width_rate: 0.65, equations_homoglyphs: false },
      layer_d: { enabled: false, acknowledge_uncopyable: false, intensity: 0.5 },
      layer_e: baseLayerE,
      scope: { ...DEFAULT_SCOPE_CONFIG },
    };
  }
  if (preset === 'visual_exact') {
    return {
      preset,
      seed: null,
      layer_a: { enabled: false, intensity: 0.75, chunk_mode: 'nested', bidi_mode: 'overrides', min_word_length: 4 },
      layer_b: { enabled: true, intensity: 0.75, selectors_per_letter: 3, use_supplemental_plane: false, max_expansion_ratio: 6.0, max_total_chars: 500000 },
      layer_c: { enabled: true, intensity: 0.8, enable_homoglyphs: true, enable_zero_width: true, zero_width_rate: 0.55, equations_homoglyphs: false },
      layer_d: { enabled: false, acknowledge_uncopyable: false, intensity: 0.5 },
      layer_e: baseLayerE,
      scope: { ...DEFAULT_SCOPE_CONFIG },
    };
  }
  if (preset === 'pdf_poison') {
    return {
      preset,
      seed: null,
      layer_a: { enabled: false, intensity: 0.75, chunk_mode: 'nested', bidi_mode: 'overrides', min_word_length: 4 },
      layer_b: { enabled: true, intensity: 0.65, selectors_per_letter: 2, use_supplemental_plane: false, max_expansion_ratio: 6.0, max_total_chars: 500000 },
      layer_c: { enabled: true, intensity: 0.75, enable_homoglyphs: true, enable_zero_width: true, zero_width_rate: 0.45, equations_homoglyphs: false },
      layer_d: { enabled: false, acknowledge_uncopyable: false, intensity: 0.5 },
      layer_e: {
        ...baseLayerE,
        enabled: true,
        e1_number_poisoning: true,
        e2_word_swaps: true,
        e2_approved_swaps: DEFAULT_CS_WORD_SWAPS.map((s) => ({ ...s })),
        switch_to_open_font: true,
      },
      scope: { ...DEFAULT_SCOPE_CONFIG },
    };
  }
  // balanced (default)
  return {
    preset: preset === 'custom' ? 'custom' : 'balanced',
    seed: null,
    layer_a: { enabled: true, intensity: 0.98, chunk_mode: 'nested', bidi_mode: 'overrides', min_word_length: 2 },
    layer_b: { enabled: true, intensity: 0.75, selectors_per_letter: 3, use_supplemental_plane: false, max_expansion_ratio: 6.0, max_total_chars: 500000 },
    layer_c: { enabled: true, intensity: 0.8, enable_homoglyphs: true, enable_zero_width: true, zero_width_rate: 0.55, equations_homoglyphs: false },
    layer_d: { enabled: false, acknowledge_uncopyable: false, intensity: 0.5 },
    layer_e: baseLayerE,
    scope: { ...DEFAULT_SCOPE_CONFIG },
  };
}

// ---------------------------------------------------------------------------
// API URL helpers & HTTP client
// ---------------------------------------------------------------------------

const ENV_API_URL = (import.meta.env.VITE_API_URL as string | undefined)?.replace(/\/+$/, '') || '';
const FALLBACK_API_URL = ENV_API_URL || 'http://localhost:8000';

/**
 * In Vite dev mode without explicit VITE_API_URL, keep `/api/...` relative so the
 * Vite proxy forwards it cleanly to http://localhost:8000 without CORS issues.
 */
export function apiUrl(path: string): string {
  if (/^https?:\/\//i.test(path)) return path;
  const normalized = path.startsWith('/') ? path : `/${path}`;
  if (ENV_API_URL) return `${ENV_API_URL}${normalized}`;
  if (import.meta.env.DEV && normalized.startsWith('/api')) {
    return normalized;
  }
  return `${FALLBACK_API_URL}${normalized}`;
}

async function parseError(res: Response): Promise<string> {
  try {
    const data = await res.json();
    if (typeof data?.detail === 'string') return data.detail;
    if (Array.isArray(data?.detail)) {
      return data.detail.map((d: { msg?: string }) => d.msg || JSON.stringify(d)).join('; ');
    }
    return data?.message || `HTTP ${res.status} ${res.statusText}`;
  } catch {
    return `HTTP ${res.status} ${res.statusText}`;
  }
}

export async function getHealth(): Promise<HealthResponse> {
  const res = await fetch(apiUrl('/api/health'));
  if (!res.ok) throw new Error(await parseError(res));
  return res.json();
}

export async function getPresets(): Promise<PresetsResponse> {
  const res = await fetch(apiUrl('/api/presets'));
  if (!res.ok) throw new Error(await parseError(res));
  return res.json();
}

export function uploadFiles(
  files: File[],
  onProgress?: (percent: number) => void
): Promise<UploadResponse> {
  return new Promise((resolve, reject) => {
    const formData = new FormData();
    files.forEach((f) => formData.append('files', f));

    const xhr = new XMLHttpRequest();
    xhr.open('POST', apiUrl('/api/upload'));

    xhr.upload.onprogress = (ev) => {
      if (ev.lengthComputable && onProgress) {
        onProgress(Math.round((ev.loaded / ev.total) * 100));
      }
    };

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText));
        } catch {
          reject(new Error('Invalid JSON response from /api/upload'));
        }
      } else {
        try {
          const err = JSON.parse(xhr.responseText);
          reject(new Error(err?.detail || `Upload failed (${xhr.status})`));
        } catch {
          reject(new Error(`Upload failed (${xhr.status})`));
        }
      }
    };

    xhr.onerror = () => reject(new Error('Network error while uploading files. Is the backend running?'));
    xhr.send(formData);
  });
}

export async function encodeSession(
  sessionId: string,
  config: EncodeConfig,
  fileId?: string
): Promise<EncodeResponse> {
  const res = await fetch(apiUrl(`/api/sessions/${encodeURIComponent(sessionId)}/encode`), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ config, ...(fileId ? { file_id: fileId } : {}) }),
  });
  if (!res.ok) throw new Error(await parseError(res));
  return res.json();
}

export async function previewSession(
  sessionId: string,
  engine: 'libreoffice' | 'word',
  fileId?: string
): Promise<PreviewResponse> {
  const res = await fetch(apiUrl(`/api/sessions/${encodeURIComponent(sessionId)}/preview`), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ engine, ...(fileId ? { file_id: fileId } : {}) }),
  });
  if (!res.ok) throw new Error(await parseError(res));
  return res.json();
}

export async function testSession(
  sessionId: string,
  runLeakMatrix: boolean,
  fileId?: string
): Promise<TestResponse> {
  const res = await fetch(apiUrl(`/api/sessions/${encodeURIComponent(sessionId)}/test`), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ run_leak_matrix: runLeakMatrix, ...(fileId ? { file_id: fileId } : {}) }),
  });
  if (!res.ok) throw new Error(await parseError(res));
  return res.json();
}

export async function runLlmTest(
  sessionId: string,
  payload: LlmTestRequest
): Promise<LlmTestResponse> {
  const res = await fetch(apiUrl(`/api/sessions/${encodeURIComponent(sessionId)}/llm-test`), {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(await parseError(res));
  return res.json();
}

export async function decodeDocument(
  encodedFile: File,
  keyFile: File
): Promise<{ blob: Blob; filename: string }> {
  const formData = new FormData();
  formData.append('encoded_file', encodedFile);
  formData.append('key_file', keyFile);

  const res = await fetch(apiUrl('/api/decode'), {
    method: 'POST',
    body: formData,
  });
  if (!res.ok) throw new Error(await parseError(res));

  const disposition = res.headers.get('Content-Disposition') || '';
  const match = disposition.match(/filename\*?=(?:UTF-8''|")?([^";\n]+)/i);
  const filename = match ? decodeURIComponent(match[1].replace(/"/g, '')) : 'restored_exam.docx';
  const blob = await res.blob();
  return { blob, filename };
}

export async function purgeSession(sessionId: string): Promise<void> {
  try {
    await fetch(apiUrl(`/api/sessions/${encodeURIComponent(sessionId)}`), {
      method: 'DELETE',
    });
  } catch {
    // Ignore network errors during cleanup; client state will still reset.
  }
}
