import React, { useRef, useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  Download,
  FileKey2,
  FileText,
  Loader2,
  RotateCcw,
} from 'lucide-react';
import { decodeDocument } from '../lib/api';

export const DecodeTab: React.FC = () => {
  const docxRef = useRef<HTMLInputElement | null>(null);
  const keyRef = useRef<HTMLInputElement | null>(null);

  const [encodedFile, setEncodedFile] = useState<File | null>(null);
  const [keyFile, setKeyFile] = useState<File | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [restored, setRestored] = useState<{ url: string; filename: string } | null>(null);

  const handleDecode = async () => {
    if (!encodedFile || !keyFile) return;
    setLoading(true);
    setError(null);
    if (restored?.url) URL.revokeObjectURL(restored.url);
    setRestored(null);

    try {
      const { blob, filename } = await decodeDocument(encodedFile, keyFile);
      const url = URL.createObjectURL(blob);
      setRestored({ url, filename });

      // Trigger automatic download
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      document.body.appendChild(a);
      a.click();
      a.remove();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to decode document.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="mx-auto max-w-3xl space-y-5">
      <div className="rounded-xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="mb-5">
          <h2 className="text-base font-semibold text-slate-900">
            Lossless Document Decoder & Restoration
          </h2>
          <p className="mt-1 text-xs text-slate-500">
            Upload a protected <code className="rounded bg-slate-100 px-1 py-0.5">.docx</code> and
            its paired <code className="rounded bg-slate-100 px-1 py-0.5">.key.json</code> decode
            key to restore the exact original unencoded document document.
          </p>
        </div>

        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {/* Encoded .docx dropzone */}
          <div
            onClick={() => docxRef.current?.click()}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              const f = e.dataTransfer.files?.[0];
              if (f) setEncodedFile(f);
            }}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') docxRef.current?.click();
            }}
            className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed p-6 text-center transition-colors ${
              encodedFile
                ? 'border-emerald-400 bg-emerald-50/40'
                : 'border-slate-300 bg-slate-50/70 hover:border-indigo-400 hover:bg-indigo-50/30'
            }`}
          >
            <input
              ref={docxRef}
              type="file"
              accept=".docx,.docm"
              className="hidden"
              onChange={(e) => setEncodedFile(e.target.files?.[0] || null)}
            />
            <div className="mb-2.5 flex h-11 w-11 items-center justify-center rounded-full bg-indigo-100 text-indigo-600">
              <FileText className="h-5 w-5" />
            </div>
            <div className="text-xs font-semibold text-slate-800">1. Protected Document</div>
            <p className="mt-1 max-w-full truncate text-[11px] text-slate-500" dir="auto">
              {encodedFile ? encodedFile.name : 'Drop .docx / .docm or click'}
            </p>
          </div>

          {/* Decode .key.json dropzone */}
          <div
            onClick={() => keyRef.current?.click()}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              const f = e.dataTransfer.files?.[0];
              if (f) setKeyFile(f);
            }}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => {
              if (e.key === 'Enter' || e.key === ' ') keyRef.current?.click();
            }}
            className={`flex cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed p-6 text-center transition-colors ${
              keyFile
                ? 'border-emerald-400 bg-emerald-50/40'
                : 'border-slate-300 bg-slate-50/70 hover:border-indigo-400 hover:bg-indigo-50/30'
            }`}
          >
            <input
              ref={keyRef}
              type="file"
              accept=".json"
              className="hidden"
              onChange={(e) => setKeyFile(e.target.files?.[0] || null)}
            />
            <div className="mb-2.5 flex h-11 w-11 items-center justify-center rounded-full bg-amber-100 text-amber-700">
              <FileKey2 className="h-5 w-5" />
            </div>
            <div className="text-xs font-semibold text-slate-800">2. Decode Key (.key.json)</div>
            <p className="mt-1 max-w-full truncate text-[11px] text-slate-500" dir="auto">
              {keyFile ? keyFile.name : 'Drop .key.json or click'}
            </p>
          </div>
        </div>

        <div className="mt-5 flex flex-wrap items-center justify-between gap-3">
          <button
            type="button"
            onClick={() => {
              setEncodedFile(null);
              setKeyFile(null);
              setError(null);
              if (restored?.url) URL.revokeObjectURL(restored.url);
              setRestored(null);
            }}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 px-3 py-2 text-xs font-medium text-slate-600 hover:bg-slate-50"
          >
            <RotateCcw className="h-3.5 w-3.5" /> Reset
          </button>

          <button
            type="button"
            disabled={!encodedFile || !keyFile || loading}
            onClick={() => void handleDecode()}
            className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-5 py-2 text-xs font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:cursor-not-allowed disabled:bg-slate-300"
          >
            {loading ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" /> Restoring Original...
              </>
            ) : (
              <>
                <Download className="h-4 w-4" /> Restore Exact Original .docx
              </>
            )}
          </button>
        </div>

        {error && (
          <div className="mt-4 flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2.5 text-xs text-rose-800">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
            <span>{error}</span>
          </div>
        )}

        {restored && (
          <div className="mt-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-3 text-xs text-emerald-900">
            <div className="flex items-center gap-2">
              <CheckCircle2 className="h-4 w-4 text-emerald-600" />
              <span>
                Restored <strong>{restored.filename}</strong> successfully.
              </span>
            </div>
            <a
              href={restored.url}
              download={restored.filename}
              className="inline-flex items-center gap-1 rounded-md bg-emerald-600 px-3 py-1.5 font-semibold text-white hover:bg-emerald-700"
            >
              <Download className="h-3.5 w-3.5" /> Download Again
            </a>
          </div>
        )}
      </div>
    </div>
  );
};
