import React, { useMemo, useState } from 'react';
import {
  AlertTriangle,
  Check,
  CheckCircle2,
  Copy,
  KeyRound,
  Plus,
  RefreshCw,
  ShieldAlert,
  ShieldCheck,
  Trash2,
  XCircle,
} from 'lucide-react';
import {
  E2Candidate,
  EncodeConfig,
  EncodeFileResult,
  SubstitutedNumberEntry,
  PROPRIETARY_FONT_MAP,
  ViewerMatrixEntry,
  WordSwapPair,
} from '../lib/api';

interface LayerEPanelProps {
  config: EncodeConfig;
  onChange: (next: EncodeConfig) => void;
  defaultWordSwaps: WordSwapPair[];
  viewerMatrix: ViewerMatrixEntry[];
  detectedCandidates: E2Candidate[];
  detectedFonts: string[];
  encodeResult: EncodeFileResult | null;
}

export const LayerEPanel: React.FC<LayerEPanelProps> = ({
  config,
  onChange,
  defaultWordSwaps,
  viewerMatrix,
  detectedCandidates,
  detectedFonts,
  encodeResult,
}) => {
  const [newOrig, setNewOrig] = useState('');
  const [newVariant, setNewVariant] = useState('');
  const [newE3Word, setNewE3Word] = useState('');
  const [copiedKey, setCopiedKey] = useState(false);

  const layerE = config.layer_e;

  const updateLayerE = (patch: Partial<EncodeConfig['layer_e']>) => {
    onChange({
      ...config,
      preset: 'custom',
      layer_e: { ...layerE, ...patch },
    });
  };

  // Merge detected E2 candidates from uploaded document + currently approved swaps + defaults
  const candidateRows = useMemo(() => {
    const approvedMap = new Map<string, WordSwapPair>();
    layerE.e2_approved_swaps.forEach((p) => approvedMap.set(p.original.toLowerCase(), p));

    const rows: {
      original: string;
      substituted: string;
      enabled: boolean;
      context?: string;
      count?: number;
      source: 'detected' | 'custom' | 'default';
    }[] = [];

    const seen = new Set<string>();

    // 1. Detected from uploaded document
    detectedCandidates.forEach((c) => {
      const orig = c.original || c.word;
      if (!orig) return;
      const key = orig.toLowerCase();
      if (seen.has(key)) return;
      seen.add(key);
      const existing = approvedMap.get(key);
      const defMatch = defaultWordSwaps.find((d) => d.original.toLowerCase() === key);
      rows.push({
        original: orig,
        substituted:
          existing?.substituted ||
          c.suggested_substituted ||
          c.substituted ||
          defMatch?.substituted ||
          '',
        enabled: existing ? existing.enabled : false,
        context: c.context || c.contexts?.[0],
        count: c.count,
        source: 'detected',
      });
    });

    // 2. Examiner-approved / custom pairs
    layerE.e2_approved_swaps.forEach((p) => {
      const key = p.original.toLowerCase();
      if (seen.has(key)) return;
      seen.add(key);
      rows.push({
        original: p.original,
        substituted: p.substituted,
        enabled: p.enabled,
        source: 'custom',
      });
    });

    // 3. Default CS word swaps (if not already listed)
    defaultWordSwaps.forEach((d) => {
      const key = d.original.toLowerCase();
      if (seen.has(key)) return;
      seen.add(key);
      rows.push({
        original: d.original,
        substituted: d.substituted,
        enabled: false,
        source: 'default',
      });
    });

    return rows;
  }, [detectedCandidates, layerE.e2_approved_swaps, defaultWordSwaps]);

  const upsertSwap = (original: string, substituted: string, enabled: boolean) => {
    const key = original.toLowerCase();
    const list = [...layerE.e2_approved_swaps];
    const idx = list.findIndex((p) => p.original.toLowerCase() === key);
    if (idx >= 0) {
      list[idx] = { original, substituted, enabled };
    } else {
      list.push({ original, substituted, enabled });
    }
    updateLayerE({ e2_approved_swaps: list });
  };

  const removeCustomSwap = (original: string) => {
    updateLayerE({
      e2_approved_swaps: layerE.e2_approved_swaps.filter(
        (p) => p.original.toLowerCase() !== original.toLowerCase()
      ),
    });
  };

  const handleAddPair = () => {
    const o = newOrig.trim();
    const p = newVariant.trim();
    if (!o || !p) return;
    upsertSwap(o, p, true);
    setNewOrig('');
    setNewVariant('');
  };

  const handleAddE3Word = () => {
    const w = newE3Word.trim();
    if (!w) return;
    if (!layerE.e3_marked_words.includes(w)) {
      updateLayerE({ e3_marked_words: [...layerE.e3_marked_words, w] });
    }
    setNewE3Word('');
  };

  // Extract substituted numbers from encode_result if present
  const substitutedNumbers: SubstitutedNumberEntry[] = useMemo(() => {
    if (!encodeResult?.encode_result) return [];
    const er = encodeResult.encode_result;
    if (Array.isArray(er.substituted_numbers)) return er.substituted_numbers;
    if (Array.isArray(er.layer_e_summary?.substituted_numbers)) {
      return er.layer_e_summary.substituted_numbers;
    }
    if (Array.isArray(er.substitution_map)) return er.substitution_map;
    if (er.substitution_map && typeof er.substitution_map === 'object') {
      return Object.entries(er.substitution_map).map(([orig, pois]) => ({
        original: orig,
        substituted: String(pois),
      }));
    }
    return [];
  }, [encodeResult]);

  const proprietaryDetected = detectedFonts.filter(
    (f) => PROPRIETARY_FONT_MAP[f.toLowerCase()]
  );

  const handleCopySubstitutedKey = () => {
    const payload = JSON.stringify(substitutedNumbers, null, 2);
    void navigator.clipboard.writeText(payload);
    setCopiedKey(true);
    setTimeout(() => setCopiedKey(false), 1800);
  };

  return (
    <div className="space-y-5">
      {/* Master Enable + One-Click Open Font Switch */}
      <div className="rounded-xl border border-indigo-200 bg-indigo-50/40 p-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h3 className="text-sm font-semibold text-slate-900">
              Layer E — Embedded-Font Value Substitution
            </h3>
            <p className="text-xs text-slate-600">
              Embeds an open-licensed font with remapped glyphs so human readers see true document
              values while AI/copy-paste/PDF extractors receive substituted values.
            </p>
          </div>
          <label className="inline-flex cursor-pointer items-center gap-2 text-xs font-semibold text-indigo-900">
            <span>{layerE.enabled ? 'Enabled' : 'Disabled'}</span>
            <input
              type="checkbox"
              checked={layerE.enabled}
              onChange={(e) => updateLayerE({ enabled: e.target.checked })}
              className="peer sr-only"
            />
            <div className="relative h-5 w-9 rounded-full bg-slate-300 after:absolute after:left-[2px] after:top-[2px] after:h-4 after:w-4 after:rounded-full after:bg-white after:transition-all peer-checked:bg-indigo-600 peer-checked:after:translate-x-4" />
          </label>
        </div>

        {/* One-Click Open Font Switch */}
        <div className="mt-3.5 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-indigo-200/80 bg-white px-3.5 py-2.5">
          <div className="min-w-0 flex-1">
            <div className="text-xs font-semibold text-slate-800">
              Metric-Compatible Open Font Substitution
            </div>
            <p className="text-[11px] text-slate-500">
              {proprietaryDetected.length > 0
                ? `Detected: ${proprietaryDetected
                    .map((f) => `${f} → ${PROPRIETARY_FONT_MAP[f.toLowerCase()]}`)
                    .join(', ')}`
                : 'Maps Times New Roman → Liberation Serif, Calibri → Carlito, Cambria → Caladea, Arial → Liberation Sans.'}
            </p>
          </div>
          <button
            type="button"
            onClick={() =>
              updateLayerE({
                enabled: true,
                switch_to_open_font: !layerE.switch_to_open_font,
              })
            }
            className={`inline-flex shrink-0 items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold transition-colors ${
              layerE.switch_to_open_font
                ? 'bg-emerald-600 text-white hover:bg-emerald-700'
                : 'border border-indigo-300 bg-indigo-50 text-indigo-700 hover:bg-indigo-100'
            }`}
          >
            <RefreshCw className="h-3.5 w-3.5" />
            {layerE.switch_to_open_font
              ? 'Open Font Switch: ON'
              : 'Switch to Metric-Compatible Open Font'}
          </button>
        </div>
      </div>

      {/* E1: Number Substitution + Substituted Answer Key Viewer */}
      <div className="rounded-xl border border-slate-200 bg-white p-4">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h4 className="text-sm font-semibold text-slate-900">
              E1 — Number Substitution (Default ON with Layer E)
            </h4>
            <p className="text-xs text-slate-500">
              Remaps digit glyphs in document parameters (e.g. burst times, array sizes, constants) so
              LLMs compute completely wrong answers while students see the exact original numbers.
            </p>
          </div>
          <label className="relative inline-flex cursor-pointer items-center">
            <input
              type="checkbox"
              disabled={!layerE.enabled}
              checked={layerE.e1_number_substitution}
              onChange={(e) => updateLayerE({ e1_number_substitution: e.target.checked })}
              className="peer sr-only"
            />
            <div className="h-5 w-9 rounded-full bg-slate-200 after:absolute after:left-[2px] after:top-[2px] after:h-4 after:w-4 after:rounded-full after:bg-white after:transition-all peer-checked:bg-indigo-600 peer-checked:after:translate-x-4 peer-disabled:opacity-50" />
          </label>
        </div>

        {/* Substituted Answer Key Viewer */}
        <div className="mt-3.5 rounded-lg border border-slate-200 bg-slate-50 p-3">
          <div className="mb-2 flex items-center justify-between">
            <span className="flex items-center gap-1.5 text-xs font-semibold text-slate-700">
              <KeyRound className="h-3.5 w-3.5 text-indigo-600" />
              Substituted Answer Key Viewer
            </span>
            {substitutedNumbers.length > 0 && (
              <button
                type="button"
                onClick={handleCopySubstitutedKey}
                className="inline-flex items-center gap-1 rounded border border-slate-200 bg-white px-2 py-0.5 text-[11px] font-medium text-slate-600 hover:bg-slate-100"
              >
                {copiedKey ? (
                  <>
                    <Check className="h-3 w-3 text-emerald-600" /> Copied
                  </>
                ) : (
                  <>
                    <Copy className="h-3 w-3" /> Copy JSON
                  </>
                )}
              </button>
            )}
          </div>
          {substitutedNumbers.length > 0 ? (
            <div className="max-h-44 overflow-y-auto rounded border border-slate-200 bg-white">
              <table className="w-full text-left text-xs">
                <thead className="sticky top-0 bg-slate-100 text-[11px] text-slate-600">
                  <tr>
                    <th className="px-2.5 py-1.5 font-semibold">Human Sees (True)</th>
                    <th className="px-2.5 py-1.5 font-semibold">AI / Copy Receives</th>
                    <th className="px-2.5 py-1.5 font-semibold">Context</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {substitutedNumbers.map((entry, idx) => (
                    <tr key={idx}>
                      <td className="px-2.5 py-1.5 font-mono font-semibold text-emerald-700">
                        {entry.original}
                      </td>
                      <td className="px-2.5 py-1.5 font-mono font-semibold text-rose-600">
                        {entry.substituted}
                      </td>
                      <td className="max-w-xs truncate px-2.5 py-1.5 text-slate-500" dir="auto">
                        {entry.context || '—'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="text-xs text-slate-500">
              Encode your document with Layer E + E1 enabled to inspect the exact original → substituted
              number mapping here.
            </p>
          )}
        </div>
      </div>

      {/* E2: Candidate Word-Swap Approval Table */}
      <div className="rounded-xl border border-slate-200 bg-white p-4">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h4 className="text-sm font-semibold text-slate-900">
              E2 — Whole-Word Swaps (OpenType GSUB Ligatures)
            </h4>
            <p className="text-xs text-slate-500">
              Approve or edit word pairs (e.g. <code>preemptive</code> ↔{' '}
              <code>non-preemptive</code>). Only explicitly approved pairs are applied.
            </p>
          </div>
          <label className="relative inline-flex cursor-pointer items-center">
            <input
              type="checkbox"
              disabled={!layerE.enabled}
              checked={layerE.e2_word_swaps}
              onChange={(e) => updateLayerE({ e2_word_swaps: e.target.checked })}
              className="peer sr-only"
            />
            <div className="h-5 w-9 rounded-full bg-slate-200 after:absolute after:left-[2px] after:top-[2px] after:h-4 after:w-4 after:rounded-full after:bg-white after:transition-all peer-checked:bg-indigo-600 peer-checked:after:translate-x-4 peer-disabled:opacity-50" />
          </label>
        </div>

        {/* Add Custom Swap Pair */}
        <div className="mt-3 flex flex-wrap items-center gap-2">
          <input
            type="text"
            value={newOrig}
            onChange={(e) => setNewOrig(e.target.value)}
            placeholder="Original word (e.g. deadlock)"
            className="min-w-[140px] flex-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
          />
          <span className="text-xs text-slate-400">→</span>
          <input
            type="text"
            value={newVariant}
            onChange={(e) => setNewVariant(e.target.value)}
            placeholder="Substituted word (e.g. starvation)"
            className="min-w-[140px] flex-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
          />
          <button
            type="button"
            onClick={handleAddPair}
            className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700"
          >
            <Plus className="h-3.5 w-3.5" /> Add Pair
          </button>
        </div>

        {/* Approval Table */}
        <div className="mt-3 max-h-60 overflow-y-auto rounded-lg border border-slate-200">
          <table className="w-full text-left text-xs">
            <thead className="sticky top-0 bg-slate-100 text-[11px] text-slate-600">
              <tr>
                <th className="w-10 px-2.5 py-2">Use</th>
                <th className="px-2.5 py-2">Original Word</th>
                <th className="px-2.5 py-2">Substituted Replacement</th>
                <th className="px-2.5 py-2">Context / Source</th>
                <th className="w-8 px-2 py-2" />
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {candidateRows.map((row) => (
                <tr
                  key={row.original.toLowerCase()}
                  className={row.enabled ? 'bg-indigo-50/40' : 'bg-white'}
                >
                  <td className="px-2.5 py-2">
                    <input
                      type="checkbox"
                      checked={row.enabled}
                      onChange={(e) =>
                        upsertSwap(row.original, row.substituted, e.target.checked)
                      }
                      className="rounded border-slate-300 text-indigo-600"
                    />
                  </td>
                  <td className="px-2.5 py-2 font-mono font-medium text-slate-800">
                    {row.original}
                    {row.count !== undefined && (
                      <span className="ml-1.5 rounded bg-indigo-100 px-1 py-0.5 text-[10px] text-indigo-700">
                        ×{row.count}
                      </span>
                    )}
                  </td>
                  <td className="px-2.5 py-2">
                    <input
                      type="text"
                      value={row.substituted}
                      onChange={(e) => upsertSwap(row.original, e.target.value, row.enabled)}
                      className="w-full rounded border border-slate-200 bg-white px-2 py-1 font-mono text-xs text-rose-700 focus:border-indigo-500 focus:outline-none"
                    />
                  </td>
                  <td className="max-w-[200px] truncate px-2.5 py-2 text-[11px] text-slate-500" dir="auto">
                    {row.context ? (
                      <span title={row.context}>{row.context}</span>
                    ) : (
                      <span className="capitalize text-slate-400">
                        {row.source === 'detected' ? 'Detected in document' : `${row.source} swap`}
                      </span>
                    )}
                  </td>
                  <td className="px-2 py-2 text-right">
                    {row.source === 'custom' && (
                      <button
                        type="button"
                        onClick={() => removeCustomSwap(row.original)}
                        className="text-slate-400 hover:text-rose-600"
                        title="Remove custom pair"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* E3: Letter Cipher */}
      <div className="rounded-xl border border-amber-200 bg-amber-50/30 p-4">
        <div className="flex items-start justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <h4 className="text-sm font-semibold text-slate-900">
                E3 — Selective Letter Cipher
              </h4>
              <span className="rounded-full bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-800">
                Copy will look scrambled
              </span>
            </div>
            <p className="mt-0.5 text-xs text-slate-600">
              Mark specific domain terms to render via ciphered glyphs. Copied text for these words
              will look scrambled.
            </p>
          </div>
          <label className="relative inline-flex cursor-pointer items-center">
            <input
              type="checkbox"
              disabled={!layerE.enabled}
              checked={layerE.e3_letter_cipher}
              onChange={(e) => updateLayerE({ e3_letter_cipher: e.target.checked })}
              className="peer sr-only"
            />
            <div className="h-5 w-9 rounded-full bg-slate-200 after:absolute after:left-[2px] after:top-[2px] after:h-4 after:w-4 after:rounded-full after:bg-white after:transition-all peer-checked:bg-amber-600 peer-checked:after:translate-x-4 peer-disabled:opacity-50" />
          </label>
        </div>

        <div className="mt-3 flex gap-2">
          <input
            type="text"
            value={newE3Word}
            onChange={(e) => setNewE3Word(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter') {
                e.preventDefault();
                handleAddE3Word();
              }
            }}
            placeholder="Add marked word (copy will look scrambled)..."
            className="flex-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
          />
          <button
            type="button"
            onClick={handleAddE3Word}
            className="rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-700"
          >
            Add Word
          </button>
        </div>

        {layerE.e3_marked_words.length > 0 && (
          <div className="mt-2.5 flex flex-wrap gap-1.5">
            {layerE.e3_marked_words.map((word) => (
              <span
                key={word}
                className="inline-flex items-center gap-1 rounded-md border border-amber-200 bg-white px-2 py-0.5 font-mono text-xs text-amber-900"
              >
                {word}
                <button
                  type="button"
                  onClick={() =>
                    updateLayerE({
                      e3_marked_words: layerE.e3_marked_words.filter((w) => w !== word),
                    })
                  }
                  className="text-amber-500 hover:text-rose-600"
                >
                  ×
                </button>
              </span>
            ))}
          </div>
        )}
      </div>

      {/* Mandatory Viewer Compatibility Matrix */}
      <div className="rounded-xl border border-slate-200 bg-white p-4">
        <div className="mb-3 flex items-start justify-between gap-2">
          <div>
            <h4 className="flex items-center gap-1.5 text-sm font-semibold text-slate-900">
              <ShieldAlert className="h-4 w-4 text-indigo-600" />
              Mandatory Viewer Compatibility Matrix
            </h4>
            <p className="text-xs text-slate-500">
              Layer E relies on embedded fonts. Viewers marked{' '}
              <span className="font-semibold text-rose-600">Unsafe</span> ignore embedded fonts and
              will display the substituted values to students!
            </p>
          </div>
        </div>

        <div className="overflow-x-auto rounded-lg border border-slate-200">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-50 text-[11px] uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-3 py-2 font-semibold">Viewer</th>
                <th className="px-3 py-2 font-semibold">Status</th>
                <th className="px-3 py-2 font-semibold">Behavior & Mitigation</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {viewerMatrix.map((row, idx) => {
                const st = row.status.toLowerCase();
                const isSafe = st === 'safe';
                const isUnsafe = st === 'unsafe';
                return (
                  <tr key={idx} className="bg-white">
                    <td className="px-3 py-2.5 align-top">
                      <div className="font-semibold text-slate-900">{row.viewer}</div>
                      <div className="text-[11px] text-slate-400">{row.category}</div>
                    </td>
                    <td className="px-3 py-2.5 align-top">
                      {isSafe ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-700 ring-1 ring-emerald-200">
                          <ShieldCheck className="h-3 w-3" /> Safe
                        </span>
                      ) : isUnsafe ? (
                        <span className="inline-flex items-center gap-1 rounded-full bg-rose-50 px-2.5 py-0.5 text-[11px] font-semibold text-rose-700 ring-1 ring-rose-200">
                          <XCircle className="h-3 w-3" /> Unsafe
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 rounded-full bg-amber-50 px-2.5 py-0.5 text-[11px] font-semibold text-amber-800 ring-1 ring-amber-200">
                          <AlertTriangle className="h-3 w-3" /> {row.status}
                        </span>
                      )}
                    </td>
                    <td className="px-3 py-2.5 align-top">
                      <div className="text-slate-700">{row.notes}</div>
                      {row.mitigation && (
                        <div className="mt-1 flex items-center gap-1 text-[11px] font-medium text-indigo-700">
                          <CheckCircle2 className="h-3 w-3 shrink-0" />
                          <span>{row.mitigation}</span>
                        </div>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
};
