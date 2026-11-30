import React from 'react';
import {
  Accessibility,
  AlertTriangle,
  Brain,
  Camera,
  FileOutput,
  FileWarning,
  Info,
  MonitorOff,
  SlidersHorizontal,
} from 'lucide-react';

const LIMITATIONS = [
  {
    icon: MonitorOff,
    title: 'Layer E Embedded-Font Viewer Caveat',
    severity: 'Critical',
    badgeClass: 'bg-rose-100 text-rose-800',
    body: 'Layer E (number substitution, word swaps, letter cipher) depends on the student’s viewer honoring embedded OpenType fonts. Desktop Microsoft Word, LibreOffice Writer, and PDFs exported from Word/LibreOffice are SAFE. Cloud viewers such as Google Docs, Word for the Web, Apple Pages, and many LMS inline previews ignore embedded fonts and will display the substituted values directly to students. Always consult the Viewer Compatibility Matrix or distribute an exported PDF.',
  },
  {
    icon: FileOutput,
    title: 'PDF Export (Robustness Route 8)',
    severity: 'High',
    badgeClass: 'bg-amber-100 text-amber-800',
    body: 'When a student exports a .docx to PDF, the PDF generator flattens visual layout into glyph runs. This often strips Unicode Bidi controls (Layer A) and invisible variation selectors (Layer B). Only Layer E (embedded font value substitution) reliably survives PDF export and subsequent PDF text extraction.',
  },
  {
    icon: Camera,
    title: 'Screenshots, Camera Photos, OCR & Vision LLMs',
    severity: 'Fundamental',
    badgeClass: 'bg-rose-100 text-rose-800',
    body: 'Blind Eyes is a text-layer defense. Because protected documents are designed to look visually identical to human eyes, any student who takes a screenshot or phone photo and feeds it to OCR or a Vision-capable LLM (GPT-4o Vision, Claude Vision, Gemini) bypasses all Unicode and font-remapping layers completely.',
  },
  {
    icon: SlidersHorizontal,
    title: 'Unicode Normalization & Confusable Cleaners',
    severity: 'Medium',
    badgeClass: 'bg-amber-100 text-amber-800',
    body: 'Single-layer defenses (such as zero-width characters or homoglyphs alone) are easily defeated by NFKC normalization, default-ignorable strippers, and UTS #39 confusable skeletons. Use the Balanced or Maximum preset (combining Layers A + B + C) and verify the Recovery Matrix stays below 20% word recovery across all chained cleaners.',
  },
  {
    icon: Brain,
    title: 'Frontier Reasoning LLMs',
    severity: 'Medium',
    badgeClass: 'bg-amber-100 text-amber-800',
    body: 'Strong frontier reasoning models can sometimes reconstruct mildly scrambled or homoglyph-substituted text from surrounding context. Combining nested Bidi reordering (Layer A), high token bloat (Layer B), homoglyphs (Layer C), and Layer E1 number substitution substantially degrades automated solving.',
  },
  {
    icon: Accessibility,
    title: 'Screen Readers & Accessibility Accommodations',
    severity: 'Important',
    badgeClass: 'bg-indigo-100 text-indigo-800',
    body: 'Hidden Unicode Bidi overrides, zero-width joiners, homoglyphs, and remapped fonts severely break assistive screen readers (NVDA, JAWS, VoiceOver). Blind Eyes keeps Image Alt-Text unencoded by default and automatically generates an unencoded Accessible Copy (.docx) for every protected document — always distribute that Accessible Copy to students with documented accommodations.',
  },
];

export const AboutLimits: React.FC = () => {
  return (
    <div className="mx-auto max-w-5xl space-y-6">
      {/* Intro Banner */}
      <div className="rounded-xl border border-indigo-200 bg-gradient-to-br from-indigo-50 via-white to-slate-50 p-6 shadow-sm">
        <div className="flex items-start gap-3">
          <div className="rounded-lg bg-indigo-600 p-2 text-white">
            <Info className="h-5 w-5" />
          </div>
          <div>
            <h2 className="text-lg font-bold text-slate-900">
              Honest Limitations & Examiner Guidance (Section 9)
            </h2>
            <p className="mt-1 text-sm leading-relaxed text-slate-600">
              Blind Eyes is a defense-in-depth academic integrity tool that raises friction against
              casual copy-paste cheating, automated scraping, and naive LLM pasting — while keeping
              your document visually identical for legitimate students. No text-layer obfuscation is
              unbreakable; please review these honest boundaries before deploying in high-stakes
              assessments.
            </p>
          </div>
        </div>
      </div>

      {/* Limitations Grid */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {LIMITATIONS.map((item) => {
          const Icon = item.icon;
          return (
            <div
              key={item.title}
              className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
            >
              <div className="mb-2.5 flex items-start justify-between gap-2">
                <div className="flex items-center gap-2.5">
                  <div className="rounded-lg bg-slate-100 p-2 text-indigo-600">
                    <Icon className="h-4 w-4" />
                  </div>
                  <h3 className="text-sm font-semibold text-slate-900">{item.title}</h3>
                </div>
                <span
                  className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wide ${item.badgeClass}`}
                >
                  {item.severity}
                </span>
              </div>
              <p className="text-xs leading-relaxed text-slate-600">{item.body}</p>
            </div>
          );
        })}
      </div>

      {/* Expected Microsoft Word Side Effects */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="mb-3 flex items-center gap-2">
          <FileWarning className="h-4 w-4 text-amber-600" />
          <h3 className="text-sm font-semibold text-slate-900">
            Expected Microsoft Word & LibreOffice Side Effects
          </h3>
        </div>
        <p className="mb-3 text-xs text-slate-500">
          These behaviors are normal side effects of Unicode-level document protection and do not
          indicate document corruption:
        </p>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3.5">
            <div className="text-xs font-semibold text-slate-800">Find & Replace (Ctrl+F)</div>
            <p className="mt-1 text-[11px] leading-relaxed text-slate-600">
              Searching for normal English words will not match encoded paragraphs because the
              underlying codepoints contain Bidi chunks, zero-width characters, and homoglyphs.
            </p>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3.5">
            <div className="text-xs font-semibold text-slate-800">Word & Character Count</div>
            <p className="mt-1 text-[11px] leading-relaxed text-slate-600">
              Word’s status bar character count will be significantly higher due to Layer B
              variation selectors and Layer C invisible joiners.
            </p>
          </div>
          <div className="rounded-lg border border-slate-200 bg-slate-50 p-3.5">
            <div className="text-xs font-semibold text-slate-800">Spell-Check Underlines</div>
            <p className="mt-1 text-[11px] leading-relaxed text-slate-600">
              Word may underline protected words with red squiggles unless spell-checking is
              disabled for the document. Always keep your original unencoded master file and Decode
              Key (.key.json) for future edits.
            </p>
          </div>
        </div>
      </div>

      {/* Best Practice Checklist */}
      <div className="flex items-start gap-3 rounded-xl border border-amber-200 bg-amber-50/70 p-4 text-xs text-amber-950">
        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
        <div>
          <strong>Examiner Best Practice:</strong> Always archive the downloaded{' '}
          <code className="rounded bg-amber-100 px-1 py-0.5">.key.json</code> alongside your
          original document, verify visual fidelity in <strong>Visual Preview</strong> before
          publishing, and click <strong>Purge Session</strong> when finished on shared workstations.
        </div>
      </div>
    </div>
  );
};
