import React, { useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  FileCode2,
  FileText,
  FileWarning,
  Languages,
  Layers,
  Loader2,
  Type,
  UploadCloud,
} from 'lucide-react';
import { PROPRIETARY_FONT_MAP, UploadedFileEntry } from '../lib/api';

interface UploadPanelProps {
  files: UploadedFileEntry[];
  activeFileId: string | null;
  onSelectFile: (fileId: string) => void;
  onUpload: (files: File[]) => Promise<void>;
  uploading: boolean;
  uploadProgress: number;
  uploadError: string | null;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export const UploadPanel: React.FC<UploadPanelProps> = ({
  files,
  activeFileId,
  onSelectFile,
  onUpload,
  uploading,
  uploadProgress,
  uploadError,
}) => {
  const inputRef = useRef<HTMLInputElement | null>(null);
  const [isDragging, setIsDragging] = useState(false);

  const handleFiles = async (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0) return;
    const valid = Array.from(fileList).filter((f) => /\.(docx|docm)$/i.test(f.name));
    if (valid.length === 0) return;
    await onUpload(valid);
  };

  const activeFile = files.find((f) => f.file_id === activeFileId) || files[0] || null;
  const inspection = activeFile?.inspection;

  const detectedProprietaryFonts = (inspection?.fonts || []).filter((font) =>
    Object.keys(PROPRIETARY_FONT_MAP).includes(font.toLowerCase())
  );

  const trackedCount =
    typeof inspection?.tracked_changes === 'number'
      ? inspection.tracked_changes
      : inspection?.tracked_changes
        ? 1
        : 0;

  const unprotectedCount =
    (inspection?.charts_count || 0) +
    (inspection?.smartart_count || 0) +
    (inspection?.ole_count || 0);

  return (
    <div className="space-y-4">
      {/* Drag-and-Drop Card */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-3 flex items-center justify-between">
          <div>
            <h2 className="text-base font-semibold text-slate-900">1. Upload Document Document(s)</h2>
            <p className="text-xs text-slate-500">
              Supports single or batch <code className="rounded bg-slate-100 px-1 py-0.5">.docx</code> and{' '}
              <code className="rounded bg-slate-100 px-1 py-0.5">.docm</code> files. Processed locally on your machine.
            </p>
          </div>
          {files.length > 0 && (
            <span className="inline-flex items-center gap-1 rounded-full bg-indigo-50 px-2.5 py-1 text-xs font-medium text-indigo-700">
              <CheckCircle2 className="h-3.5 w-3.5" />
              {files.length} {files.length === 1 ? 'file' : 'files'} loaded
            </span>
          )}
        </div>

        <div
          onDragOver={(e) => {
            e.preventDefault();
            setIsDragging(true);
          }}
          onDragLeave={() => setIsDragging(false)}
          onDrop={(e) => {
            e.preventDefault();
            setIsDragging(false);
            void handleFiles(e.dataTransfer.files);
          }}
          onClick={() => inputRef.current?.click()}
          role="button"
          tabIndex={0}
          onKeyDown={(e) => {
            if (e.key === 'Enter' || e.key === ' ') inputRef.current?.click();
          }}
          className={`group flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-8 text-center transition-all ${
            isDragging
              ? 'border-indigo-500 bg-indigo-50/70'
              : 'border-slate-300 bg-slate-50/70 hover:border-indigo-400 hover:bg-indigo-50/30'
          }`}
        >
          <input
            ref={inputRef}
            type="file"
            multiple
            accept=".docx,.docm"
            className="hidden"
            onChange={(e) => {
              void handleFiles(e.target.files);
              e.target.value = '';
            }}
          />
          <div className="mb-3 flex h-12 w-12 items-center justify-center rounded-full bg-indigo-100 text-indigo-600 transition-transform group-hover:scale-105">
            {uploading ? (
              <Loader2 className="h-6 w-6 animate-spin" />
            ) : (
              <UploadCloud className="h-6 w-6" />
            )}
          </div>
          <p className="text-sm font-semibold text-slate-800">
            {uploading ? `Uploading & inspecting... ${uploadProgress}%` : 'Drop .docx / .docm document files here'}
          </p>
          <p className="mt-1 text-xs text-slate-500">
            or click to browse — select multiple files for batch protection
          </p>
        </div>

        {/* Upload Progress Bar */}
        {uploading && (
          <div className="mt-3">
            <div className="h-2 w-full overflow-hidden rounded-full bg-slate-200">
              <div
                className="h-full rounded-full bg-indigo-600 transition-all duration-200"
                style={{ width: `${Math.max(8, uploadProgress)}%` }}
              />
            </div>
          </div>
        )}

        {uploadError && (
          <div className="mt-3 flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2.5 text-xs text-rose-700">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
            <span>{uploadError}</span>
          </div>
        )}

        {/* Batch File Selector */}
        {files.length > 0 && (
          <div className="mt-4 space-y-1.5">
            <div className="text-xs font-medium uppercase tracking-wider text-slate-400">
              Uploaded Batch
            </div>
            <div className="divide-y divide-slate-100 rounded-lg border border-slate-200">
              {files.map((f) => {
                const selected = activeFile?.file_id === f.file_id;
                return (
                  <button
                    key={f.file_id}
                    type="button"
                    onClick={() => onSelectFile(f.file_id)}
                    className={`flex w-full items-center justify-between px-3 py-2.5 text-left transition-colors ${
                      selected ? 'bg-indigo-50/80 text-indigo-950' : 'bg-white hover:bg-slate-50'
                    }`}
                  >
                    <div className="flex min-w-0 items-center gap-2.5">
                      <FileText
                        className={`h-4 w-4 shrink-0 ${
                          selected ? 'text-indigo-600' : 'text-slate-400'
                        }`}
                      />
                      <span className="truncate text-sm font-medium" dir="auto">
                        {f.filename}
                      </span>
                      {f.inspection?.is_docm && (
                        <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-amber-800">
                          DOCM
                        </span>
                      )}
                    </div>
                    <span className="ml-2 shrink-0 text-xs text-slate-500">
                      {formatBytes(f.size_bytes)}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>
        )}
      </div>

      {/* Inspection Summary Cards */}
      {activeFile && inspection && (
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="mb-3 flex items-center justify-between">
            <h3 className="text-sm font-semibold text-slate-900">
              Pre-Flight Document Inspection
            </h3>
            <span className="truncate text-xs text-slate-500" dir="auto">
              {activeFile.filename}
            </span>
          </div>

          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
            {/* Fonts Card */}
            <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3">
              <div className="flex items-center gap-2 text-xs font-semibold text-slate-700">
                <Type className="h-4 w-4 text-indigo-600" />
                <span>Detected Fonts ({inspection.fonts?.length || 0})</span>
              </div>
              <div className="mt-2 flex flex-wrap gap-1.5">
                {(inspection.fonts || []).length > 0 ? (
                  inspection.fonts.map((font) => {
                    const openAlt = PROPRIETARY_FONT_MAP[font.toLowerCase()];
                    return (
                      <span
                        key={font}
                        className={`rounded-md px-2 py-0.5 text-[11px] font-medium ${
                          openAlt
                            ? 'border border-amber-200 bg-amber-50 text-amber-800'
                            : 'border border-slate-200 bg-white text-slate-700'
                        }`}
                        title={openAlt ? `Proprietary font — open alternative: ${openAlt}` : font}
                      >
                        {font}
                      </span>
                    );
                  })
                ) : (
                  <span className="text-xs text-slate-400">Default theme fonts</span>
                )}
              </div>
              {detectedProprietaryFonts.length > 0 && (
                <p className="mt-2 text-[11px] leading-relaxed text-amber-700">
                  Proprietary font(s) detected (
                  {detectedProprietaryFonts
                    .map((f) => `${f} → ${PROPRIETARY_FONT_MAP[f.toLowerCase()]}`)
                    .join(', ')}
                  ). Use the one-click open font switch in Layer E for legal embedding.
                </p>
              )}
            </div>

            {/* RTL & Scripts Card */}
            <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3">
              <div className="flex items-center gap-2 text-xs font-semibold text-slate-700">
                <Languages className="h-4 w-4 text-indigo-600" />
                <span>Bidirectional / RTL Runs</span>
              </div>
              <p className="mt-1.5 text-lg font-bold text-slate-900">
                {inspection.rtl_runs_count || 0}
              </p>
              <p className="mt-0.5 text-[11px] text-slate-500">
                {inspection.rtl_runs_count > 0
                  ? 'RTL text detected (Arabic/Hebrew). Blind Eyes isolates RTL runs automatically to preserve reading order.'
                  : 'No RTL runs detected. Standard LTR bidi protection applies.'}
              </p>
            </div>

            {/* Tracked Changes & Comments */}
            <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3">
              <div className="flex items-center gap-2 text-xs font-semibold text-slate-700">
                <FileWarning className="h-4 w-4 text-indigo-600" />
                <span>Tracked Changes & Comments</span>
              </div>
              <div className="mt-1.5 flex items-baseline gap-3">
                <span className="text-sm font-semibold text-slate-900">
                  {trackedCount} tracked
                </span>
                <span className="text-xs text-slate-500">
                  {inspection.comments_count || 0} comments
                </span>
              </div>
              <p className="mt-0.5 text-[11px] text-slate-500">
                {trackedCount > 0 || (inspection.comments_count || 0) > 0
                  ? 'Configure Encode / Strip / Skip behavior in Scope & Exclusions.'
                  : 'Clean revision history — no tracked changes or comments.'}
              </p>
            </div>

            {/* Unprotected Embedded Objects */}
            <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3">
              <div className="flex items-center gap-2 text-xs font-semibold text-slate-700">
                <Layers className="h-4 w-4 text-indigo-600" />
                <span>Charts, SmartArt & OLE</span>
              </div>
              <div className="mt-1.5 flex flex-wrap gap-2 text-xs text-slate-700">
                <span>Charts: <strong>{inspection.charts_count || 0}</strong></span>
                <span>SmartArt: <strong>{inspection.smartart_count || 0}</strong></span>
                <span>OLE: <strong>{inspection.ole_count || 0}</strong></span>
              </div>
              <p className="mt-1 text-[11px] text-slate-500">
                {unprotectedCount > 0
                  ? 'Notice: Embedded charts, SmartArt, and OLE objects are not obfuscated and remain unprotected.'
                  : 'No unprotected charts, SmartArt, or OLE objects detected.'}
              </p>
            </div>
          </div>

          {/* .docm Macro Notice */}
          {inspection.is_docm && (
            <div className="mt-3 flex items-start gap-2.5 rounded-lg border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900">
              <FileCode2 className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
              <div>
                <span className="font-semibold">Macro-Enabled Document (.docm):</span> VBA macros
                are preserved untouched; only XML text runs are encoded. Verify macros still
                function after encoding.
              </div>
            </div>
          )}

          {/* Additional Warnings */}
          {inspection.warnings && inspection.warnings.length > 0 && (
            <div className="mt-3 space-y-1.5">
              {inspection.warnings.map((w, idx) => (
                <div
                  key={idx}
                  className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50/80 px-3 py-2 text-xs text-amber-900"
                >
                  <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
                  <span>{w}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
};
