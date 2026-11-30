import React, { useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Columns2,
  Eye,
  Layers,
  Loader2,
  Play,
  XCircle,
} from 'lucide-react';
import { apiUrl, HealthResponse, PreviewResponse } from '../lib/api';

interface PreviewDiffProps {
  sessionId: string | null;
  activeFileId: string | null;
  hasEncoded: boolean;
  health: HealthResponse | null;
  preview: PreviewResponse | null;
  loading: boolean;
  error: string | null;
  engine: 'libreoffice' | 'word';
  onEngineChange: (engine: 'libreoffice' | 'word') => void;
  onRunPreview: () => Promise<void>;
}

export const PreviewDiff: React.FC<PreviewDiffProps> = ({
  sessionId,
  hasEncoded,
  health,
  preview,
  loading,
  error,
  engine,
  onEngineChange,
  onRunPreview,
}) => {
  const [pageIdx, setPageIdx] = useState(0);
  const [showRedOverlay, setShowRedOverlay] = useState(false);
  const [overlayOpacity, setOverlayOpacity] = useState(0.65);
  const [viewMode, setViewMode] = useState<'side_by_side' | 'diff_only'>('side_by_side');

  const pages = preview?.pages || [];
  const safeIdx = Math.min(pageIdx, Math.max(0, pages.length - 1));
  const currentPage = pages[safeIdx] || null;

  const loAvailable = health ? health.libreoffice : true;
  const wordAvailable = health ? health.word : false;

  return (
    <div className="space-y-5">
      {/* Control Header */}
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div>
          <h2 className="text-base font-semibold text-slate-900">
            Visual Fidelity & Pixel-Diff Preview
          </h2>
          <p className="text-xs text-slate-500">
            Renders original and protected documents page-by-page to verify human visual identity
            (SSIM & page count match).
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-3">
          {/* Engine Switcher */}
          <div className="inline-flex rounded-lg border border-slate-200 bg-slate-100 p-0.5 text-xs">
            <button
              type="button"
              disabled={!loAvailable}
              onClick={() => onEngineChange('libreoffice')}
              className={`rounded-md px-3 py-1.5 font-medium transition-all ${
                engine === 'libreoffice'
                  ? 'bg-white text-indigo-700 shadow-sm'
                  : 'text-slate-600 hover:text-slate-900 disabled:cursor-not-allowed disabled:opacity-40'
              }`}
            >
              LibreOffice {!loAvailable && '(N/A)'}
            </button>
            <button
              type="button"
              disabled={!wordAvailable}
              onClick={() => onEngineChange('word')}
              className={`rounded-md px-3 py-1.5 font-medium transition-all ${
                engine === 'word'
                  ? 'bg-white text-indigo-700 shadow-sm'
                  : 'text-slate-600 hover:text-slate-900 disabled:cursor-not-allowed disabled:opacity-40'
              }`}
            >
              MS Word {!wordAvailable && '(N/A)'}
            </button>
          </div>

          <button
            type="button"
            disabled={!sessionId || !hasEncoded || loading}
            onClick={() => {
              setPageIdx(0);
              void onRunPreview();
            }}
            className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-semibold text-white shadow-sm transition-colors hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-slate-300"
          >
            {loading ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" /> Rendering Pages...
              </>
            ) : (
              <>
                <Play className="h-3.5 w-3.5" /> Render Visual Diff
              </>
            )}
          </button>
        </div>
      </div>

      {!hasEncoded && (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center">
          <Eye className="mx-auto h-9 w-9 text-slate-300" />
          <p className="mt-3 text-sm font-semibold text-slate-700">No protected document yet</p>
          <p className="mt-1 text-xs text-slate-500">
            Upload and encode an document in the <strong>Protect Document</strong> tab first, then render a
            visual diff here.
          </p>
        </div>
      )}

      {error && (
        <div className="flex items-start gap-2.5 rounded-xl border border-rose-200 bg-rose-50 p-4 text-xs text-rose-800">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
          <span>{error}</span>
        </div>
      )}

      {preview && (
        <>
          {/* Summary Pass/Fail Badges */}
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-4">
            <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
              <div className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                Visual Gate
              </div>
              <div className="mt-1.5 flex items-center gap-1.5">
                {preview.passed ? (
                  <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-xs font-semibold text-emerald-700 ring-1 ring-emerald-200">
                    <CheckCircle2 className="h-3.5 w-3.5" /> PASSED
                  </span>
                ) : (
                  <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2.5 py-0.5 text-xs font-semibold text-rose-700 ring-1 ring-rose-200">
                    <XCircle className="h-3.5 w-3.5" /> FAILED
                  </span>
                )}
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
              <div className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                Page Count
              </div>
              <div className="mt-1 flex items-center justify-between">
                <span className="font-mono text-lg font-bold text-slate-900">
                  {preview.original_page_count} → {preview.encoded_page_count}
                </span>
                <span
                  className={`rounded-full px-2 py-0.5 text-[10px] font-semibold ${
                    preview.page_count_match
                      ? 'bg-emerald-50 text-emerald-700'
                      : 'bg-rose-50 text-rose-700'
                  }`}
                >
                  {preview.page_count_match ? 'Match' : 'Mismatch'}
                </span>
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
              <div className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                Minimum SSIM
              </div>
              <div className="mt-1 flex items-baseline gap-2">
                <span
                  className={`font-mono text-lg font-bold ${
                    preview.min_ssim >= 0.99 ? 'text-emerald-700' : 'text-amber-700'
                  }`}
                >
                  {preview.min_ssim.toFixed(4)}
                </span>
                <span className="text-[11px] text-slate-400">target ≥ 0.9900</span>
              </div>
            </div>

            <div className="rounded-xl border border-slate-200 bg-white p-3.5 shadow-sm">
              <div className="text-[11px] font-medium uppercase tracking-wider text-slate-400">
                Page Diff Pixels
              </div>
              <div className="mt-1 font-mono text-lg font-bold text-slate-900">
                {currentPage ? `${currentPage.diff_pixel_percent.toFixed(3)}%` : '—'}
              </div>
            </div>
          </div>

          {/* Interactive Toolbar */}
          {currentPage && (
            <div className="rounded-xl border border-slate-200 bg-white shadow-sm">
              <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-4 py-3">
                {/* Pagination */}
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    disabled={safeIdx <= 0}
                    onClick={() => setPageIdx((p) => Math.max(0, p - 1))}
                    className="rounded-lg border border-slate-200 p-1.5 text-slate-600 hover:bg-slate-50 disabled:opacity-40"
                    aria-label="Previous page"
                  >
                    <ChevronLeft className="h-4 w-4" />
                  </button>
                  <span className="text-xs font-semibold text-slate-700">
                    Page {currentPage.page_number} of {pages.length}
                  </span>
                  <button
                    type="button"
                    disabled={safeIdx >= pages.length - 1}
                    onClick={() => setPageIdx((p) => Math.min(pages.length - 1, p + 1))}
                    className="rounded-lg border border-slate-200 p-1.5 text-slate-600 hover:bg-slate-50 disabled:opacity-40"
                    aria-label="Next page"
                  >
                    <ChevronRight className="h-4 w-4" />
                  </button>
                  <span className="ml-2 rounded bg-slate-100 px-2 py-0.5 font-mono text-[11px] text-slate-600">
                    SSIM: {currentPage.ssim.toFixed(4)}
                  </span>
                </div>

                {/* Red Pixel-Diff Overlay Toggle & View Mode */}
                <div className="flex flex-wrap items-center gap-3">
                  <label className="inline-flex cursor-pointer items-center gap-2 rounded-lg border border-rose-200 bg-rose-50/70 px-3 py-1.5 text-xs font-semibold text-rose-800">
                    <input
                      type="checkbox"
                      checked={showRedOverlay}
                      onChange={(e) => setShowRedOverlay(e.target.checked)}
                      className="rounded border-rose-300 text-rose-600 focus:ring-rose-500"
                    />
                    <Layers className="h-3.5 w-3.5" />
                    Red Pixel-Diff Overlay
                  </label>

                  {showRedOverlay && (
                    <div className="flex items-center gap-2 text-xs text-slate-600">
                      <span>Opacity</span>
                      <input
                        type="range"
                        min={0.15}
                        max={1}
                        step={0.05}
                        value={overlayOpacity}
                        onChange={(e) => setOverlayOpacity(parseFloat(e.target.value))}
                        className="h-1.5 w-20 accent-rose-600"
                      />
                    </div>
                  )}

                  <div className="inline-flex rounded-lg border border-slate-200 bg-slate-100 p-0.5 text-xs">
                    <button
                      type="button"
                      onClick={() => setViewMode('side_by_side')}
                      className={`inline-flex items-center gap-1 rounded-md px-2.5 py-1 font-medium ${
                        viewMode === 'side_by_side'
                          ? 'bg-white text-indigo-700 shadow-sm'
                          : 'text-slate-600'
                      }`}
                    >
                      <Columns2 className="h-3.5 w-3.5" /> Side-by-Side
                    </button>
                    <button
                      type="button"
                      onClick={() => setViewMode('diff_only')}
                      className={`rounded-md px-2.5 py-1 font-medium ${
                        viewMode === 'diff_only'
                          ? 'bg-white text-indigo-700 shadow-sm'
                          : 'text-slate-600'
                      }`}
                    >
                      Diff Map
                    </button>
                  </div>
                </div>
              </div>

              {/* Page Image Canvas */}
              <div className="p-4">
                {viewMode === 'side_by_side' ? (
                  <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
                    <div className="overflow-hidden rounded-lg border border-slate-200 bg-slate-100">
                      <div className="border-b border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-700">
                        Original Document (Page {currentPage.page_number})
                      </div>
                      <div className="p-2">
                        <img
                          src={apiUrl(currentPage.original_url)}
                          alt={`Original page ${currentPage.page_number}`}
                          className="mx-auto max-h-[760px] w-full rounded border border-slate-200 bg-white object-contain shadow-sm"
                        />
                      </div>
                    </div>

                    <div className="overflow-hidden rounded-lg border border-slate-200 bg-slate-100">
                      <div className="flex items-center justify-between border-b border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-700">
                        <span>Protected Document (Page {currentPage.page_number})</span>
                        {showRedOverlay && (
                          <span className="rounded bg-rose-100 px-1.5 py-0.5 text-[10px] font-semibold text-rose-700">
                            Red Diff Overlay Active
                          </span>
                        )}
                      </div>
                      <div className="relative p-2">
                        <div className="relative mx-auto w-full">
                          <img
                            src={apiUrl(currentPage.encoded_url)}
                            alt={`Protected page ${currentPage.page_number}`}
                            className="mx-auto max-h-[760px] w-full rounded border border-slate-200 bg-white object-contain shadow-sm"
                          />
                          {showRedOverlay && currentPage.diff_url && (
                            <img
                              src={apiUrl(currentPage.diff_url)}
                              alt={`Pixel diff overlay page ${currentPage.page_number}`}
                              style={{ opacity: overlayOpacity }}
                              className="pointer-events-none absolute inset-0 mx-auto max-h-[760px] h-full w-full rounded object-contain mix-blend-multiply"
                            />
                          )}
                        </div>
                      </div>
                    </div>
                  </div>
                ) : (
                  <div className="overflow-hidden rounded-lg border border-slate-200 bg-slate-100">
                    <div className="border-b border-slate-200 bg-slate-50 px-3 py-1.5 text-xs font-semibold text-slate-700">
                      Pixel-Diff Map (Red = changed pixels)
                    </div>
                    <div className="p-3">
                      <img
                        src={apiUrl(currentPage.diff_url)}
                        alt={`Diff map page ${currentPage.page_number}`}
                        className="mx-auto max-h-[760px] rounded border border-slate-200 bg-white object-contain shadow-sm"
                      />
                    </div>
                  </div>
                )}
              </div>
            </div>
          )}

          {/* Offending Paragraphs List */}
          {preview.offending_paragraphs && preview.offending_paragraphs.length > 0 && (
            <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-4">
              <div className="mb-2 flex items-center gap-2 text-xs font-semibold text-amber-900">
                <AlertTriangle className="h-4 w-4 text-amber-600" />
                Offending Paragraphs / Visual Drift Warnings ({preview.offending_paragraphs.length})
              </div>
              <ul className="space-y-1.5 text-xs text-amber-900">
                {preview.offending_paragraphs.map((item, idx) => (
                  <li
                    key={idx}
                    className="rounded-lg border border-amber-200/80 bg-white/80 px-3 py-2"
                    dir="auto"
                  >
                    {typeof item === 'string' ? (
                      item
                    ) : (
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span>
                          {item.index !== undefined && (
                            <strong className="mr-1.5 font-mono">¶{item.index}</strong>
                          )}
                          {item.page !== undefined && (
                            <span className="mr-1.5 text-amber-700">[Page {item.page}]</span>
                          )}
                          {item.reason || item.text || JSON.stringify(item)}
                        </span>
                        {item.ssim !== undefined && (
                          <span className="font-mono text-[11px] text-amber-700">
                            SSIM {item.ssim.toFixed(4)}
                          </span>
                        )}
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
    </div>
  );
};
