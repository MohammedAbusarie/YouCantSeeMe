import React, { useMemo, useState } from 'react';
import { Code2, Eye, Search, Terminal } from 'lucide-react';
import { MachineViewParagraph } from '../lib/api';

interface MachineViewProps {
  paragraphs: MachineViewParagraph[];
  filename?: string;
}

interface TokenBadge {
  label: string;
  title: string;
  colorClass: string;
}

function classifyCodePoint(cp: number): TokenBadge | 'homoglyph' | null {
  switch (cp) {
    case 0x202e:
      return {
        label: '⟨RLO⟩',
        title: 'U+202E RIGHT-TO-LEFT OVERRIDE',
        colorClass: 'bg-rose-100 text-rose-800 border-rose-300',
      };
    case 0x202d:
      return {
        label: '⟨LRO⟩',
        title: 'U+202D LEFT-TO-RIGHT OVERRIDE',
        colorClass: 'bg-rose-100 text-rose-800 border-rose-300',
      };
    case 0x202c:
      return {
        label: '⟨PDF⟩',
        title: 'U+202C POP DIRECTIONAL FORMATTING',
        colorClass: 'bg-pink-100 text-pink-800 border-pink-300',
      };
    case 0x2067:
      return {
        label: '⟨RLI⟩',
        title: 'U+2067 RIGHT-TO-LEFT ISOLATE',
        colorClass: 'bg-rose-100 text-rose-800 border-rose-300',
      };
    case 0x2066:
      return {
        label: '⟨LRI⟩',
        title: 'U+2066 LEFT-TO-RIGHT ISOLATE',
        colorClass: 'bg-rose-100 text-rose-800 border-rose-300',
      };
    case 0x2068:
      return {
        label: '⟨FSI⟩',
        title: 'U+2068 FIRST STRONG ISOLATE',
        colorClass: 'bg-rose-100 text-rose-800 border-rose-300',
      };
    case 0x2069:
      return {
        label: '⟨PDI⟩',
        title: 'U+2069 POP DIRECTIONAL ISOLATE',
        colorClass: 'bg-pink-100 text-pink-800 border-pink-300',
      };
    case 0x200e:
      return {
        label: '⟨LRM⟩',
        title: 'U+200E LEFT-TO-RIGHT MARK',
        colorClass: 'bg-indigo-100 text-indigo-800 border-indigo-300',
      };
    case 0x200f:
      return {
        label: '⟨RLM⟩',
        title: 'U+200F RIGHT-TO-LEFT MARK',
        colorClass: 'bg-indigo-100 text-indigo-800 border-indigo-300',
      };
    case 0x2060:
      return {
        label: '⟨U+2060⟩',
        title: 'U+2060 WORD JOINER',
        colorClass: 'bg-sky-100 text-sky-800 border-sky-300',
      };
    case 0xfeff:
      return {
        label: '⟨U+FEFF⟩',
        title: 'U+FEFF ZERO WIDTH NO-BREAK SPACE',
        colorClass: 'bg-sky-100 text-sky-800 border-sky-300',
      };
    case 0x200b:
      return {
        label: '⟨ZWSP⟩',
        title: 'U+200B ZERO WIDTH SPACE',
        colorClass: 'bg-cyan-100 text-cyan-800 border-cyan-300',
      };
    case 0x200c:
      return {
        label: '⟨ZWNJ⟩',
        title: 'U+200C ZERO WIDTH NON-JOINER',
        colorClass: 'bg-cyan-100 text-cyan-800 border-cyan-300',
      };
    case 0x200d:
      return {
        label: '⟨ZWJ⟩',
        title: 'U+200D ZERO WIDTH JOINER',
        colorClass: 'bg-cyan-100 text-cyan-800 border-cyan-300',
      };
    case 0x00ad:
      return {
        label: '⟨SHY⟩',
        title: 'U+00AD SOFT HYPHEN',
        colorClass: 'bg-slate-200 text-slate-700 border-slate-300',
      };
    case 0x034f:
      return {
        label: '⟨CGJ⟩',
        title: 'U+034F COMBINING GRAPHEME JOINER',
        colorClass: 'bg-teal-100 text-teal-800 border-teal-300',
      };
    default:
      break;
  }

  // Variation Selectors (BMP & Supplemental)
  if ((cp >= 0xfe00 && cp <= 0xfe0f) || (cp >= 0xe0100 && cp <= 0xe01ef)) {
    const hex = cp.toString(16).toUpperCase().padStart(4, '0');
    return {
      label: '⟨VS⟩',
      title: `U+${hex} VARIATION SELECTOR`,
      colorClass: 'bg-violet-100 text-violet-800 border-violet-300',
    };
  }

  // Cyrillic or Greek homoglyphs
  if ((cp >= 0x0400 && cp <= 0x052f) || (cp >= 0x0370 && cp <= 0x03ff)) {
    return 'homoglyph';
  }

  return null;
}

const EncodedParagraphTokens: React.FC<{ text: string }> = React.memo(({ text }) => {
  const nodes = useMemo(() => {
    const result: React.ReactNode[] = [];
    const chars = Array.from(text);
    let buffer = '';
    let keyIdx = 0;

    const flush = () => {
      if (buffer) {
        result.push(<span key={`t-${keyIdx++}`}>{buffer}</span>);
        buffer = '';
      }
    };

    for (let i = 0; i < chars.length; i++) {
      const ch = chars[i];
      const cp = ch.codePointAt(0)!;
      const kind = classifyCodePoint(cp);

      if (kind === null) {
        buffer += ch;
      } else if (kind === 'homoglyph') {
        flush();
        const hex = cp.toString(16).toUpperCase().padStart(4, '0');
        const script = cp >= 0x0400 ? 'Cyrillic' : 'Greek';
        result.push(
          <span
            key={`h-${keyIdx++}`}
            title={`${script} Homoglyph: U+${hex}`}
            className="mx-[0.5px] inline-block rounded bg-amber-200/90 px-0.5 font-semibold text-amber-950 ring-1 ring-amber-400/70"
          >
            {ch}
          </span>
        );
      } else {
        flush();
        result.push(
          <span
            key={`b-${keyIdx++}`}
            title={kind.title}
            className={`mx-[1px] inline-block rounded border px-1 py-0 font-mono text-[10px] font-semibold leading-tight align-middle ${kind.colorClass}`}
          >
            {kind.label}
          </span>
        );
      }
    }
    flush();
    return result;
  }, [text]);

  return (
    <div className="logical-token-view break-words font-mono text-xs leading-7 text-slate-800">
      {nodes}
    </div>
  );
});

EncodedParagraphTokens.displayName = 'EncodedParagraphTokens';

export const MachineView: React.FC<MachineViewProps> = ({ paragraphs, filename }) => {
  const [query, setQuery] = useState('');
  const [showOriginal, setShowOriginal] = useState(true);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return paragraphs;
    return paragraphs.filter(
      (p) => p.original.toLowerCase().includes(q) || String(p.index).includes(q)
    );
  }, [paragraphs, query]);

  if (!paragraphs || paragraphs.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center">
        <Terminal className="mx-auto h-9 w-9 text-slate-300" />
        <p className="mt-3 text-sm font-semibold text-slate-700">No Machine View data yet</p>
        <p className="mt-1 text-xs text-slate-500">
          Encode an document in <strong>Protect Document</strong> to inspect the exact Unicode stream,
          reversed logical order, homoglyphs, and per-paragraph token inflation.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {/* Header + Legend */}
      <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="flex items-center gap-2 text-base font-semibold text-slate-900">
              <Code2 className="h-4 w-4 text-indigo-600" />
              Machine View — What Parsers & LLMs Receive
            </h2>
            <p className="text-xs text-slate-500">
              {filename ? `${filename} · ` : ''}
              Showing logical XML codepoint order (browser bidi isolated so reversed characters
              stay visible).
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-slate-400" />
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Filter paragraphs..."
                className="w-48 rounded-lg border border-slate-200 bg-slate-50 py-1.5 pl-8 pr-2.5 text-xs focus:border-indigo-500 focus:bg-white focus:outline-none"
              />
            </div>
            <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50">
              <input
                type="checkbox"
                checked={showOriginal}
                onChange={(e) => setShowOriginal(e.target.checked)}
                className="rounded border-slate-300 text-indigo-600"
              />
              <Eye className="h-3.5 w-3.5 text-slate-500" />
              Show Human View
            </label>
          </div>
        </div>

        {/* Color Legend */}
        <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3 text-[11px]">
          <span className="font-semibold text-slate-500">Legend:</span>
          <span className="rounded border border-rose-300 bg-rose-100 px-1.5 py-0.5 font-mono font-semibold text-rose-800">
            ⟨RLO⟩ ⟨LRO⟩ ⟨PDF⟩
          </span>
          <span className="text-slate-500">Bidi overrides/isolates</span>
          <span className="rounded border border-indigo-300 bg-indigo-100 px-1.5 py-0.5 font-mono font-semibold text-indigo-800">
            ⟨LRM⟩
          </span>
          <span className="text-slate-500">Directional marks</span>
          <span className="rounded border border-sky-300 bg-sky-100 px-1.5 py-0.5 font-mono font-semibold text-sky-800">
            ⟨U+2060⟩ ⟨U+FEFF⟩
          </span>
          <span className="text-slate-500">Zero-width joiners</span>
          <span className="rounded border border-violet-300 bg-violet-100 px-1.5 py-0.5 font-mono font-semibold text-violet-800">
            ⟨VS⟩
          </span>
          <span className="text-slate-500">Variation selectors</span>
          <span className="rounded bg-amber-200 px-1.5 py-0.5 font-mono font-semibold text-amber-950 ring-1 ring-amber-400">
            а е о р
          </span>
          <span className="text-slate-500">Cyrillic/Greek homoglyphs</span>
        </div>
      </div>

      {/* Paragraph Cards */}
      <div className="space-y-3">
        {filtered.map((p) => {
          const bloat = p.tokens_before > 0 ? p.tokens_after / p.tokens_before : 1;
          return (
            <div
              key={p.index}
              className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm"
            >
              <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 bg-slate-50 px-4 py-2">
                <span className="font-mono text-xs font-semibold text-slate-600">
                  Paragraph #{p.index + 1}
                </span>
                <div className="flex items-center gap-2 text-xs">
                  <span className="text-slate-500">Tokens:</span>
                  <span className="font-mono font-semibold text-slate-700">
                    {p.tokens_before} → {p.tokens_after}
                  </span>
                  <span
                    className={`rounded-full px-2 py-0.5 font-mono text-[11px] font-semibold ${
                      bloat >= 2.5
                        ? 'bg-indigo-100 text-indigo-800'
                        : bloat >= 1.5
                          ? 'bg-emerald-100 text-emerald-800'
                          : 'bg-slate-200 text-slate-700'
                    }`}
                  >
                    {bloat.toFixed(2)}×
                  </span>
                </div>
              </div>

              <div
                className={`grid grid-cols-1 divide-y divide-slate-100 ${
                  showOriginal ? 'lg:grid-cols-2 lg:divide-x lg:divide-y-0' : ''
                }`}
              >
                {showOriginal && (
                  <div className="p-4">
                    <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
                      Human View (Visual)
                    </div>
                    <p className="text-sm leading-relaxed text-slate-800" dir="auto">
                      {p.original}
                    </p>
                  </div>
                )}

                <div className="bg-slate-50/40 p-4">
                  <div className="mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-indigo-500">
                    Machine View (Raw Logical Codepoints)
                  </div>
                  <EncodedParagraphTokens text={p.encoded} />
                </div>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
};
