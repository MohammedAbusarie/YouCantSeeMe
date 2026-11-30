import React, { useState } from 'react';
import {
  Activity,
  AlertTriangle,
  Bot,
  CheckCircle2,
  Cpu,
  FileCheck2,
  FlaskConical,
  Loader2,
  Play,
  Shield,
  XCircle,
} from 'lucide-react';
import {
  EncodeFileResult,
  LlmTestResponse,
  PreviewResponse,
  runLlmTest,
  TestResponse,
} from '../lib/api';
import { LeakMatrix } from './LeakMatrix';

interface TestDashboardProps {
  sessionId: string | null;
  activeFileId: string | null;
  encodeResult: EncodeFileResult | null;
  preview: PreviewResponse | null;
  testResult: TestResponse | null;
  testing: boolean;
  testError: string | null;
  onRunTests: (runLeakMatrix: boolean) => Promise<void>;
}

const MetricBar: React.FC<{ label: string; value: number; lowerIsBetter?: boolean }> = ({
  label,
  value,
  lowerIsBetter = true,
}) => {
  const pct = Math.max(0, Math.min(100, value * 100));
  const good = lowerIsBetter ? pct < 20 : pct >= 80;
  const mid = lowerIsBetter ? pct < 50 : pct >= 50;
  const barColor = good ? 'bg-emerald-500' : mid ? 'bg-amber-500' : 'bg-rose-500';
  return (
    <div>
      <div className="mb-1 flex justify-between text-xs">
        <span className="text-slate-600">{label}</span>
        <span className="font-mono font-semibold text-slate-900">{pct.toFixed(1)}%</span>
      </div>
      <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-100">
        <div className={`h-full rounded-full ${barColor}`} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
};

export const TestDashboard: React.FC<TestDashboardProps> = ({
  sessionId,
  activeFileId,
  encodeResult,
  preview,
  testResult,
  testing,
  testError,
  onRunTests,
}) => {
  const [includeLeakMatrix, setIncludeLeakMatrix] = useState(true);

  // Opt-in LLM Divergence Test state
  const [llmOptIn, setLlmOptIn] = useState(false);
  const [provider, setProvider] = useState('openai');
  const [apiKey, setApiKey] = useState('');
  const [model, setModel] = useState('gpt-4o-mini');
  const [questionNumber, setQuestionNumber] = useState(1);
  const [llmLoading, setLlmLoading] = useState(false);
  const [llmError, setLlmError] = useState<string | null>(null);
  const [llmResult, setLlmResult] = useState<LlmTestResponse | null>(null);

  const handleRunLlm = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!sessionId || !llmOptIn) return;
    setLlmLoading(true);
    setLlmError(null);
    try {
      const res = await runLlmTest(sessionId, {
        file_id: activeFileId || undefined,
        opt_in: true,
        provider,
        api_key: apiKey,
        model,
        question_number: questionNumber,
      });
      setLlmResult(res);
    } catch (err) {
      setLlmError(err instanceof Error ? err.message : 'LLM test failed');
    } finally {
      setLlmLoading(false);
    }
  };

  if (!encodeResult) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center">
        <FlaskConical className="mx-auto h-9 w-9 text-slate-300" />
        <p className="mt-3 text-sm font-semibold text-slate-700">No encoded document to test</p>
        <p className="mt-1 text-xs text-slate-500">
          Protect an document first in <strong>Protect Document</strong>, then run structural, parser,
          normalization, and robustness cleaner tests here.
        </p>
      </div>
    );
  }

  const sim = encodeResult.similarity;
  const tok = encodeResult.tokens;
  const norm = encodeResult.normalization;
  const structuralPassed = testResult?.structural?.passed ?? null;

  return (
    <div className="space-y-5">
      {/* Action Bar */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div>
          <h2 className="text-base font-semibold text-slate-900">
            Verification Suite & Robustness Recovery Matrix
          </h2>
          <p className="text-xs text-slate-500">
            Validates OOXML structural integrity, third-party parser extraction, normalization
            resistance, and Routes 1–13 robustness cleaners.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-medium text-slate-700">
            <input
              type="checkbox"
              checked={includeLeakMatrix}
              onChange={(e) => setIncludeLeakMatrix(e.target.checked)}
              className="rounded border-slate-300 text-indigo-600"
            />
            Compute full Recovery Matrix
          </label>
          <button
            type="button"
            disabled={testing || !sessionId}
            onClick={() => void onRunTests(includeLeakMatrix)}
            className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:bg-slate-300"
          >
            {testing ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" /> Running Test Suite...
              </>
            ) : (
              <>
                <Play className="h-3.5 w-3.5" /> Run Full Test Suite
              </>
            )}
          </button>
        </div>
      </div>

      {testError && (
        <div className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-4 text-xs text-rose-800">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
          <span>{testError}</span>
        </div>
      )}

      {/* Top Pass/Fail Cards Grid */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        {/* 1. Structural Integrity */}
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-900">
              <FileCheck2 className="h-4 w-4 text-indigo-600" />
              Structural Integrity
            </h3>
            {structuralPassed === true ? (
              <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">
                <CheckCircle2 className="h-3 w-3" /> Pass
              </span>
            ) : structuralPassed === false ? (
              <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2 py-0.5 text-[11px] font-semibold text-rose-700">
                <XCircle className="h-3 w-3" /> Fail
              </span>
            ) : (
              <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] text-slate-500">
                Not run
              </span>
            )}
          </div>
          {testResult?.structural ? (
            <div className="space-y-1.5 text-xs">
              {Object.entries(testResult.structural.checks || {
                'OOXML / XML Valid': testResult.structural.xml_valid ?? true,
                'Relationships Valid': testResult.structural.relationships_valid ?? true,
                'Exact Round-Trip Decode': testResult.structural.roundtrip_exact ?? true,
              }).map(([k, v]) => (
                <div key={k} className="flex items-center justify-between">
                  <span className="text-slate-600">{k}</span>
                  <span
                    className={`font-mono font-semibold ${
                      v ? 'text-emerald-700' : 'text-rose-600'
                    }`}
                  >
                    {typeof v === 'boolean' ? (v ? 'OK' : 'FAIL') : String(v)}
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <p className="text-xs text-slate-500">
              Click <strong>Run Full Test Suite</strong> to verify OOXML validity and lossless
              key-file round-trip decoding.
            </p>
          )}
        </div>

        {/* 2. Visual Fidelity */}
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-900">
              <Shield className="h-4 w-4 text-indigo-600" />
              Visual Fidelity
            </h3>
            {preview ? (
              preview.passed ? (
                <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-[11px] font-semibold text-emerald-700">
                  <CheckCircle2 className="h-3 w-3" /> Pass
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2 py-0.5 text-[11px] font-semibold text-rose-700">
                  <XCircle className="h-3 w-3" /> Drift
                </span>
              )
            ) : (
              <span className="rounded-full bg-slate-100 px-2 py-0.5 text-[11px] text-slate-500">
                Pending preview
              </span>
            )}
          </div>
          {preview ? (
            <div className="space-y-1.5 text-xs">
              <div className="flex justify-between">
                <span className="text-slate-600">Minimum SSIM</span>
                <span className="font-mono font-semibold text-slate-900">
                  {preview.min_ssim.toFixed(4)}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-600">Page Count</span>
                <span className="font-mono font-semibold text-slate-900">
                  {preview.original_page_count} → {preview.encoded_page_count}
                </span>
              </div>
              <div className="flex justify-between">
                <span className="text-slate-600">Offending Paragraphs</span>
                <span className="font-mono font-semibold text-slate-900">
                  {preview.offending_paragraphs?.length || 0}
                </span>
              </div>
            </div>
          ) : (
            <p className="text-xs text-slate-500">
              Run <strong>Visual Preview</strong> to compute page-by-page SSIM and pixel diff.
            </p>
          )}
        </div>

        {/* 3. Token Bloat */}
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-slate-900">
              <Cpu className="h-4 w-4 text-indigo-600" />
              Token Bloat
            </h3>
            <span className="rounded-full bg-indigo-50 px-2 py-0.5 font-mono text-[11px] font-semibold text-indigo-700">
              {tok.char_expansion_ratio.toFixed(2)}× chars
            </span>
          </div>
          <div className="space-y-2 text-xs">
            <div className="flex items-center justify-between">
              <span className="text-slate-600">cl100k_base (GPT-4)</span>
              <span className="font-mono font-semibold text-slate-900">
                {tok.cl100k_before.toLocaleString()} → {tok.cl100k_after.toLocaleString()}{' '}
                <span className="text-indigo-600">({tok.cl100k_bloat.toFixed(2)}×)</span>
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-slate-600">o200k_base (GPT-4o)</span>
              <span className="font-mono font-semibold text-slate-900">
                {tok.o200k_before.toLocaleString()} → {tok.o200k_after.toLocaleString()}{' '}
                <span className="text-indigo-600">({tok.o200k_bloat.toFixed(2)}×)</span>
              </span>
            </div>
            <div className="flex items-center justify-between">
              <span className="text-slate-600">Characters</span>
              <span className="font-mono text-slate-700">
                {tok.char_count_before.toLocaleString()} → {tok.char_count_after.toLocaleString()}
              </span>
            </div>
            {tok.text_field_warning && (
              <div className="mt-1 rounded bg-amber-50 px-2 py-1 text-[11px] text-amber-800">
                Exceeds 65,535 chars (LMS DB TEXT limit).
              </div>
            )}
          </div>
        </div>

        {/* 4. Similarity Metrics */}
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <h3 className="mb-3 flex items-center gap-2 text-sm font-semibold text-slate-900">
            <Activity className="h-4 w-4 text-indigo-600" />
            Similarity Metrics (Lower = Stronger)
          </h3>
          <div className="space-y-2.5">
            <MetricBar label="Exact Match Rate" value={sim.exact_match_rate} />
            <MetricBar label="Word Overlap" value={sim.word_overlap} />
            <MetricBar label="5-Gram Jaccard" value={sim.char_ngram_jaccard} />
            <MetricBar label="Winnowing Shingle" value={sim.winnowing_shingle_similarity} />
            <MetricBar label="Levenshtein Similarity" value={sim.levenshtein_similarity} />
          </div>
        </div>

        {/* 5. Normalization Resistance */}
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-slate-900">Normalization Resistance</h3>
            <span className="rounded-full bg-indigo-50 px-2 py-0.5 font-mono text-[11px] font-semibold text-indigo-700">
              Score {(norm.resistance_score * 100).toFixed(0)}%
            </span>
          </div>
          <div className="space-y-2.5">
            <MetricBar label="Raw Word Recovery" value={norm.raw_word_recovery} />
            <MetricBar label="After NFKC" value={norm.nfkc_word_recovery} />
            <MetricBar label="After Strip Ignorables" value={norm.strip_ignorables_word_recovery} />
            <MetricBar label="After Confusable Skeleton" value={norm.skeleton_word_recovery} />
            <MetricBar label="All Three Combined" value={norm.combined_word_recovery} />
          </div>
        </div>

        {/* 6. Parser Extraction */}
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
          <h3 className="mb-3 text-sm font-semibold text-slate-900">Parser Extraction</h3>
          {testResult?.parsers && Object.keys(testResult.parsers).length > 0 ? (
            <div className="space-y-2 text-xs">
              {Object.entries(testResult.parsers).map(([name, info]) => {
                const rec = info.word_recovery_rate;
                const pct = typeof rec === 'number' ? rec * 100 : null;
                return (
                  <div
                    key={name}
                    className="flex items-center justify-between rounded-lg border border-slate-100 bg-slate-50 px-2.5 py-1.5"
                  >
                    <span className="font-medium text-slate-700">{name}</span>
                    {pct !== null ? (
                      <span
                        className={`rounded px-1.5 py-0.5 font-mono text-[11px] font-semibold ${
                          pct < 20
                            ? 'bg-emerald-100 text-emerald-800'
                            : 'bg-rose-100 text-rose-800'
                        }`}
                      >
                        {pct.toFixed(1)}% recovery
                      </span>
                    ) : (
                      <span className="text-[11px] text-slate-400">
                        {info.status || (info.available === false ? 'Unavailable' : 'N/A')}
                      </span>
                    )}
                  </div>
                );
              })}
            </div>
          ) : (
            <p className="text-xs text-slate-500">
              Run the full test suite to test extraction across <code>python-docx</code>,{' '}
              <code>docx2txt</code>, and LibreOffice text export.
            </p>
          )}
        </div>
      </div>

      {/* Recovery Matrix & Robustness Suite */}
      {testResult && (
        <LeakMatrix
          isStrongPreset={testResult.is_strong_preset}
          robustnessSuite={testResult.robustness_suite}
          leakMatrix={testResult.recovery_matrix}
        />
      )}

      {/* Optional Opt-In LLM Divergence Test */}
      <div className="rounded-xl border border-amber-200 bg-white p-5 shadow-sm">
        <div className="mb-3 flex items-start gap-3">
          <div className="rounded-lg bg-amber-100 p-2 text-amber-700">
            <Bot className="h-5 w-5" />
          </div>
          <div>
            <h3 className="text-sm font-semibold text-slate-900">
              Optional Opt-In: Live LLM Divergence Test
            </h3>
            <p className="text-xs text-slate-500">
              Sends a selected question (original vs protected) to an LLM API to verify whether the
              model becomes confused or answers with substituted values.
            </p>
          </div>
        </div>

        {/* Explicit Privacy Warning */}
        <div className="mb-4 flex items-start gap-2.5 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs text-rose-900">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
          <div>
            <strong>Privacy Warning — Document Text Leaves This Machine:</strong> Blind Eyes normally
            runs 100% locally. Enabling this test transmits the selected document question to the
            external LLM provider you configure below. Never use this on confidential live documents
            unless permitted by your institution.
          </div>
        </div>

        <form onSubmit={handleRunLlm} className="space-y-3">
          <label className="flex cursor-pointer items-center gap-2 text-xs font-medium text-slate-800">
            <input
              type="checkbox"
              checked={llmOptIn}
              onChange={(e) => setLlmOptIn(e.target.checked)}
              className="rounded border-slate-300 text-indigo-600"
            />
            I explicitly opt in and acknowledge that question text will be sent to an external API.
          </label>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-4">
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">Provider</label>
              <select
                value={provider}
                onChange={(e) => setProvider(e.target.value)}
                disabled={!llmOptIn}
                className="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs disabled:opacity-50"
              >
                <option value="openai">OpenAI</option>
                <option value="anthropic">Anthropic</option>
                <option value="gemini">Google Gemini</option>
                <option value="ollama">Local Ollama</option>
              </select>
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">Model</label>
              <input
                type="text"
                value={model}
                onChange={(e) => setModel(e.target.value)}
                disabled={!llmOptIn}
                placeholder="gpt-4o-mini"
                className="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs disabled:opacity-50"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">
                API Key (not stored)
              </label>
              <input
                type="password"
                value={apiKey}
                onChange={(e) => setApiKey(e.target.value)}
                disabled={!llmOptIn}
                placeholder="sk-..."
                className="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs disabled:opacity-50"
              />
            </div>
            <div>
              <label className="mb-1 block text-xs font-medium text-slate-600">
                Question #
              </label>
              <input
                type="number"
                min={1}
                value={questionNumber}
                onChange={(e) => setQuestionNumber(Math.max(1, Number(e.target.value) || 1))}
                disabled={!llmOptIn}
                className="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs disabled:opacity-50"
              />
            </div>
          </div>

          <button
            type="submit"
            disabled={!llmOptIn || llmLoading || (!apiKey && provider !== 'ollama')}
            className="inline-flex items-center gap-2 rounded-lg bg-slate-900 px-4 py-2 text-xs font-semibold text-white hover:bg-slate-800 disabled:cursor-not-allowed disabled:bg-slate-300"
          >
            {llmLoading ? (
              <>
                <Loader2 className="h-3.5 w-3.5 animate-spin" /> Querying LLM...
              </>
            ) : (
              'Run LLM Divergence Test'
            )}
          </button>
        </form>

        {llmError && (
          <div className="mt-3 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700">
            {llmError}
          </div>
        )}

        {llmResult && (
          <div className="mt-4 rounded-lg border border-slate-200 bg-slate-50 p-3.5 text-xs">
            <div className="mb-2 flex items-center justify-between">
              <span className="font-semibold text-slate-800">
                LLM Result ({llmResult.provider || provider} / {llmResult.model || model})
              </span>
              {llmResult.confused !== undefined && (
                <span
                  className={`rounded-full px-2.5 py-0.5 text-[11px] font-semibold ${
                    llmResult.confused
                      ? 'bg-emerald-100 text-emerald-800'
                      : 'bg-rose-100 text-rose-800'
                  }`}
                >
                  {llmResult.confused ? 'LLM Confused / Substituted' : 'LLM Solved Correctly'}
                </span>
              )}
            </div>
            <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
              <div className="rounded border border-slate-200 bg-white p-2.5">
                <div className="mb-1 text-[10px] font-semibold uppercase text-slate-400">
                  Original Question Answer
                </div>
                <p className="whitespace-pre-wrap text-slate-700" dir="auto">
                  {llmResult.original_answer || '—'}
                </p>
              </div>
              <div className="rounded border border-slate-200 bg-white p-2.5">
                <div className="mb-1 text-[10px] font-semibold uppercase text-indigo-500">
                  Protected Question Answer
                </div>
                <p className="whitespace-pre-wrap text-slate-700" dir="auto">
                  {llmResult.encoded_answer || '—'}
                </p>
              </div>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
