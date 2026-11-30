"""HTML and JSON test report generator + mandatory Layer E Viewer Compatibility Matrix."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path
from typing import Any, Dict, List

from jinja2 import Environment, select_autoescape


# ---------------------------------------------------------------------------
# Mandatory Layer E Viewer Compatibility Matrix
# ---------------------------------------------------------------------------

VIEWER_COMPATIBILITY_MATRIX: List[Dict[str, Any]] = [
    {
        "viewer": "Microsoft Word Desktop (Windows)",
        "honors_embedded_fonts": True,
        "status": "safe",
        "layer_e_behavior": "Renders embedded OpenType/TrueType variant fonts accurately; students see true document values while copy-paste/parsers extract substituted values.",
        "mitigation": "Recommended primary distribution target for .docx with Layer E. Verify with Word PDF export before distribution.",
    },
    {
        "viewer": "Microsoft Word Desktop (macOS)",
        "honors_embedded_fonts": True,
        "status": "safe",
        "layer_e_behavior": "Honors embedded TrueType fonts in Word 2019/365 for macOS; displays true visual values.",
        "mitigation": "Verify on macOS Word 16.30+ if students use MacBooks; older Word 2016 for Mac had partial embedding support.",
    },
    {
        "viewer": "LibreOffice Writer (Windows/macOS/Linux)",
        "honors_embedded_fonts": True,
        "status": "safe",
        "layer_e_behavior": "Loads embedded fonts from word/fonts/ and preserves glyph remapping when exporting to PDF.",
        "mitigation": "Safe for both viewing and PDF export; also used by Blind Eyes's visual-diff harness.",
    },
    {
        "viewer": "Microsoft Word Online (Browser)",
        "honors_embedded_fonts": False,
        "status": "unsafe",
        "layer_e_behavior": "Ignores embedded custom fonts and substitutes a fallback system/web font — students WOULD SEE VARIANTED NUMBERS/WORDS.",
        "mitigation": "DO NOT distribute raw Layer E .docx for Word Online viewing. Export to PDF from Word Desktop or LibreOffice first (embedded font subsets travel inside PDF).",
    },
    {
        "viewer": "Microsoft Word Mobile (iOS / Android)",
        "honors_embedded_fonts": False,
        "status": "unsafe",
        "layer_e_behavior": "Unreliably honors or ignores embedded .docx fonts on mobile builds; fallback fonts will display substituted values.",
        "mitigation": "Distribute as PDF exported from Word Desktop/LibreOffice, or disable Layer E (use Layers A+B+C only) for mobile .docx distribution.",
    },
    {
        "viewer": "Google Docs Import (.docx)",
        "honors_embedded_fonts": False,
        "status": "unsafe",
        "layer_e_behavior": "Strips embedded fonts on import and renders raw underlying codepoints — students WOULD SEE VARIANTED NUMBERS/WORDS.",
        "mitigation": "Never open Layer E .docx directly in Google Docs. Distribute as PDF (or disable Layer E if students must edit in Google Docs).",
    },
    {
        "viewer": "Apple Pages",
        "honors_embedded_fonts": False,
        "status": "unsafe",
        "layer_e_behavior": "Ignores OOXML embedded fonts and substitutes macOS/iOS system fonts — students WOULD SEE VARIANTED VALUES.",
        "mitigation": "Export to PDF from Word Desktop/LibreOffice before sharing with Apple Pages users, or use Layers A+B+C only.",
    },
    {
        "viewer": "WPS Office",
        "honors_embedded_fonts": False,
        "status": "unsafe",
        "layer_e_behavior": "Inconsistent embedded font support across platforms/versions; may fall back to system font and expose substituted text.",
        "mitigation": "Treat as unsafe for raw Layer E .docx. Distribute as PDF exported from Word Desktop/LibreOffice.",
    },
    {
        "viewer": "iOS Quick Look / macOS Finder Preview",
        "honors_embedded_fonts": False,
        "status": "unsafe",
        "layer_e_behavior": "Ignores embedded .docx fonts when previewing .docx files — students previewing in LMS/Files app WOULD SEE VARIANTED VALUES.",
        "mitigation": "Distribute as PDF (Quick Look honors PDF embedded font subsets) or disable Layer E for .docx-only delivery.",
    },
    {
        "viewer": "Android Default Viewers (Drive / Files / Viewer)",
        "honors_embedded_fonts": False,
        "status": "unsafe",
        "layer_e_behavior": "Strips or ignores embedded .docx fonts and renders fallback Roboto/Noto — students WOULD SEE VARIANTED VALUES.",
        "mitigation": "Distribute as PDF exported from Word Desktop/LibreOffice, or use Layers A+B+C only.",
    },
]


HONEST_LIMITATIONS: List[Dict[str, str]] = [
    {
        "title": "Screenshots + OCR / Vision LLMs (Route 13)",
        "detail": "Not protected by design. Because Blind Eyes preserves pixel-identical visual rendering for human readers, a student who photographs or screenshots the document and feeds the image to an OCR engine or Vision LLM bypasses text-layer protections.",
    },
    {
        "title": "Manual Retyping",
        "detail": "A student who reads the document visually and manually types the question into an AI tool bypasses all text-layer and font-layer defenses.",
    },
    {
        "title": "Accessibility & Screen Readers",
        "detail": "Text-level obfuscation (Layers A/B/C) and font value substitution (Layer E) degrade screen-reader output. Always keep the untouched original .docx (accessible copy) for students with documented accessibility accommodations.",
    },
    {
        "title": "Layer E Viewer Compatibility",
        "detail": "Layer E relies on embedded OpenType/TrueType fonts. Viewers that ignore embedded .docx fonts (Word Online, Google Docs, Apple Pages, mobile viewers, Quick Look) will show the substituted values to students. Export to PDF from Word Desktop/LibreOffice if students use mixed viewers.",
    },
    {
        "title": "Unprotected Embedded Objects",
        "detail": "Text baked inside raster images, charts, SmartArt diagrams, or embedded OLE objects is not rewritten by Blind Eyes and is flagged during document inspection.",
    },
]


# ---------------------------------------------------------------------------
# JSON Report Generator
# ---------------------------------------------------------------------------


def generate_json_report(report_data: Dict[str, Any], out_json: str) -> str:
    """Write a complete, deterministic JSON test report to ``out_json``."""
    out_path = Path(out_json)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    payload = dict(report_data)
    payload.setdefault("generated_at", dt.datetime.now(dt.timezone.utc).isoformat())
    payload.setdefault("viewer_compatibility_matrix", VIEWER_COMPATIBILITY_MATRIX)
    payload.setdefault("honest_limitations", HONEST_LIMITATIONS)

    out_path.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False, default=str),
        encoding="utf-8",
    )
    return str(out_path)


# ---------------------------------------------------------------------------
# Self-Contained Printable HTML Report Generator
# ---------------------------------------------------------------------------

_HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1.0" />
<title>Blind Eyes Verification Report — {{ document_name }}</title>
<style>
  :root {
    --bg: #f8fafc;
    --card: #ffffff;
    --border: #e2e8f0;
    --text: #0f172a;
    --muted: #475569;
    --accent: #1d4ed8;
    --pass-bg: #dcfce7;
    --pass-fg: #166534;
    --fail-bg: #fee2e2;
    --fail-fg: #991b1b;
    --warn-bg: #fef3c7;
    --warn-fg: #92400e;
    --info-bg: #e0f2fe;
    --info-fg: #075985;
  }
  * { box-sizing: border-box; }
  body {
    margin: 0;
    padding: 24px;
    background: var(--bg);
    color: var(--text);
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    font-size: 14px;
    line-height: 1.55;
  }
  .container { max-width: 1120px; margin: 0 auto; }
  header {
    background: #0f172a;
    color: #f8fafc;
    padding: 22px 26px;
    border-radius: 10px;
    margin-bottom: 20px;
  }
  header h1 { margin: 0 0 6px; font-size: 22px; letter-spacing: -0.01em; }
  header .meta { font-size: 13px; color: #cbd5e1; display: flex; flex-wrap: wrap; gap: 16px; }
  section {
    background: var(--card);
    border: 1px solid var(--border);
    border-radius: 10px;
    padding: 18px 22px;
    margin-bottom: 18px;
    page-break-inside: avoid;
  }
  h2 {
    margin: 0 0 12px;
    font-size: 16px;
    color: #0f172a;
    border-bottom: 1px solid var(--border);
    padding-bottom: 6px;
  }
  h3 { margin: 14px 0 8px; font-size: 14px; color: #1e293b; }
  .kpi-grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(180px, 1fr));
    gap: 12px;
    margin-bottom: 12px;
  }
  .kpi {
    border: 1px solid var(--border);
    border-radius: 8px;
    padding: 12px 14px;
    background: #f8fafc;
  }
  .kpi .label { font-size: 11px; text-transform: uppercase; letter-spacing: 0.04em; color: var(--muted); }
  .kpi .value { font-size: 20px; font-weight: 700; margin-top: 2px; }
  .badge {
    display: inline-block;
    padding: 2px 9px;
    border-radius: 999px;
    font-size: 11px;
    font-weight: 700;
    text-transform: uppercase;
    letter-spacing: 0.03em;
  }
  .badge-pass { background: var(--pass-bg); color: var(--pass-fg); }
  .badge-fail { background: var(--fail-bg); color: var(--fail-fg); }
  .badge-warn { background: var(--warn-bg); color: var(--warn-fg); }
  .badge-info { background: var(--info-bg); color: var(--info-fg); }
  table {
    width: 100%;
    border-collapse: collapse;
    font-size: 13px;
    margin-top: 8px;
  }
  th, td {
    text-align: left;
    padding: 8px 10px;
    border-bottom: 1px solid var(--border);
    vertical-align: top;
  }
  th {
    background: #f1f5f9;
    font-weight: 600;
    color: #334155;
    font-size: 12px;
  }
  .num { text-align: right; font-variant-numeric: tabular-nums; }
  .mono { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; }
  .cell-good { background: #ecfdf5; color: #065f46; font-weight: 600; }
  .cell-warn { background: #fffbeb; color: #92400e; font-weight: 600; }
  .cell-bad { background: #fef2f2; color: #991b1b; font-weight: 600; }
  .alert {
    padding: 10px 14px;
    border-radius: 8px;
    margin: 10px 0;
    font-size: 13px;
  }
  .alert-warn { background: var(--warn-bg); color: var(--warn-fg); border: 1px solid #fde68a; }
  .alert-fail { background: var(--fail-bg); color: var(--fail-fg); border: 1px solid #fecaca; }
  .alert-pass { background: var(--pass-bg); color: var(--pass-fg); border: 1px solid #bbf7d0; }
  ul.clean { margin: 6px 0; padding-left: 20px; }
  ul.clean li { margin-bottom: 6px; }
  .muted { color: var(--muted); font-size: 12px; }
  @media print {
    body { background: #ffffff; padding: 0; }
    section { box-shadow: none; border-color: #cbd5e1; }
    header { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
    .badge, .cell-good, .cell-warn, .cell-bad { -webkit-print-color-adjust: exact; print-color-adjust: exact; }
  }
</style>
</head>
<body>
<div class="container">
  <header>
    <h1>Blind Eyes Verification &amp; Robustness Audit Report</h1>
    <div class="meta">
      <span><strong>Document:</strong> {{ document_name }}</span>
      {% if preset %}<span><strong>Preset:</strong> {{ preset }}</span>{% endif %}
      {% if seed is not none %}<span><strong>Seed:</strong> {{ seed }}</span>{% endif %}
      <span><strong>Generated:</strong> {{ generated_at }}</span>
    </div>
  </header>

  <!-- 1. Executive Summary -->
  <section>
    <h2>1. Executive Summary</h2>
    <div class="kpi-grid">
      {% if visual %}
      <div class="kpi">
        <div class="label">Visual Fidelity (Min SSIM)</div>
        <div class="value">{{ "%.5f"|format(visual.min_ssim) }}</div>
        <div>
          {% if visual.passed %}<span class="badge badge-pass">Pass</span>
          {% else %}<span class="badge badge-fail">Fail</span>{% endif %}
          <span class="muted">({{ visual.engine }}, {{ visual.original_page_count }}p)</span>
        </div>
      </div>
      {% endif %}

      {% if structural %}
      <div class="kpi">
        <div class="label">Structural OOXML Integrity</div>
        <div class="value">{{ structural.checked_parts_count }} parts</div>
        <div>
          {% if structural.passed %}<span class="badge badge-pass">Pass</span>
          {% else %}<span class="badge badge-fail">Fail</span>{% endif %}
          <span class="muted">({{ structural.binary_assets_verified }} binary verified)</span>
        </div>
      </div>
      {% endif %}

      {% if similarity %}
      <div class="kpi">
        <div class="label">Raw Word Recovery</div>
        <div class="value">{{ "%.1f"|format(similarity.word_recovery_rate * 100) }}%</div>
        <div class="muted">Exact match: {{ "%.1f"|format(similarity.exact_match_rate * 100) }}%</div>
      </div>
      {% endif %}

      {% if tokens %}
      <div class="kpi">
        <div class="label">Token Bloat (cl100k / o200k)</div>
        <div class="value">{{ "%.2f"|format(tokens.cl100k_bloat) }}&times; / {{ "%.2f"|format(tokens.o200k_bloat) }}&times;</div>
        <div class="muted">{{ tokens.char_count_before }} &rarr; {{ tokens.char_count_after }} chars</div>
      </div>
      {% endif %}

      {% if robustness %}
      <div class="kpi">
        <div class="label">Section 8b Strong Preset</div>
        <div class="value">{{ "%.1f"|format(robustness.max_evaluated_recovery_pct) }}% max</div>
        <div>
          {% if robustness.strong_preset_passed %}<span class="badge badge-pass">Pass (&lt;20%)</span>
          {% else %}<span class="badge badge-warn">Review</span>{% endif %}
        </div>
      </div>
      {% endif %}
    </div>
  </section>

  <!-- 2. Visual Fidelity -->
  {% if visual %}
  <section>
    <h2>2. Visual Fidelity (PDF Render &amp; Per-Page SSIM)</h2>
    <p class="muted">
      Engine: <strong>{{ visual.engine }}</strong> |
      DPI: <strong>{{ visual.dpi }}</strong> |
      Threshold: <strong>{{ visual.ssim_threshold }}</strong> |
      Pages: <strong>{{ visual.original_page_count }} original vs {{ visual.encoded_page_count }} encoded</strong>
      ({% if visual.page_count_match %}Match{% else %}MISMATCH{% endif %})
    </p>
    <table>
      <thead>
        <tr>
          <th>Page</th>
          <th class="num">SSIM</th>
          <th class="num">Max Pixel Diff</th>
          <th class="num">Diff Pixels (%)</th>
          <th>Dimensions</th>
          <th>Status</th>
        </tr>
      </thead>
      <tbody>
        {% for p in visual.pages %}
        <tr>
          <td>Page {{ p.page_number }}</td>
          <td class="num mono">{{ "%.6f"|format(p.ssim) }}</td>
          <td class="num mono">{{ p.max_pixel_diff }}</td>
          <td class="num mono">{{ p.diff_pixel_count }} ({{ "%.4f"|format(p.diff_pixel_percent) }}%)</td>
          <td class="mono">{{ p.original_size[0] }}&times;{{ p.original_size[1] }}</td>
          <td>
            {% if p.passed %}<span class="badge badge-pass">Pass</span>
            {% else %}<span class="badge badge-fail">Fail</span>{% endif %}
          </td>
        </tr>
        {% endfor %}
      </tbody>
    </table>
    {% if visual.offending_paragraphs %}
    <h3>Offending Paragraphs</h3>
    <table>
      <thead><tr><th>Page</th><th>Block</th><th class="num">Diff Pixels</th><th>Snippet</th></tr></thead>
      <tbody>
        {% for op in visual.offending_paragraphs %}
        <tr>
          <td>{{ op.page_number }}</td>
          <td>#{{ op.block_index }}</td>
          <td class="num">{{ op.diff_pixel_count }} ({{ "%.2f"|format(op.diff_pixel_percent) }}%)</td>
          <td>{{ op.text }}</td>
        </tr>
        {% endfor %}
      </tbody>
    </table>
    {% endif %}
  </section>
  {% endif %}

  <!-- 3. Structural Integrity -->
  {% if structural %}
  <section>
    <h2>3. Structural OOXML Integrity</h2>
    <div class="kpi-grid">
      <div class="kpi"><div class="label">Valid ZIP</div><div class="value">{{ "Yes" if structural.valid_zip else "No" }}</div></div>
      <div class="kpi"><div class="label">XML Errors</div><div class="value">{{ structural.xml_errors|length }}</div></div>
      <div class="kpi"><div class="label">Binary Mismatches</div><div class="value">{{ structural.binary_asset_mismatches|length }}</div></div>
      <div class="kpi"><div class="label">Rels Mismatches</div><div class="value">{{ structural.rels_mismatches|length }}</div></div>
      <div class="kpi"><div class="label">Structural Diffs</div><div class="value">{{ structural.structural_diffs|length }}</div></div>
      <div class="kpi"><div class="label">Hidden-Text Violations</div><div class="value">{{ structural.hidden_text_violations|length }}</div></div>
    </div>
    {% if structural.xml_errors or structural.binary_asset_mismatches or structural.rels_mismatches or structural.hidden_text_violations or structural.structural_diffs %}
    <div class="alert alert-fail">
      <strong>Structural findings detected:</strong>
      <ul class="clean">
        {% for e in structural.xml_errors %}<li>XML: {{ e }}</li>{% endfor %}
        {% for e in structural.binary_asset_mismatches %}<li>Binary: {{ e }}</li>{% endfor %}
        {% for e in structural.rels_mismatches %}<li>Rels: {{ e }}</li>{% endfor %}
        {% for e in structural.hidden_text_violations %}<li>Invisible runs: {{ e }}</li>{% endfor %}
        {% for d in structural.structural_diffs[:20] %}<li>{{ d.part_name }} {{ d.path }} ({{ d.kind }}): {{ d.detail }}</li>{% endfor %}
      </ul>
    </div>
    {% else %}
    <div class="alert alert-pass">All XML parts are well-formed, binary assets preserve exact SHA-256 hashes, and zero hidden prompt/instruction runs were injected.</div>
    {% endif %}
  </section>
  {% endif %}

  <!-- 4. Similarity & Token Bloat -->
  {% if similarity or tokens %}
  <section>
    <h2>4. Similarity &amp; Tokenizer Bloat Metrics</h2>
    {% if similarity %}
    <table>
      <thead><tr><th>Metric</th><th class="num">Value</th><th>Interpretation</th></tr></thead>
      <tbody>
        <tr><td>Exact Word Match Rate (LCS)</td><td class="num mono">{{ "%.2f"|format(similarity.exact_match_rate * 100) }}%</td><td>Lower is stronger divergence</td></tr>
        <tr><td>Word Overlap (Multiset Jaccard)</td><td class="num mono">{{ "%.2f"|format(similarity.word_overlap * 100) }}%</td><td>Lower is stronger divergence</td></tr>
        <tr><td>Character 5-gram Jaccard</td><td class="num mono">{{ "%.2f"|format(similarity.char_ngram_jaccard * 100) }}%</td><td>Lower breaks substring search</td></tr>
        <tr><td>Winnowing / MinHash Similarity</td><td class="num mono">{{ "%.2f"|format(similarity.winnowing_shingle_similarity * 100) }}%</td><td>Text matching-detector fingerprint overlap</td></tr>
        <tr><td>Levenshtein Similarity</td><td class="num mono">{{ "%.2f"|format(similarity.levenshtein_similarity * 100) }}%</td><td>Edit-distance similarity</td></tr>
        <tr><td>Word Recovery Rate</td><td class="num mono">{{ "%.2f"|format(similarity.word_recovery_rate * 100) }}%</td><td>Share of original words intact in order</td></tr>
        <tr><td>Character Error Rate (CER)</td><td class="num mono">{{ "%.2f"|format(similarity.char_error_rate * 100) }}%</td><td>Higher means greater character divergence</td></tr>
      </tbody>
    </table>
    {% endif %}

    {% if tokens %}
    <h3>Tokenizer Expansion</h3>
    {% if tokens.text_field_warning %}
    <div class="alert alert-warn">
      Encoded text length ({{ tokens.char_count_after }} chars) exceeds common 65,535-char LMS/database TEXT field limit.
    </div>
    {% endif %}
    <table>
      <thead><tr><th>Tokenizer</th><th class="num">Before</th><th class="num">After</th><th class="num">Bloat Factor</th></tr></thead>
      <tbody>
        {% for tname, tinfo in tokens.tokenizers.items() %}
        <tr>
          <td class="mono">{{ tname }}</td>
          <td class="num mono">{{ tinfo.tokens_before }}</td>
          <td class="num mono">{{ tinfo.tokens_after }}</td>
          <td class="num mono">{{ "%.2f"|format(tinfo.bloat_factor) }}&times;</td>
        </tr>
        {% endfor %}
      </tbody>
    </table>
    {% endif %}
  </section>
  {% endif %}

  <!-- 5. Normalization Resistance -->
  {% if normalization %}
  <section>
    <h2>5. Normalization Resistance</h2>
    <p class="muted">
      Honest measurement of word recovery after standard Unicode normalization and confusable stripping.
      Resistance score: <strong>{{ "%.1f"|format(normalization.resistance_score * 100) }}%</strong>
      (Max recovery across stages: <strong>{{ "%.1f"|format(normalization.max_word_recovery * 100) }}%</strong>)
    </p>
    <table>
      <thead>
        <tr>
          <th>Normalization Stage</th>
          <th class="num">Word Recovery</th>
          <th class="num">Exact Match</th>
          <th class="num">5-gram Jaccard</th>
          <th class="num">Winnowing</th>
        </tr>
      </thead>
      <tbody>
        {% for stage_name, st in normalization.stages.items() %}
        <tr>
          <td class="mono">{{ stage_name }}</td>
          <td class="num mono {{ 'cell-good' if st.word_recovery_rate < 0.20 else ('cell-warn' if st.word_recovery_rate < 0.50 else 'cell-bad') }}">
            {{ "%.1f"|format(st.word_recovery_rate * 100) }}%
          </td>
          <td class="num mono">{{ "%.1f"|format(st.exact_match_rate * 100) }}%</td>
          <td class="num mono">{{ "%.1f"|format(st.char_ngram_jaccard * 100) }}%</td>
          <td class="num mono">{{ "%.1f"|format(st.winnowing_shingle_similarity * 100) }}%</td>
        </tr>
        {% endfor %}
      </tbody>
    </table>
  </section>
  {% endif %}

  <!-- 6. Section 8b Robustness Cleaner Suite & Recovery Matrix -->
  {% if robustness %}
  <section>
    <h2>6. Section 8b Robustness Cleaner Suite (Routes 1&ndash;13 &amp; Chains)</h2>
    {% if robustness.failure_reasons %}
    <div class="alert alert-warn">
      <strong>Strong-Preset Threshold Notes:</strong>
      <ul class="clean">
        {% for reason in robustness.failure_reasons %}<li>{{ reason }}</li>{% endfor %}
      </ul>
    </div>
    {% else %}
    <div class="alert alert-pass">All required Section 8b robustness cleaners and chains stayed under the &lt;20% word-recovery threshold with &le;10pp chain amplification.</div>
    {% endif %}
    <table>
      <thead>
        <tr>
          <th>Route</th>
          <th>Cleaner</th>
          <th>Status</th>
          <th class="num">Word Recovery</th>
          <th class="num">Chain Amp</th>
          <th>Result / Notes</th>
        </tr>
      </thead>
      <tbody>
        {% for cid, r in robustness.results.items() %}
        <tr>
          <td class="mono">{{ r.route }}</td>
          <td>{{ r.name }}</td>
          <td>
            {% if r.status == 'ok' %}<span class="badge badge-info">ok</span>
            {% elif r.status == 'not_protected' %}<span class="badge badge-fail">not protected</span>
            {% elif r.status == 'not_run' %}<span class="badge badge-warn">not run</span>
            {% else %}<span class="badge badge-fail">{{ r.status }}</span>{% endif %}
          </td>
          <td class="num mono {% if r.word_recovery_pct is not none %}{{ 'cell-good' if r.word_recovery_pct < 20 else ('cell-warn' if r.word_recovery_pct < 50 else 'cell-bad') }}{% endif %}">
            {% if r.word_recovery_pct is not none %}{{ "%.1f"|format(r.word_recovery_pct) }}%{% else %}&mdash;{% endif %}
          </td>
          <td class="num mono">
            {% if r.chain_amplification is not none %}{{ "%+.1f"|format(r.chain_amplification * 100) }}pp{% else %}&mdash;{% endif %}
          </td>
          <td>
            {% if r.passed is sameas true %}<span class="badge badge-pass">Pass</span>
            {% elif r.passed is sameas false %}<span class="badge badge-fail">Fail</span>{% endif %}
            <span class="muted">{{ r.notes }}</span>
          </td>
        </tr>
        {% endfor %}
      </tbody>
    </table>

    {% if recovery_matrix and recovery_matrix.rows %}
    <h3>Robustness Recovery Matrix (Word Recovery % by Layer Combination)</h3>
    <table>
      <thead>
        <tr>
          <th>Cleaner</th>
          {% for layer in recovery_matrix.layers %}<th class="num">{{ layer }}</th>{% endfor %}
        </tr>
      </thead>
      <tbody>
        {% for row in recovery_matrix.rows %}
        <tr>
          <td>{{ row.name }}</td>
          {% for layer in recovery_matrix.layers %}
          {% set val = row.recovery_pct[layer] %}
          <td class="num mono {{ 'cell-good' if val < 20 else ('cell-warn' if val < 50 else 'cell-bad') }}">{{ "%.1f"|format(val) }}%</td>
          {% endfor %}
        </tr>
        {% endfor %}
      </tbody>
    </table>
    {% endif %}
  </section>
  {% endif %}

  <!-- 7. Multi-Parser Extraction -->
  {% if parsers %}
  <section>
    <h2>7. Multi-Parser Extraction Check</h2>
    <table>
      <thead>
        <tr><th>Parser</th><th>Status</th><th class="num">Word Recovery</th><th class="num">Exact Match</th><th class="num">Extracted Chars</th></tr>
      </thead>
      <tbody>
        {% for pname, pdata in parsers.items() %}
        <tr>
          <td class="mono">{{ pname }}</td>
          <td>
            {% if pdata.available %}<span class="badge badge-info">Available</span>
            {% else %}<span class="badge badge-warn">Not Installed</span>{% endif %}
          </td>
          <td class="num mono">
            {% if pdata.word_recovery_rate is not none %}{{ "%.1f"|format(pdata.word_recovery_rate * 100) }}%{% else %}&mdash;{% endif %}
          </td>
          <td class="num mono">
            {% if pdata.exact_match_rate is not none %}{{ "%.1f"|format(pdata.exact_match_rate * 100) }}%{% else %}&mdash;{% endif %}
          </td>
          <td class="num mono">{{ pdata.char_count if pdata.char_count is not none else "—" }}</td>
        </tr>
        {% endfor %}
      </tbody>
    </table>
  </section>
  {% endif %}

  <!-- 8. Layer E Substituted Answer Key & Viewer Compatibility Matrix -->
  <section>
    <h2>8. Layer E Value Substitution &amp; Mandatory Viewer Compatibility Matrix</h2>
    {% if substitution_map and (substitution_map.numbers or substitution_map.words or substitution_map.digit_permutation) %}
    <h3>Substituted Answer Key (Examiner Reference)</h3>
    {% if substitution_map.digit_permutation %}
    <p class="mono"><strong>E1 Digit Permutation (Visual &rarr; Stored/Substituted):</strong>
      {% for k, v in substitution_map.digit_permutation.items() %}{{ k }}&rarr;{{ v }}{% if not loop.last %}, {% endif %}{% endfor %}
    </p>
    {% endif %}
    {% if substitution_map.numbers %}
    <table>
      <thead><tr><th>Visual (True) Value</th><th>Substituted (Extracted) Value</th><th>Context</th></tr></thead>
      <tbody>
        {% for item in substitution_map.numbers[:50] %}
        <tr>
          <td class="mono">{{ item.visual if item.visual is defined else item.original }}</td>
          <td class="mono">{{ item.substituted if item.substituted is defined else item.stored }}</td>
          <td class="muted">{{ item.context if item.context is defined else "" }}</td>
        </tr>
        {% endfor %}
      </tbody>
    </table>
    {% endif %}
    {% if substitution_map.words %}
    <table>
      <thead><tr><th>Visual (True) Word</th><th>Substituted (Extracted) Word</th></tr></thead>
      <tbody>
        {% for item in substitution_map.words[:50] %}
        <tr>
          <td class="mono">{{ item.original if item.original is defined else item.visual }}</td>
          <td class="mono">{{ item.substituted if item.substituted is defined else item.stored }}</td>
        </tr>
        {% endfor %}
      </tbody>
    </table>
    {% endif %}
    {% else %}
    <p class="muted">Layer E value substitution was not active for this encoding run. The viewer compatibility matrix below applies whenever Layer E is enabled.</p>
    {% endif %}

    <h3>Layer E Viewer Compatibility Matrix</h3>
    <table>
      <thead>
        <tr>
          <th>Viewer / Platform</th>
          <th>Embedded Fonts</th>
          <th>Layer E Status</th>
          <th>Observed Behavior</th>
          <th>Recommended Mitigation</th>
        </tr>
      </thead>
      <tbody>
        {% for row in viewer_matrix %}
        <tr>
          <td><strong>{{ row.viewer }}</strong></td>
          <td>{{ "Honored" if row.honors_embedded_fonts else "Ignored / Unreliable" }}</td>
          <td>
            {% if row.status == 'safe' %}<span class="badge badge-pass">Safe</span>
            {% else %}<span class="badge badge-fail">Unsafe</span>{% endif %}
          </td>
          <td>{{ row.layer_e_behavior }}</td>
          <td>{{ row.mitigation }}</td>
        </tr>
        {% endfor %}
      </tbody>
    </table>
  </section>

  <!-- 9. Honest Limitations -->
  <section>
    <h2>9. Honest Limitations &amp; Responsible Use</h2>
    <ul class="clean">
      {% for lim in limitations %}
      <li><strong>{{ lim.title }}:</strong> {{ lim.detail }}</li>
      {% endfor %}
    </ul>
  </section>
</div>
</body>
</html>
"""

_JINJA_ENV = Environment(autoescape=select_autoescape(["html", "xml"]))
_COMPILED_TEMPLATE = _JINJA_ENV.from_string(_HTML_TEMPLATE)


def generate_html_report(report_data: Dict[str, Any], out_html: str) -> str:
    """Render a clean, self-contained, printable HTML verification report to ``out_html``."""
    out_path = Path(out_html)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    html = _COMPILED_TEMPLATE.render(
        document_name=report_data.get("document_name", "Document Document"),
        preset=report_data.get("preset"),
        seed=report_data.get("seed"),
        generated_at=report_data.get(
            "generated_at", dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        ),
        visual=report_data.get("visual"),
        structural=report_data.get("structural"),
        similarity=report_data.get("similarity"),
        tokens=report_data.get("tokens"),
        normalization=report_data.get("normalization"),
        robustness=report_data.get("robustness"),
        recovery_matrix=report_data.get("recovery_matrix"),
        parsers=report_data.get("parsers"),
        substitution_map=report_data.get("substitution_map"),
        viewer_matrix=report_data.get("viewer_compatibility_matrix", VIEWER_COMPATIBILITY_MATRIX),
        limitations=report_data.get("honest_limitations", HONEST_LIMITATIONS),
    )

    out_path.write_text(html, encoding="utf-8")
    return str(out_path)
