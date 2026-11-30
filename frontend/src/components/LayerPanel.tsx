import React, { useState } from 'react';
import {
  AlertTriangle,
  ArrowLeftRight,
  Cpu,
  FlaskConical,
  Info,
  Lock,
  Shield,
  Sparkles,
} from 'lucide-react';
import { BidiMode, BuiltinPresetName, EncodeConfig } from '../lib/api';

interface LayerPanelProps {
  config: EncodeConfig;
  onSelectPreset: (preset: BuiltinPresetName) => void;
  onChange: (next: EncodeConfig) => void;
  onOpenLayerE: () => void;
}

const PRESET_CARDS: {
  id: BuiltinPresetName;
  label: string;
  badge?: string;
  desc: string;
}[] = [
  {
    id: 'blind_eagle',
    label: 'Blind Eagle',
    badge: 'Native font',
    desc: 'Keeps the manuscript in its own typeface and carries a seeded character stream in an embedded clone of it. No Unicode tricks, fully reversible. Outputs *_blind_eagle.docx.',
  },
  {
    id: 'blind_eagle_targeted',
    label: 'Blind Eagle (Targeted)',
    badge: 'Targeted',
    desc: 'Blind Eagle applied only to the regions of a highlighted PDF report, with a 250-character safety margin around each. Outputs *_blind_eagle_targeted.docx.',
  },
  {
    id: 'light',
    label: 'Light',
    desc: 'Subtle Bidi + token bloat + homoglyphs. Minimal file expansion.',
  },
  {
    id: 'balanced',
    label: 'Balanced',
    badge: 'Recommended',
    desc: 'Strong multi-layer defense (A+B+C) passing <20% cleaner recovery.',
  },
  {
    id: 'maximum',
    label: 'Maximum',
    desc: 'Full A+B+C intensity + Layer E1 number substitution enabled.',
  },
  {
    id: 'search_proof',
    label: 'Search-proof only',
    desc: 'Layer C only (85% homoglyphs + 65% ZW). Defeats Ctrl+F & Google search.',
  },
  {
    id: 'visual_exact',
    label: 'Visual-Exact (Full)',
    badge: 'Zero Shift',
    desc: 'Strict core homoglyphs across the full manuscript (smallCaps/caps protected, Layer A/B/ZW off). Outputs *_visual_exact_full.docx.',
  },
  {
    id: 'visual_exact_targeted',
    label: 'Visual-Exact (Targeted PDF)',
    badge: 'Targeted',
    desc: 'Strict Visual-Exact applied ONLY to highlighted paragraphs from a highlighted PDF report. Outputs *_visual_exact_targeted.docx.',
  },
  {
    id: 'pdf_variant',
    label: 'PDF-Variant (E1+E2+B+C)',
    badge: 'PDF-Safe',
    desc: 'Layer E1 numbers + E2 CS word swaps (open font) + B (65%) + C (75%). Survives PDF export.',
  },
];

const InfoTooltip: React.FC<{ text: string }> = ({ text }) => {
  const [open, setOpen] = useState(false);
  return (
    <span className="relative inline-flex items-center">
      <button
        type="button"
        onMouseEnter={() => setOpen(true)}
        onMouseLeave={() => setOpen(false)}
        onClick={() => setOpen((v) => !v)}
        aria-label="Layer info"
        className="rounded-full p-0.5 text-slate-400 hover:bg-slate-100 hover:text-indigo-600"
      >
        <Info className="h-3.5 w-3.5" />
      </button>
      {open && (
        <div className="absolute bottom-full left-1/2 z-30 mb-2 w-64 -translate-x-1/2 rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-[11px] leading-relaxed text-slate-100 shadow-lg">
          {text}
        </div>
      )}
    </span>
  );
};

export const LayerPanel: React.FC<LayerPanelProps> = ({
  config,
  onSelectPreset,
  onChange,
  onOpenLayerE,
}) => {
  const update = (patch: Partial<EncodeConfig>) => {
    onChange({ ...config, preset: 'custom', ...patch });
  };

  const pct = (v: number) => `${Math.round(v * 100)}%`;

  return (
    <div className="space-y-5">
      {/* Preset Selector */}
      <div>
        <div className="mb-2.5 flex items-center justify-between">
          <h3 className="text-sm font-semibold text-slate-900">Protection Preset</h3>
          {config.preset === 'custom' && (
            <span className="rounded-full bg-slate-200 px-2.5 py-0.5 text-[11px] font-semibold text-slate-700">
              Custom
            </span>
          )}
        </div>
        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
          {PRESET_CARDS.map((p) => {
            const active = config.preset === p.id;
            return (
              <button
                key={p.id}
                type="button"
                onClick={() => onSelectPreset(p.id)}
                className={`flex flex-col rounded-xl border p-3.5 text-left transition-all ${
                  active
                    ? 'border-indigo-600 bg-indigo-50/70 ring-1 ring-indigo-600'
                    : 'border-slate-200 bg-white hover:border-indigo-300 hover:bg-slate-50'
                }`}
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-sm font-semibold text-slate-900">{p.label}</span>
                  {p.badge && (
                    <span className="rounded-full bg-indigo-600 px-2 py-0.5 text-[10px] font-semibold text-white">
                      {p.badge}
                    </span>
                  )}
                </div>
                <span className="mt-1 text-xs leading-relaxed text-slate-500">{p.desc}</span>
              </button>
            );
          })}
        </div>
      </div>

      {/* Layer A: Bidi Reordering */}
      <div className="rounded-xl border border-slate-200 bg-white p-4">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-start gap-2.5">
            <div className="mt-0.5 rounded-lg bg-indigo-50 p-1.5 text-indigo-600">
              <ArrowLeftRight className="h-4 w-4" />
            </div>
            <div>
              <div className="flex items-center gap-1.5">
                <h4 className="text-sm font-semibold text-slate-900">
                  Layer A — Bidi Reordering
                </h4>
                <InfoTooltip text="Stores words backwards or in nested permuted chunks inside Unicode Bidi overrides/isolates so they render identically to humans while parsers and LLMs read garbled order." />
              </div>
              <p className="text-xs text-slate-500">
                Stored backwards / permuted in XML, displayed forwards on screen.
              </p>
            </div>
          </div>
          <label className="relative inline-flex cursor-pointer items-center">
            <input
              type="checkbox"
              checked={config.layer_a.enabled}
              onChange={(e) =>
                update({ layer_a: { ...config.layer_a, enabled: e.target.checked } })
              }
              className="peer sr-only"
            />
            <div className="h-5 w-9 rounded-full bg-slate-200 after:absolute after:left-[2px] after:top-[2px] after:h-4 after:w-4 after:rounded-full after:bg-white after:transition-all peer-checked:bg-indigo-600 peer-checked:after:translate-x-4" />
          </label>
        </div>

        {config.layer_a.enabled && (
          <div className="mt-4 space-y-3 border-t border-slate-100 pt-3.5">
            <div>
              <div className="mb-1 flex justify-between text-xs">
                <span className="font-medium text-slate-700">Reordering Intensity</span>
                <span className="font-mono font-semibold text-indigo-600">
                  {pct(config.layer_a.intensity)}
                </span>
              </div>
              <input
                type="range"
                min={0}
                max={1}
                step={0.05}
                value={config.layer_a.intensity}
                onChange={(e) =>
                  update({
                    layer_a: { ...config.layer_a, intensity: parseFloat(e.target.value) },
                  })
                }
                className="h-1.5 w-full cursor-pointer appearance-none rounded-lg bg-slate-200 accent-indigo-600"
              />
            </div>

            <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600">
                  Chunk Mode
                </label>
                <select
                  value={config.layer_a.chunk_mode}
                  onChange={(e) =>
                    update({
                      layer_a: {
                        ...config.layer_a,
                        chunk_mode: e.target.value as 'whole' | 'nested',
                      },
                    })
                  }
                  className="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-medium text-slate-800 focus:border-indigo-500 focus:outline-none"
                >
                  <option value="nested">Nested Chunks (Stronger)</option>
                  <option value="whole">Whole Word</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600">
                  Bidi Controls
                </label>
                <select
                  value={config.layer_a.bidi_mode}
                  onChange={(e) =>
                    update({
                      layer_a: { ...config.layer_a, bidi_mode: e.target.value as BidiMode },
                    })
                  }
                  className="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-medium text-slate-800 focus:border-indigo-500 focus:outline-none"
                >
                  <option value="overrides">Overrides (RLO/LRO+PDF)</option>
                  <option value="isolates">Isolates (RLI/LRI+PDI)</option>
                </select>
              </div>
              <div>
                <label className="mb-1 block text-xs font-medium text-slate-600">
                  Min Word Length
                </label>
                <input
                  type="number"
                  min={2}
                  max={12}
                  value={config.layer_a.min_word_length}
                  onChange={(e) =>
                    update({
                      layer_a: {
                        ...config.layer_a,
                        min_word_length: Math.max(2, Math.min(12, Number(e.target.value) || 2)),
                      },
                    })
                  }
                  className="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 text-xs font-medium text-slate-800 focus:border-indigo-500 focus:outline-none"
                />
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Layer B: Token Bloat */}
      <div className="rounded-xl border border-slate-200 bg-white p-4">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-start gap-2.5">
            <div className="mt-0.5 rounded-lg bg-violet-50 p-1.5 text-violet-600">
              <Cpu className="h-4 w-4" />
            </div>
            <div>
              <div className="flex items-center gap-1.5">
                <h4 className="text-sm font-semibold text-slate-900">
                  Layer B — Token Bloat
                </h4>
                <InfoTooltip text="Injects font-verified invisible Variation Selectors between letters, shattering BPE subword tokens (cl100k_base / o200k_base) and inflating LLM context usage." />
              </div>
              <p className="text-xs text-slate-500">
                Invisible default-ignorable modifiers that fragment LLM tokenizers.
              </p>
            </div>
          </div>
          <label className="relative inline-flex cursor-pointer items-center">
            <input
              type="checkbox"
              checked={config.layer_b.enabled}
              onChange={(e) =>
                update({ layer_b: { ...config.layer_b, enabled: e.target.checked } })
              }
              className="peer sr-only"
            />
            <div className="h-5 w-9 rounded-full bg-slate-200 after:absolute after:left-[2px] after:top-[2px] after:h-4 after:w-4 after:rounded-full after:bg-white after:transition-all peer-checked:bg-indigo-600 peer-checked:after:translate-x-4" />
          </label>
        </div>

        {config.layer_b.enabled && (
          <div className="mt-4 space-y-3 border-t border-slate-100 pt-3.5">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <div className="mb-1 flex justify-between text-xs">
                  <span className="font-medium text-slate-700">Bloat Intensity</span>
                  <span className="font-mono font-semibold text-indigo-600">
                    {pct(config.layer_b.intensity)}
                  </span>
                </div>
                <input
                  type="range"
                  min={0}
                  max={1}
                  step={0.05}
                  value={config.layer_b.intensity}
                  onChange={(e) =>
                    update({
                      layer_b: { ...config.layer_b, intensity: parseFloat(e.target.value) },
                    })
                  }
                  className="h-1.5 w-full cursor-pointer appearance-none rounded-lg bg-slate-200 accent-indigo-600"
                />
              </div>
              <div>
                <div className="mb-1 flex justify-between text-xs">
                  <span className="font-medium text-slate-700">Selectors per Letter</span>
                  <span className="font-mono font-semibold text-indigo-600">
                    {config.layer_b.selectors_per_letter}×
                  </span>
                </div>
                <input
                  type="range"
                  min={1}
                  max={8}
                  step={1}
                  value={config.layer_b.selectors_per_letter}
                  onChange={(e) =>
                    update({
                      layer_b: {
                        ...config.layer_b,
                        selectors_per_letter: parseInt(e.target.value, 10),
                      },
                    })
                  }
                  className="h-1.5 w-full cursor-pointer appearance-none rounded-lg bg-slate-200 accent-indigo-600"
                />
              </div>
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <label className="flex items-center gap-2 text-slate-700">
                <input
                  type="checkbox"
                  checked={config.layer_b.use_supplemental_plane}
                  onChange={(e) =>
                    update({
                      layer_b: {
                        ...config.layer_b,
                        use_supplemental_plane: e.target.checked,
                      },
                    })
                  }
                  className="rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                />
                Use supplemental plane (U+E0100–E01EF) if font-verified
              </label>
              <span className="font-mono text-[11px] text-slate-500">
                Cap: {config.layer_b.max_expansion_ratio}× /{' '}
                {config.layer_b.max_total_chars.toLocaleString()} chars
              </span>
            </div>

            {config.layer_b.selectors_per_letter >= 4 && (
              <div className="flex items-start gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-[11px] text-amber-800">
                <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0 text-amber-600" />
                <span>
                  High selector density can expand total characters past 65,535 (common LMS / DB
                  TEXT field limit). Expansion cap ({config.layer_b.max_expansion_ratio}×) will
                  automatically throttle if exceeded.
                </span>
              </div>
            )}
          </div>
        )}
      </div>

      {/* Layer C: Homoglyphs + Zero-Width */}
      <div className="rounded-xl border border-slate-200 bg-white p-4">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-start gap-2.5">
            <div className="mt-0.5 rounded-lg bg-amber-50 p-1.5 text-amber-600">
              <Sparkles className="h-4 w-4" />
            </div>
            <div>
              <div className="flex items-center gap-1.5">
                <h4 className="text-sm font-semibold text-slate-900">
                  Layer C — Homoglyphs & Zero-Width
                </h4>
                <InfoTooltip text="Replaces Latin letters with glyph-identity-verified Cyrillic/Greek confusables (same glyph outline in the document's font) and inserts non-breaking zero-width joiners." />
              </div>
              <p className="text-xs text-slate-500">
                Breaks exact search, copy-paste lookup, and naive text matching/RAG indexing.
              </p>
            </div>
          </div>
          <label className="relative inline-flex cursor-pointer items-center">
            <input
              type="checkbox"
              checked={config.layer_c.enabled}
              onChange={(e) =>
                update({ layer_c: { ...config.layer_c, enabled: e.target.checked } })
              }
              className="peer sr-only"
            />
            <div className="h-5 w-9 rounded-full bg-slate-200 after:absolute after:left-[2px] after:top-[2px] after:h-4 after:w-4 after:rounded-full after:bg-white after:transition-all peer-checked:bg-indigo-600 peer-checked:after:translate-x-4" />
          </label>
        </div>

        {config.layer_c.enabled && (
          <div className="mt-4 space-y-3 border-t border-slate-100 pt-3.5">
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div>
                <div className="mb-1 flex justify-between text-xs">
                  <span className="font-medium text-slate-700">Homoglyph Intensity</span>
                  <span className="font-mono font-semibold text-indigo-600">
                    {pct(config.layer_c.intensity)}
                  </span>
                </div>
                <input
                  type="range"
                  min={0}
                  max={1}
                  step={0.05}
                  value={config.layer_c.intensity}
                  onChange={(e) =>
                    update({
                      layer_c: { ...config.layer_c, intensity: parseFloat(e.target.value) },
                    })
                  }
                  className="h-1.5 w-full cursor-pointer appearance-none rounded-lg bg-slate-200 accent-indigo-600"
                />
              </div>
              <div>
                <div className="mb-1 flex justify-between text-xs">
                  <span className="font-medium text-slate-700">Zero-Width Rate</span>
                  <span className="font-mono font-semibold text-indigo-600">
                    {pct(config.layer_c.zero_width_rate)}
                  </span>
                </div>
                <input
                  type="range"
                  min={0}
                  max={1}
                  step={0.05}
                  value={config.layer_c.zero_width_rate}
                  onChange={(e) =>
                    update({
                      layer_c: {
                        ...config.layer_c,
                        zero_width_rate: parseFloat(e.target.value),
                      },
                    })
                  }
                  className="h-1.5 w-full cursor-pointer appearance-none rounded-lg bg-slate-200 accent-indigo-600"
                />
              </div>
            </div>

            <div className="flex flex-wrap gap-4 text-xs text-slate-700">
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={config.layer_c.enable_homoglyphs}
                  onChange={(e) =>
                    update({
                      layer_c: { ...config.layer_c, enable_homoglyphs: e.target.checked },
                    })
                  }
                  className="rounded border-slate-300 text-indigo-600"
                />
                Glyph-verified homoglyphs
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={config.layer_c.enable_zero_width}
                  onChange={(e) =>
                    update({
                      layer_c: { ...config.layer_c, enable_zero_width: e.target.checked },
                    })
                  }
                  className="rounded border-slate-300 text-indigo-600"
                />
                Non-breaking zero-width chars
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="checkbox"
                  checked={config.layer_c.equations_homoglyphs}
                  onChange={(e) =>
                    update({
                      layer_c: { ...config.layer_c, equations_homoglyphs: e.target.checked },
                    })
                  }
                  className="rounded border-slate-300 text-indigo-600"
                />
                Homoglyphs in OMML equations (opt-in)
              </label>
            </div>
          </div>
        )}
      </div>

      {/* Optional Layer D: Non-extractable Mode */}
      <div className="rounded-xl border border-rose-200/80 bg-rose-50/30 p-4">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-start gap-2.5">
            <div className="mt-0.5 rounded-lg bg-rose-100 p-1.5 text-rose-700">
              <Lock className="h-4 w-4" />
            </div>
            <div>
              <div className="flex items-center gap-1.5">
                <h4 className="text-sm font-semibold text-slate-900">
                  Optional Layer D — Non-extractable Font Mode
                </h4>
                <InfoTooltip text="Embeds a remapped private-use font so copied text becomes unreadable gibberish. Requires explicit acknowledgement and breaks viewers that ignore embedded fonts." />
              </div>
              <p className="text-xs text-slate-600">
                Off by default. Copy-paste produces unreadable characters; requires decode key to
                restore.
              </p>
            </div>
          </div>
          <label className="relative inline-flex cursor-pointer items-center">
            <input
              type="checkbox"
              disabled={!config.layer_d.acknowledge_non_extractable}
              checked={config.layer_d.enabled}
              onChange={(e) =>
                update({ layer_d: { ...config.layer_d, enabled: e.target.checked } })
              }
              className="peer sr-only disabled:cursor-not-allowed"
            />
            <div className="h-5 w-9 rounded-full bg-slate-200 after:absolute after:left-[2px] after:top-[2px] after:h-4 after:w-4 after:rounded-full after:bg-white after:transition-all peer-checked:bg-rose-600 peer-checked:after:translate-x-4 peer-disabled:opacity-50" />
          </label>
        </div>

        <div className="mt-3 rounded-lg border border-rose-200 bg-white/80 p-3">
          <label className="flex cursor-pointer items-start gap-2.5 text-xs text-rose-900">
            <input
              type="checkbox"
              checked={config.layer_d.acknowledge_non_extractable}
              onChange={(e) => {
                const ack = e.target.checked;
                update({
                  layer_d: {
                    ...config.layer_d,
                    acknowledge_non_extractable: ack,
                    enabled: ack ? config.layer_d.enabled : false,
                  },
                });
              }}
              className="mt-0.5 rounded border-rose-300 text-rose-600 focus:ring-rose-500"
            />
            <span>
              <strong>Required confirmation:</strong> I understand Layer D makes copied text
              unreadable, fails in cloud viewers (Google Docs / Word Web) that strip embedded fonts,
              and requires the Decode Key to restore.
            </span>
          </label>
        </div>
      </div>

      {/* Layer E Master Toggle */}
      <div className="rounded-xl border border-indigo-200 bg-indigo-50/40 p-4">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-start gap-2.5">
            <div className="mt-0.5 rounded-lg bg-indigo-100 p-1.5 text-indigo-700">
              <FlaskConical className="h-4 w-4" />
            </div>
            <div>
              <div className="flex items-center gap-1.5">
                <h4 className="text-sm font-semibold text-slate-900">
                  Layer E — Value Substitution (Survives PDF Export)
                </h4>
                <InfoTooltip text="Uses an embedded open-licensed font with remapped digit glyphs (E1), GSUB word ligatures (E2), or letter cipher (E3). Students see the real document, while copy-paste & PDF extractors receive substituted values." />
              </div>
              <p className="text-xs text-slate-600">
                Number substitution, approved word swaps, & viewer compatibility matrix.
              </p>
            </div>
          </div>
          <label className="relative inline-flex cursor-pointer items-center">
            <input
              type="checkbox"
              checked={config.layer_e.enabled}
              onChange={(e) =>
                update({ layer_e: { ...config.layer_e, enabled: e.target.checked } })
              }
              className="peer sr-only"
            />
            <div className="h-5 w-9 rounded-full bg-slate-200 after:absolute after:left-[2px] after:top-[2px] after:h-4 after:w-4 after:rounded-full after:bg-white after:transition-all peer-checked:bg-indigo-600 peer-checked:after:translate-x-4" />
          </label>
        </div>

        <div className="mt-3 flex items-center justify-between border-t border-indigo-100 pt-2.5 text-xs">
          <span className="flex items-center gap-1.5 text-indigo-800">
            <Shield className="h-3.5 w-3.5" />
            {config.layer_e.enabled
              ? `Active: ${[
                  config.layer_e.e1_number_substitution && 'E1 Numbers',
                  config.layer_e.e2_word_swaps && 'E2 Word Swaps',
                  config.layer_e.e3_letter_cipher && 'E3 Letter Cipher',
                ]
                  .filter(Boolean)
                  .join(', ') || 'None selected'}`
              : 'Disabled — enable to variant numbers/terms across PDF exports'}
          </span>
          <button
            type="button"
            onClick={onOpenLayerE}
            className="font-semibold text-indigo-700 hover:text-indigo-900 hover:underline"
          >
            Configure Layer E →
          </button>
        </div>
      </div>
    </div>
  );
};
