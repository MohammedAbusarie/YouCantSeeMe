import React, { useCallback, useEffect, useState } from 'react';
import {
  Accessibility,
  AlertTriangle,
  CheckCircle2,
  Code2,
  Download,
  Eye,
  FileBarChart2,
  FileKey2,
  FileText,
  FlaskConical,
  Info,
  KeyRound,
  Loader2,
  Shield,
  ShieldCheck,
  Sliders,
  Trash2,
} from 'lucide-react';
import {
  apiUrl,
  DEFAULT_CS_WORD_SWAPS,
  DEFAULT_VIEWER_MATRIX,
  EncodeConfig,
  EncodeFileResult,
  encodeSession,
  getHealth,
  getPresets,
  HealthResponse,
  makeDefaultPreset,
  PreviewResponse,
  previewSession,
  purgeSession,
  TestResponse,
  testSession,
  TargetPdfResponse,
  UploadedFileEntry,
  uploadFiles,
  uploadTargetPdf,
  ViewerMatrixEntry,
  WordSwapPair,
} from './lib/api';
import { UploadPanel } from './components/UploadPanel';
import { LayerPanel } from './components/LayerPanel';
import { LayerEPanel } from './components/LayerEPanel';
import { ScopePanel } from './components/ScopePanel';
import { PreviewDiff } from './components/PreviewDiff';
import { MachineView } from './components/MachineView';
import { TestDashboard } from './components/TestDashboard';
import { DecodeTab } from './components/DecodeTab';
import { AboutLimits } from './components/AboutLimits';

type TopTab = 'protect' | 'preview' | 'machine' | 'test' | 'decode' | 'about';
type ConfigSubTab = 'layers' | 'layer_e' | 'scope';

export default function App() {
  const [activeTab, setActiveTab] = useState<TopTab>('protect');
  const [configSubTab, setConfigSubTab] = useState<ConfigSubTab>('layers');

  // Backend health & presets
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState(false);
  const [presetMap, setPresetMap] = useState<
    Record<'light' | 'balanced' | 'maximum' | 'search_proof' | 'visual_exact' | 'pdf_variant', EncodeConfig>
  >(() => ({
    light: makeDefaultPreset('light'),
    balanced: makeDefaultPreset('balanced'),
    maximum: makeDefaultPreset('maximum'),
    search_proof: makeDefaultPreset('search_proof'),
    visual_exact: makeDefaultPreset('visual_exact'),
    pdf_variant: makeDefaultPreset('pdf_variant'),
  }));
  const [defaultWordSwaps, setDefaultWordSwaps] = useState<WordSwapPair[]>(DEFAULT_CS_WORD_SWAPS);
  const [viewerMatrix, setViewerMatrix] = useState<ViewerMatrixEntry[]>(DEFAULT_VIEWER_MATRIX);

  // Session & upload state
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [files, setFiles] = useState<UploadedFileEntry[]>([]);
  const [activeFileId, setActiveFileId] = useState<string | null>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [targetPdfInfo, setTargetPdfInfo] = useState<Record<string, TargetPdfResponse>>({});
  const [targetPdfColor, setTargetPdfColor] = useState<string>('blue');
  const [targetPdfUploading, setTargetPdfUploading] = useState(false);
  const [targetPdfError, setTargetPdfError] = useState<string | null>(null);

  // Configuration & encode results
  const [config, setConfig] = useState<EncodeConfig>(() => makeDefaultPreset('balanced'));
  const [encoding, setEncoding] = useState(false);
  const [encodeError, setEncodeError] = useState<string | null>(null);
  const [encodeResults, setEncodeResults] = useState<Record<string, EncodeFileResult>>({});

  // Visual preview state
  const [previewEngine, setPreviewEngine] = useState<'libreoffice' | 'word'>('libreoffice');
  const [previews, setPreviews] = useState<Record<string, PreviewResponse>>({});
  const [previewLoading, setPreviewLoading] = useState(false);
  const [previewError, setPreviewError] = useState<string | null>(null);

  // Test suite & recovery matrix state
  const [testResults, setTestResults] = useState<Record<string, TestResponse>>({});
  const [testing, setTesting] = useState(false);
  const [testError, setTestError] = useState<string | null>(null);

  // Fetch health & presets on mount
  const refreshHealth = useCallback(async () => {
    try {
      const h = await getHealth();
      setHealth(h);
      setHealthError(false);
      if (!h.libreoffice && h.word) {
        setPreviewEngine('word');
      }
    } catch {
      setHealth(null);
      setHealthError(true);
    }
  }, []);

  useEffect(() => {
    void refreshHealth();
    const timer = setInterval(() => void refreshHealth(), 30000);
    return () => clearInterval(timer);
  }, [refreshHealth]);

  useEffect(() => {
    void (async () => {
      try {
        const data = await getPresets();
        if (data.presets) {
          setPresetMap(data.presets);
          if (data.presets.balanced) {
            setConfig(data.presets.balanced);
          }
        }
        if (Array.isArray(data.default_word_swaps) && data.default_word_swaps.length > 0) {
          setDefaultWordSwaps(data.default_word_swaps);
        }
        if (Array.isArray(data.viewer_matrix) && data.viewer_matrix.length > 0) {
          setViewerMatrix(data.viewer_matrix);
        }
      } catch {
        // Keep local defaults if backend is offline at boot
      }
    })();
  }, []);

  const activeFile = files.find((f) => f.file_id === activeFileId) || files[0] || null;
  const activeEncodeResult = activeFile ? encodeResults[activeFile.file_id] || null : null;
  const activePreview = activeFile ? previews[activeFile.file_id] || null : null;
  const activeTest = activeFile ? testResults[activeFile.file_id] || null : null;

  const handleUpload = async (selectedFiles: File[]) => {
    setUploading(true);
    setUploadProgress(0);
    setUploadError(null);
    setEncodeError(null);
    try {
      const res = await uploadFiles(selectedFiles, setUploadProgress);
      setSessionId(res.session_id);
      setFiles(res.files);
      setActiveFileId(res.files[0]?.file_id || null);
      setEncodeResults({});
      setPreviews({});
      setTestResults({});
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : 'Upload failed.');
    } finally {
      setUploading(false);
    }
  };

  const handleSelectPreset = (
    preset: 'light' | 'balanced' | 'maximum' | 'search_proof' | 'visual_exact' | 'pdf_variant'
  ) => {
    const base = presetMap[preset] || makeDefaultPreset(preset);
    setConfig({
      ...base,
      preset,
      scope: { ...config.scope },
    });
  };

  const handleEncode = async () => {
    if (!sessionId || files.length === 0) return;
    setEncoding(true);
    setEncodeError(null);
    try {
      const res = await encodeSession(sessionId, config);
      const map: Record<string, EncodeFileResult> = {};
      res.results.forEach((r) => {
        map[r.file_id] = r;
      });
      setEncodeResults(map);
      setPreviews({});
      setTestResults({});
    } catch (err) {
      setEncodeError(err instanceof Error ? err.message : 'Encoding failed.');
    } finally {
      setEncoding(false);
    }
  };

  const handleRunPreview = async () => {
    if (!sessionId || !activeFile) return;
    setPreviewLoading(true);
    setPreviewError(null);
    try {
      const res = await previewSession(sessionId, previewEngine, activeFile.file_id);
      setPreviews((prev) => ({ ...prev, [activeFile.file_id]: res }));
    } catch (err) {
      setPreviewError(err instanceof Error ? err.message : 'Visual preview failed.');
    } finally {
      setPreviewLoading(false);
    }
  };

  const handleRunTests = async (runLeakMatrix: boolean) => {
    if (!sessionId || !activeFile) return;
    setTesting(true);
    setTestError(null);
    try {
      const res = await testSession(sessionId, runLeakMatrix, activeFile.file_id);
      setTestResults((prev) => ({ ...prev, [activeFile.file_id]: res }));
    } catch (err) {
      setTestError(err instanceof Error ? err.message : 'Test suite failed.');
    } finally {
      setTesting(false);
    }
  };

  const handlePurgeSession = async () => {
    if (sessionId) {
      await purgeSession(sessionId);
    }
    setSessionId(null);
    setFiles([]);
    setActiveFileId(null);
    setEncodeResults({});
    setPreviews({});
    setTestResults({});
    setUploadError(null);
    setEncodeError(null);
    setPreviewError(null);
    setTestError(null);
    setActiveTab('protect');
  };

  const navItems: { id: TopTab; label: string; icon: React.ComponentType<{ className?: string }> }[] =
    [
      { id: 'protect', label: 'Protect Document', icon: Shield },
      { id: 'preview', label: 'Visual Preview', icon: Eye },
      { id: 'machine', label: 'Machine View', icon: Code2 },
      { id: 'test', label: 'Test & Recovery Matrix', icon: FlaskConical },
      { id: 'decode', label: 'Decode', icon: KeyRound },
      { id: 'about', label: 'About & Limits', icon: Info },
    ];

  return (
    <div className="flex min-h-screen flex-col bg-slate-50 text-slate-900">
      {/* Top Header */}
      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          {/* Brand */}
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-sm">
              <ShieldCheck className="h-5 w-5" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-base font-bold tracking-tight text-slate-900">Blind Eyes</h1>
                {health?.version && (
                  <span className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[10px] font-medium text-slate-500">
                    v{health.version}
                  </span>
                )}
              </div>
              <p className="text-[11px] text-slate-500">Academic Document Integrity Studio</p>
            </div>
          </div>

          {/* Live Backend Health & Session Purge */}
          <div className="flex flex-wrap items-center gap-2.5">
            <div className="flex items-center gap-2 rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs">
              <span
                className={`h-2 w-2 rounded-full ${
                  health && !healthError ? 'bg-emerald-500' : 'bg-rose-500'
                }`}
              />
              <span className="font-medium text-slate-700">
                {health && !healthError ? 'Backend Online' : 'Backend Offline'}
              </span>
              {health && !healthError && (
                <span className="hidden items-center gap-1.5 border-l border-slate-200 pl-2 text-[11px] text-slate-500 sm:inline-flex">
                  <span className={health.libreoffice ? 'text-emerald-700' : 'text-slate-400'}>
                    LO: {health.libreoffice ? 'OK' : 'N/A'}
                  </span>
                  <span>·</span>
                  <span className={health.word ? 'text-emerald-700' : 'text-slate-400'}>
                    Word: {health.word ? 'OK' : 'N/A'}
                  </span>
                </span>
              )}
            </div>

            {sessionId && (
              <button
                type="button"
                onClick={() => void handlePurgeSession()}
                className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-3 py-1.5 text-xs font-semibold text-rose-700 transition-colors hover:bg-rose-100"
                title="Delete uploaded & generated files from this session"
              >
                <Trash2 className="h-3.5 w-3.5" />
                Purge Session
              </button>
            )}
          </div>
        </div>

        {/* Navigation Tabs */}
        <div className="border-t border-slate-100 bg-slate-50/70">
          <nav className="mx-auto flex max-w-7xl gap-1 overflow-x-auto px-4 sm:px-6">
            {navItems.map((item) => {
              const Icon = item.icon;
              const active = activeTab === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => setActiveTab(item.id)}
                  className={`inline-flex shrink-0 items-center gap-2 border-b-2 px-3.5 py-2.5 text-xs font-semibold transition-colors ${
                    active
                      ? 'border-indigo-600 text-indigo-700'
                      : 'border-transparent text-slate-600 hover:border-slate-300 hover:text-slate-900'
                  }`}
                >
                  <Icon className="h-3.5 w-3.5" />
                  {item.label}
                </button>
              );
            })}
          </nav>
        </div>
      </header>

      {/* Persistent Download Bar when an encoded file is ready */}
      {activeEncodeResult && (
        <div className="border-b border-indigo-200 bg-indigo-50/80">
          <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-3 px-4 py-2.5 sm:px-6">
            <div className="flex items-center gap-2 text-xs text-indigo-950">
              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-600" />
              <span className="font-semibold" dir="auto">
                {activeEncodeResult.filename}
              </span>
              <span className="invisible runs-indigo-700 sm:inline">
                · Word recovery: {(activeEncodeResult.similarity.word_recovery_rate * 100).toFixed(1)}%
                · Bloat: {activeEncodeResult.tokens.cl100k_bloat.toFixed(2)}×
                {activeEncodeResult.target_coverage && (
                  <> · Highlight coverage: {activeEncodeResult.target_coverage.coverage_percent.toFixed(1)}%</>
                )}
              </span>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <a
                href={apiUrl(activeEncodeResult.downloads.encoded)}
                download
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700"
              >
                <Download className="h-3.5 w-3.5" /> Encoded .docx
              </a>
              {activeEncodeResult.downloads.encoded_pdf && (
                <a
                  href={apiUrl(activeEncodeResult.downloads.encoded_pdf)}
                  download
                  className="inline-flex items-center gap-1.5 rounded-lg bg-sky-600 px-3 py-1.5 text-xs font-semibold text-white shadow-sm hover:bg-sky-700"
                >
                  <Download className="h-3.5 w-3.5" /> Encoded .pdf
                </a>
              )}
              <a
                href={apiUrl(activeEncodeResult.downloads.key)}
                download
                className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-300 bg-white px-3 py-1.5 text-xs font-semibold text-indigo-800 hover:bg-indigo-50"
              >
                <FileKey2 className="h-3.5 w-3.5" /> Decode Key .json
              </a>
              {activeEncodeResult.downloads.accessible && (
                <a
                  href={apiUrl(activeEncodeResult.downloads.accessible)}
                  download
                  className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-300 bg-emerald-50 px-3 py-1.5 text-xs font-semibold text-emerald-800 hover:bg-emerald-100"
                >
                  <Accessibility className="h-3.5 w-3.5" /> Accessible Copy .docx
                </a>
              )}
              {activeTest?.downloads?.report_html && (
                <a
                  href={apiUrl(activeTest.downloads.report_html)}
                  target="_blank"
                  rel="noreferrer"
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                >
                  <FileBarChart2 className="h-3.5 w-3.5" /> Test Report .html
                </a>
              )}
            </div>
          </div>
        </div>
      )}

      {/* Main Content */}
      <main className="mx-auto w-full max-w-7xl flex-1 px-4 py-6 sm:px-6">
        {activeTab === 'protect' && (
          <div className="grid grid-cols-1 gap-6 lg:grid-cols-12">
            {/* Left Column: Upload & Action CTA */}
            <div className="space-y-4 lg:col-span-5">
              <UploadPanel
                files={files}
                activeFileId={activeFile?.file_id || null}
                onSelectFile={setActiveFileId}
                onUpload={handleUpload}
                uploading={uploading}
                uploadProgress={uploadProgress}
                uploadError={uploadError}
              />

              {/* Mirrored Highlighted PDF (Targeted Areas) */}
              {sessionId && activeFile && (
                <div className="rounded-xl border border-sky-200 bg-white p-5 shadow-sm">
                  <div className="mb-2 flex items-center justify-between gap-2">
                    <div>
                      <h3 className="text-sm font-semibold text-slate-900">
                        2. Mirrored Highlighted PDF (Optional)
                      </h3>
                      <p className="text-xs text-slate-500">
                        Upload a the external detector/highlighted PDF to target only highlighted areas.
                      </p>
                    </div>
                    <select
                      value={targetPdfColor}
                      onChange={(e) => setTargetPdfColor(e.target.value)}
                      className="rounded-md border border-slate-300 bg-white px-2 py-1 text-xs text-slate-700"
                      title="Highlight color"
                    >
                      <option value="blue">Blue / Cyan</option>
                      <option value="yellow">Yellow</option>
                      <option value="green">Green</option>
                      <option value="pink">Pink / Red</option>
                      <option value="any">Any Color</option>
                    </select>
                  </div>

                  <label className="mt-2 flex cursor-pointer items-center justify-center rounded-lg border border-dashed border-sky-300 bg-sky-50/50 px-3 py-2.5 text-xs font-medium text-sky-800 hover:bg-sky-50">
                    <input
                      type="file"
                      accept=".pdf"
                      className="hidden"
                      disabled={targetPdfUploading}
                      onChange={async (e) => {
                        const file = e.target.files?.[0];
                        if (!file || !sessionId || !activeFile) return;
                        setTargetPdfUploading(true);
                        setTargetPdfError(null);
                        try {
                          const res = await uploadTargetPdf(
                            sessionId,
                            file,
                            activeFile.file_id,
                            targetPdfColor
                          );
                          setTargetPdfInfo((prev) => ({ ...prev, [activeFile.file_id]: res }));
                          setConfig((prev) => ({
                            ...prev,
                            scope: { ...prev.scope, target_only_highlighted: true },
                          }));
                        } catch (err) {
                          setTargetPdfError(
                            err instanceof Error ? err.message : 'Failed to parse PDF'
                          );
                        } finally {
                          setTargetPdfUploading(false);
                          e.target.value = '';
                        }
                      }}
                    />
                    {targetPdfUploading
                      ? 'Extracting highlights…'
                      : targetPdfInfo[activeFile.file_id]
                      ? 'Replace Highlighted PDF'
                      : 'Choose Mirrored Highlighted .pdf'}
                  </label>

                  {targetPdfError && (
                    <p className="mt-2 text-xs text-rose-700">{targetPdfError}</p>
                  )}

                  {targetPdfInfo[activeFile.file_id] && (
                    <div className="mt-3 space-y-2 rounded-lg bg-slate-50 p-3 text-xs text-slate-700">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span>
                          <strong>{targetPdfInfo[activeFile.file_id].phrase_count}</strong> phrases ·{' '}
                          <strong>{targetPdfInfo[activeFile.file_id].highlighted_word_count}</strong>{' '}
                          words ({targetPdfInfo[activeFile.file_id].highlighted_ratio}%)
                        </span>
                        <label className="inline-flex cursor-pointer items-center gap-1.5 font-medium text-sky-900">
                          <input
                            type="checkbox"
                            checked={Boolean(config.scope.target_only_highlighted)}
                            onChange={(e) =>
                              setConfig((prev) => ({
                                ...prev,
                                scope: {
                                  ...prev.scope,
                                  target_only_highlighted: e.target.checked,
                                },
                              }))
                            }
                            className="rounded border-slate-300 text-sky-600"
                          />
                          Target highlights only
                        </label>
                      </div>
                    </div>
                  )}
                </div>
              )}

              {/* Primary Protect Action Card */}
              <div className="rounded-xl border border-indigo-200 bg-white p-5 shadow-sm">
                <div className="mb-3 flex items-center justify-between">
                  <div>
                    <h3 className="text-sm font-semibold text-slate-900">
                      3. Protect & Generate Keys
                    </h3>
                    <p className="text-xs text-slate-500">
                      Generates Protected .docx, lossless Decode Key, & Accessible Copy.
                    </p>
                  </div>
                </div>

                {encodeError && (
                  <div className="mb-3 flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-800">
                    <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
                    <span>{encodeError}</span>
                  </div>
                )}

                <button
                  type="button"
                  disabled={!sessionId || files.length === 0 || encoding}
                  onClick={() => void handleEncode()}
                  className="flex w-full items-center justify-center gap-2 rounded-xl bg-indigo-600 px-5 py-3 text-sm font-semibold text-white shadow-sm transition-all hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-slate-300"
                >
                  {encoding ? (
                    <>
                      <Loader2 className="h-4 w-4 animate-spin" /> Protecting{' '}
                      {files.length > 1 ? `${files.length} Exams...` : 'Document...'}
                    </>
                  ) : (
                    <>
                      <ShieldCheck className="h-4 w-4" /> Protect{' '}
                      {files.length > 1 ? `All ${files.length} Exams` : 'Document Document'}
                    </>
                  )}
                </button>

                {activeEncodeResult && (
                  <div className="mt-3 grid grid-cols-3 gap-2 border-t border-slate-100 pt-3 text-center">
                    <button
                      type="button"
                      onClick={() => setActiveTab('preview')}
                      className="rounded-lg border border-slate-200 bg-slate-50 px-2 py-2 text-[11px] font-semibold text-slate-700 hover:border-indigo-300 hover:text-indigo-700"
                    >
                      Visual Preview →
                    </button>
                    <button
                      type="button"
                      onClick={() => setActiveTab('machine')}
                      className="rounded-lg border border-slate-200 bg-slate-50 px-2 py-2 text-[11px] font-semibold text-slate-700 hover:border-indigo-300 hover:text-indigo-700"
                    >
                      Machine View →
                    </button>
                    <button
                      type="button"
                      onClick={() => setActiveTab('test')}
                      className="rounded-lg border border-slate-200 bg-slate-50 px-2 py-2 text-[11px] font-semibold text-slate-700 hover:border-indigo-300 hover:text-indigo-700"
                    >
                      Run Tests →
                    </button>
                  </div>
                )}
              </div>
            </div>

            {/* Right Column: Configuration Tabs */}
            <div className="lg:col-span-7">
              <div className="rounded-xl border border-slate-200 bg-white shadow-sm">
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 px-5 pt-4">
                  <div>
                    <h2 className="text-base font-semibold text-slate-900">
                      2. Protection Configuration
                    </h2>
                    <p className="mb-3 text-xs text-slate-500">
                      Choose a preset or fine-tune individual Unicode, font-substitution, and scope
                      layers.
                    </p>
                  </div>

                  <div className="flex gap-1">
                    {(
                      [
                        { id: 'layers', label: 'Layers A–D', icon: Sliders },
                        { id: 'layer_e', label: 'Layer E Substitution', icon: FlaskConical },
                        { id: 'scope', label: 'Scope & Exclusions', icon: FileText },
                      ] as {
                        id: ConfigSubTab;
                        label: string;
                        icon: React.ComponentType<{ className?: string }>;
                      }[]
                    ).map((t) => {
                      const Icon = t.icon;
                      const active = configSubTab === t.id;
                      return (
                        <button
                          key={t.id}
                          type="button"
                          onClick={() => setConfigSubTab(t.id)}
                          className={`inline-flex items-center gap-1.5 border-b-2 px-3 py-2 text-xs font-semibold transition-colors ${
                            active
                              ? 'border-indigo-600 text-indigo-700'
                              : 'border-transparent text-slate-500 hover:text-slate-800'
                          }`}
                        >
                          <Icon className="h-3.5 w-3.5" />
                          {t.label}
                          {t.id === 'layer_e' && config.layer_e.enabled && (
                            <span className="h-1.5 w-1.5 rounded-full bg-indigo-600" />
                          )}
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div className="p-5">
                  {configSubTab === 'layers' && (
                    <LayerPanel
                      config={config}
                      onSelectPreset={handleSelectPreset}
                      onChange={setConfig}
                      onOpenLayerE={() => setConfigSubTab('layer_e')}
                    />
                  )}
                  {configSubTab === 'layer_e' && (
                    <LayerEPanel
                      config={config}
                      onChange={setConfig}
                      defaultWordSwaps={defaultWordSwaps}
                      viewerMatrix={viewerMatrix}
                      detectedCandidates={activeFile?.inspection?.e2_candidates || []}
                      detectedFonts={activeFile?.inspection?.fonts || []}
                      encodeResult={activeEncodeResult}
                    />
                  )}
                  {configSubTab === 'scope' && (
                    <ScopePanel config={config} onChange={setConfig} />
                  )}
                </div>
              </div>
            </div>
          </div>
        )}

        {activeTab === 'preview' && (
          <PreviewDiff
            sessionId={sessionId}
            activeFileId={activeFile?.file_id || null}
            hasEncoded={Boolean(activeEncodeResult)}
            health={health}
            preview={activePreview}
            loading={previewLoading}
            error={previewError}
            engine={previewEngine}
            onEngineChange={setPreviewEngine}
            onRunPreview={handleRunPreview}
          />
        )}

        {activeTab === 'machine' && (
          <MachineView
            paragraphs={activeEncodeResult?.machine_view || []}
            filename={activeEncodeResult?.filename}
          />
        )}

        {activeTab === 'test' && (
          <TestDashboard
            sessionId={sessionId}
            activeFileId={activeFile?.file_id || null}
            encodeResult={activeEncodeResult}
            preview={activePreview}
            testResult={activeTest}
            testing={testing}
            testError={testError}
            onRunTests={handleRunTests}
          />
        )}

        {activeTab === 'decode' && <DecodeTab />}

        {activeTab === 'about' && <AboutLimits />}
      </main>

      {/* Footer */}
      <footer className="border-t border-slate-200 bg-white py-3 text-center text-[11px] text-slate-400">
        Blind Eyes — local-first document-fidelity research studio · files never leave this machine
        unless you explicitly opt in to the LLM test.
      </footer>
    </div>
  );
}
