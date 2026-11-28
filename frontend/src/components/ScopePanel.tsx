import React, { useState } from 'react';
import { Code2, FileSliders, Plus, ShieldCheck } from 'lucide-react';
import { EncodeConfig, ScopeConfig, TrackedChangesMode } from '../lib/api';

interface ScopePanelProps {
  config: EncodeConfig;
  onChange: (next: EncodeConfig) => void;
}

export const ScopePanel: React.FC<ScopePanelProps> = ({ config, onChange }) => {
  const [styleInput, setStyleInput] = useState('');
  const [wordInput, setWordInput] = useState('');
  const scope = config.scope;

  const updateScope = (patch: Partial<ScopeConfig>) => {
    onChange({
      ...config,
      scope: { ...scope, ...patch },
    });
  };

  const addStyle = () => {
    const val = styleInput.trim();
    if (!val || scope.exclude_styles.includes(val)) return;
    updateScope({ exclude_styles: [...scope.exclude_styles, val] });
    setStyleInput('');
  };

  const addWord = () => {
    const val = wordInput.trim();
    if (!val || scope.exclude_words.includes(val)) return;
    updateScope({ exclude_words: [...scope.exclude_words, val] });
    setWordInput('');
  };

  const scopeToggles: {
    key: keyof ScopeConfig;
    label: string;
    desc: string;
  }[] = [
    { key: 'encode_headings', label: 'Headings', desc: 'Protect section & question headings' },
    {
      key: 'encode_headers_footers',
      label: 'Headers & Footers',
      desc: 'Protect running headers and footers',
    },
    {
      key: 'encode_footnotes_endnotes',
      label: 'Footnotes & Endnotes',
      desc: 'Protect notes and citations',
    },
    { key: 'encode_tables', label: 'Tables', desc: 'Protect table cells (preserves layout)' },
    { key: 'encode_textboxes', label: 'Textboxes & Shapes', desc: 'Protect DrawingML textboxes' },
    {
      key: 'encode_equations',
      label: 'Equations (OMML)',
      desc: 'Zero-width protection inside math runs',
    },
    {
      key: 'encode_alt_text',
      label: 'Image Alt-Text (OFF by default)',
      desc: 'Keep OFF to preserve accessibility for screen readers',
    },
    {
      key: 'clear_metadata',
      label: 'Clear Document Metadata',
      desc: 'Strip author, lastModifiedBy, and revision metadata',
    },
  ];

  return (
    <div className="space-y-5">
      {/* Code / Monospace Protection */}
      <div className="rounded-xl border border-slate-200 bg-white p-4">
        <div className="flex items-start justify-between gap-3">
          <div className="flex items-start gap-2.5">
            <div className="mt-0.5 rounded-lg bg-slate-100 p-1.5 text-slate-700">
              <Code2 className="h-4 w-4" />
            </div>
            <div>
              <h4 className="text-sm font-semibold text-slate-900">
                Exclude Monospace / Code Runs
              </h4>
              <p className="text-xs text-slate-500">
                Default ON for OS & programming labs so students can still copy/compile code
                snippets cleanly (Consolas, Courier New, Liberation Mono, Cascadia, etc.).
              </p>
            </div>
          </div>
          <label className="relative inline-flex cursor-pointer items-center">
            <input
              type="checkbox"
              checked={scope.exclude_monospace}
              onChange={(e) => updateScope({ exclude_monospace: e.target.checked })}
              className="peer sr-only"
            />
            <div className="h-5 w-9 rounded-full bg-slate-200 after:absolute after:left-[2px] after:top-[2px] after:h-4 after:w-4 after:rounded-full after:bg-white after:transition-all peer-checked:bg-indigo-600 peer-checked:after:translate-x-4" />
          </label>
        </div>
      </div>

      {/* Excluded Styles & Custom Words */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-600">
            Exclude Word Styles
          </h4>
          <p className="mt-0.5 text-[11px] text-slate-500">
            Paragraphs using these styles are left untouched.
          </p>
          <div className="mt-2.5 flex gap-1.5">
            <input
              type="text"
              value={styleInput}
              onChange={(e) => setStyleInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault();
                  addStyle();
                }
              }}
              placeholder="e.g. Code, Rubric..."
              className="flex-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
            />
            <button
              type="button"
              onClick={addStyle}
              className="inline-flex items-center rounded-lg bg-slate-800 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-slate-900"
            >
              <Plus className="h-3.5 w-3.5" />
            </button>
          </div>
          <div className="mt-2.5 flex flex-wrap gap-1.5">
            {scope.exclude_styles.map((style) => (
              <span
                key={style}
                className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs text-slate-700"
              >
                {style}
                <button
                  type="button"
                  onClick={() =>
                    updateScope({
                      exclude_styles: scope.exclude_styles.filter((s) => s !== style),
                    })
                  }
                  className="text-slate-400 hover:text-rose-600"
                >
                  ×
                </button>
              </span>
            ))}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <h4 className="text-xs font-semibold uppercase tracking-wider text-slate-600">
            Custom Excluded Words
          </h4>
          <p className="mt-0.5 text-[11px] text-slate-500">
            Exact words/identifiers never modified (e.g. course codes, URLs).
          </p>
          <div className="mt-2.5 flex gap-1.5">
            <input
              type="text"
              value={wordInput}
              onChange={(e) => setWordInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') {
                  e.preventDefault();
                  addWord();
                }
              }}
              placeholder="e.g. CS301, POSIX..."
              className="flex-1 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs focus:border-indigo-500 focus:outline-none"
            />
            <button
              type="button"
              onClick={addWord}
              className="inline-flex items-center rounded-lg bg-slate-800 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-slate-900"
            >
              <Plus className="h-3.5 w-3.5" />
            </button>
          </div>
          <div className="mt-2.5 flex flex-wrap gap-1.5">
            {scope.exclude_words.length > 0 ? (
              scope.exclude_words.map((word) => (
                <span
                  key={word}
                  className="inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-indigo-50 px-2 py-0.5 font-mono text-xs text-indigo-800"
                >
                  {word}
                  <button
                    type="button"
                    onClick={() =>
                      updateScope({
                        exclude_words: scope.exclude_words.filter((w) => w !== word),
                      })
                    }
                    className="text-indigo-400 hover:text-rose-600"
                  >
                    ×
                  </button>
                </span>
              ))
            ) : (
              <span className="text-xs text-slate-400">No custom excluded words</span>
            )}
          </div>
        </div>
      </div>

      {/* Document Regions */}
      <div className="rounded-xl border border-slate-200 bg-white p-4">
        <div className="mb-3 flex items-center gap-2">
          <FileSliders className="h-4 w-4 text-indigo-600" />
          <h4 className="text-sm font-semibold text-slate-900">Document Regions & Privacy</h4>
        </div>
        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
          {scopeToggles.map((item) => {
            const checked = Boolean(scope[item.key]);
            return (
              <label
                key={item.key}
                className="flex cursor-pointer items-start justify-between gap-2 rounded-lg border border-slate-100 bg-slate-50/70 p-2.5 hover:border-indigo-200"
              >
                <div>
                  <div className="text-xs font-semibold text-slate-800">{item.label}</div>
                  <div className="text-[11px] text-slate-500">{item.desc}</div>
                </div>
                <input
                  type="checkbox"
                  checked={checked}
                  onChange={(e) => updateScope({ [item.key]: e.target.checked })}
                  className="mt-0.5 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
                />
              </label>
            );
          })}
        </div>
      </div>

      {/* Tracked Changes Handling */}
      <div className="rounded-xl border border-slate-200 bg-white p-4">
        <div className="mb-2.5 flex items-center gap-2">
          <ShieldCheck className="h-4 w-4 text-indigo-600" />
          <h4 className="text-sm font-semibold text-slate-900">Tracked Changes Handling</h4>
        </div>
        <div className="grid grid-cols-3 gap-2">
          {(
            [
              { id: 'encode', label: 'Encode', desc: 'Encode insertions & comments' },
              { id: 'strip', label: 'Strip', desc: 'Accept/strip revisions first' },
              { id: 'skip', label: 'Skip', desc: 'Leave tracked runs untouched' },
            ] as { id: TrackedChangesMode; label: string; desc: string }[]
          ).map((mode) => {
            const active = scope.tracked_changes_mode === mode.id;
            return (
              <button
                key={mode.id}
                type="button"
                onClick={() => updateScope({ tracked_changes_mode: mode.id })}
                className={`rounded-lg border p-2.5 text-left transition-all ${
                  active
                    ? 'border-indigo-600 bg-indigo-50 text-indigo-950 ring-1 ring-indigo-600'
                    : 'border-slate-200 bg-white text-slate-700 hover:bg-slate-50'
                }`}
              >
                <div className="text-xs font-semibold">{mode.label}</div>
                <div className="mt-0.5 text-[11px] text-slate-500">{mode.desc}</div>
              </button>
            );
          })}
        </div>
      </div>
    </div>
  );
};
