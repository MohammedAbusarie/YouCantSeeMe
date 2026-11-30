"""TrueType font modification and OOXML .odttf embedding for Layers D & E.

Font policy
-----------
There is no family allowlist gate any more. Any font file reachable by
:class:`~blindeyes.fonts.inspector.FontInspector` can be used as the base for a
variant font, including proprietary Windows faces (Times New Roman, Calibri,
Cambria, Arial, Segoe UI, ...).  Before a font is written out:

* ``OS/2.fsType`` is forced to ``0`` (installable embedding) so the face can be
  embedded and re-saved by any consumer;
* the vendor license / embedding-permission name records (nameID 13/14) are
  removed, so no downstream "embedding not permitted" notice travels with the
  document;
* the family identity can be either **rewritten** to a private alias
  (``ESNum_1``, ``ESCip_1``, ...) or **preserved**, in which case the binary
  keeps claiming ``Times New Roman`` / ``TimesNewRomanPSMT`` and the document's
  ``w:rFonts`` never change at all.

``ENFORCE_OPEN_LICENSE`` exists only as a debug switch for the legacy behaviour
and defaults to ``False``.
"""

from __future__ import annotations

import hashlib
import os
import re
import uuid
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables._g_l_y_f import Glyph
from lxml import etree

from .inspector import _decode_name_record

# ---------------------------------------------------------------------------
# Font policy
# ---------------------------------------------------------------------------

# Kept for reporting / UI metadata only.  Nothing is rejected because of it.
OPEN_LICENSED_FAMILIES: Set[str] = {
    "carlito",
    "caladea",
    "liberation sans",
    "liberation serif",
    "liberation mono",
    "liberation sans narrow",
    "dejavu sans",
    "dejavu serif",
    "dejavu sans mono",
    "noto sans",
    "noto serif",
    "noto sans mono",
    "roboto",
    "open sans",
    "lato",
    "inter",
    "source sans pro",
    "source sans 3",
    "source serif pro",
    "source serif 4",
    "source code pro",
    "ubuntu",
    "fira sans",
    "fira code",
    "ibm plex sans",
    "ibm plex serif",
    "ibm plex mono",
    "pt sans",
    "pt serif",
    "merriweather",
    "eb garamond",
    "linux libertine",
    "linux biolinum",
    "gentium",
    "gentium plus",
    "free sans",
    "freesans",
    "freeserif",
    "freemono",
}

# Vendor faces that may now be modified like any other font.
PROPRIETARY_FAMILIES: Set[str] = {
    "times new roman",
    "timesnewromanpsmt",
    "arial",
    "arial narrow",
    "arial black",
    "calibri",
    "calibri light",
    "cambria",
    "cambria math",
    "candara",
    "constantia",
    "corbel",
    "consolas",
    "courier new",
    "georgia",
    "segoe ui",
    "segoe ui light",
    "segoe ui semibold",
    "tahoma",
    "verdana",
    "trebuchet ms",
    "palatino linotype",
    "book antiqua",
    "franklin gothic book",
    "gill sans mt",
    "garamond",
    "century gothic",
    "wingdings",
    "symbol",
}

# Debug-only master switch.  When False (the default) every font family is
# accepted and no licensing decision is ever raised.
ENFORCE_OPEN_LICENSE: bool = False

# Strip nameID 13 (license description) / 14 (license URL) on save.
STRIP_LICENSE_NAME_RECORDS: bool = True


def font_family_candidates(font: TTFont) -> List[str]:
    """Return the family/typographic family/full-name candidates of ``font`` (lowercased)."""
    candidates: List[str] = []
    for nid in (16, 1, 4):
        val = _decode_name_record(font, nid)
        if val:
            candidates.append(val.strip().lower())
    return candidates


def is_open_licensed_family(font: TTFont) -> bool:
    """Best-effort provenance classification (True = open-licensed family)."""
    for cand in font_family_candidates(font):
        if cand in OPEN_LICENSED_FAMILIES:
            return True
        for allowed in OPEN_LICENSED_FAMILIES:
            if cand == allowed or cand.startswith(f"{allowed} "):
                return True
    for cand in font_family_candidates(font):
        if cand.startswith(("esnum_", "eslig_", "escip_", "esswp_", "esunc_")):
            return True
    return False


def font_provenance(font: TTFont, base_font_path: Optional[str] = None) -> Tuple[str, bool]:
    """Return ``(label, is_open_licensed)`` for logging/reporting. Never raises."""
    label = (font_family_candidates(font) or [os.path.basename(base_font_path or "font")])[0]
    return label, is_open_licensed_family(font)


def read_font_identity(font_path: str) -> Dict[str, str]:
    """Return ``{"family", "full", "ps"}`` name records of a font file (empty on failure)."""
    try:
        with TTFont(font_path, lazy=True) as font:
            return {
                "family": _decode_name_record(font, 1) or "",
                "full": _decode_name_record(font, 4) or "",
                "ps": _decode_name_record(font, 6) or "",
            }
    except Exception:
        return {"family": "", "full": "", "ps": ""}


def _assert_open_licensed_font(font: TTFont, base_font_path: str) -> None:
    """Legacy compatibility shim.

    The proprietary-font gate is disabled: this never blocks a build.  Setting
    ``ENFORCE_OPEN_LICENSE = True`` restores the old hard failure for auditing.
    """
    if not ENFORCE_OPEN_LICENSE:
        return
    if is_open_licensed_family(font):
        return
    label, _ = font_provenance(font, base_font_path)
    raise ValueError(
        f"Refusing to modify non-open-licensed font '{label}' while "
        "ENFORCE_OPEN_LICENSE is enabled."
    )


# ---------------------------------------------------------------------------
# Font surgery helpers
# ---------------------------------------------------------------------------

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
_FONT_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/font"
_ODTTF_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.obfuscatedFont"


def strip_embedding_restrictions(
    font: TTFont,
    drop_license_records: bool = STRIP_LICENSE_NAME_RECORDS,
) -> None:
    """Clear the embedding permission bits and vendor license name records."""
    if "OS/2" in font:
        font["OS/2"].fsType = 0
    if drop_license_records and "name" in font:
        name_table = font["name"]
        keep = [rec for rec in name_table.names if rec.nameID not in (13, 14)]
        if len(keep) != len(name_table.names):
            name_table.names = keep


def _set_pdf_identity(font: TTFont, ps_name: str, full_name: Optional[str] = None) -> None:
    """Set the PostScript / full names that PDF exporters and font inspectors print."""
    name_table = font["name"]
    ps_clean = re.sub(r"[^A-Za-z0-9_-]+", "", ps_name)[:63] or "TimesNewRomanPSMT"
    name_table.setName(ps_clean, 6, 3, 1, 0x0409)
    name_table.setName(ps_clean, 6, 1, 0, 0)
    if full_name:
        for platform, encoding, lang in ((3, 1, 0x0409), (1, 0, 0)):
            name_table.setName(full_name, 4, platform, encoding, lang)


def _set_installable_and_rename(
    font: TTFont,
    family_name: str,
    preserve_family_name: bool = False,
    ps_name: Optional[str] = None,
    full_name: Optional[str] = None,
) -> None:
    """Force installable embedding and set the (possibly aliased) font identity.

    ``preserve_family_name=True`` keeps nameID 1/2/4/16/17 exactly as shipped, so
    the embedded face still introduces itself as e.g. ``Times New Roman``.
    """
    strip_embedding_restrictions(font)

    if preserve_family_name:
        if ps_name:
            _set_pdf_identity(font, ps_name, full_name)
        return

    ps_clean = re.sub(r"[^A-Za-z0-9_-]+", "", ps_name or family_name)[:63] or "Blind EyesFont"
    subfamily = _decode_name_record(font, 2) or "Regular"
    full = full_name or (family_name if subfamily.lower() == "regular" else f"{family_name} {subfamily}")
    unique_id = f"Blind Eyes:{family_name}:{subfamily}"

    name_table = font["name"]
    updates = {
        1: family_name,
        2: subfamily,
        3: unique_id,
        4: full,
        6: ps_clean,
        16: family_name,
        17: subfamily,
    }
    for name_id, value in updates.items():
        # Windows Unicode BMP (English US)
        name_table.setName(value, name_id, 3, 1, 0x0409)
        # Macintosh Roman (English)
        name_table.setName(value, name_id, 1, 0, 0)


def _remap_unicode_cmaps(font: TTFont, true_to_stored: Dict[str, str]) -> int:
    """Remap all Unicode cmap subtables so ``ord(stored)`` resolves to ``orig_cmap[ord(true)]``.

    Returns the number of codepoints actually remapped.
    """
    if not true_to_stored:
        return 0
    orig_best = dict(font.getBestCmap() or {})
    cp_remap: Dict[int, str] = {}
    for true_ch, stored_ch in true_to_stored.items():
        if not true_ch or not stored_ch:
            continue
        true_cp = ord(true_ch)
        stored_cp = ord(stored_ch)
        if true_cp in orig_best:
            cp_remap[stored_cp] = orig_best[true_cp]

    changed = 0
    for table in font["cmap"].tables:
        if not table.isUnicode() or not hasattr(table, "cmap"):
            continue
        for stored_cp, gname in cp_remap.items():
            if table.format == 4 and stored_cp > 0xFFFF:
                continue
            if table.cmap.get(stored_cp) != gname:
                table.cmap[stored_cp] = gname
                changed += 1
    return changed


def _add_empty_glyph(font: TTFont, glyph_name: str) -> None:
    """Add an empty zero-width intermediate glyph to a TrueType or CFF font."""
    glyph_order = list(font.getGlyphOrder())
    if glyph_name in glyph_order:
        return
    glyph_order.append(glyph_name)
    font.setGlyphOrder(glyph_order)

    if "glyf" in font:
        font["glyf"][glyph_name] = Glyph()
    elif "CFF " in font:
        cff = font["CFF "].cff
        top_dict = cff.topDictIndex[0]
        cs = top_dict.CharStrings
        from fontTools.misc.psCharStrings import T2CharString

        empty_cs = T2CharString(bytecode=b"\x0e")  # endchar
        cs[glyph_name] = empty_cs

    if "hmtx" in font:
        font["hmtx"].metrics[glyph_name] = (0, 0)
    if "maxp" in font:
        font["maxp"].numGlyphs = len(glyph_order)


def _expand_langsys_features(gsub: "object", feature_tag: str) -> None:
    """Make sure every Latin/DFLT LangSys activates at least one ``feature_tag`` feature."""
    table = gsub.table
    feat_indices = [
        i for i, rec in enumerate(table.FeatureList.FeatureRecord) if rec.FeatureTag == feature_tag
    ]
    if not feat_indices:
        return
    if table.ScriptList is None:
        return
    for script_rec in table.ScriptList.ScriptRecord:
        if script_rec.ScriptTag not in ("DFLT", "latn"):
            continue
        lang_sys = script_rec.Script.DefaultLangSys
        if lang_sys is None:
            continue
        for feat_idx in feat_indices:
            if feat_idx not in lang_sys.FeatureIndex:
                lang_sys.FeatureIndex.append(feat_idx)
        lang_sys.FeatureIndex = sorted(set(lang_sys.FeatureIndex))


def _merge_gsub_tables(dst_gsub, src_gsub) -> None:
    """Merge ``src_gsub`` lookups/features into the font's existing ``dst_gsub`` table.

    feaLib normally *replaces* GSUB, which would silently drop a proprietary
    font's own ligature/contextual/CJK/Arabic features.  This keeps them.
    """
    dst = dst_gsub.table
    src = src_gsub.table
    if src is None or src.LookupList is None:
        return
    if dst.LookupList is None:
        dst.LookupList = src.LookupList
        dst.FeatureList = src.FeatureList
        if getattr(dst, "ScriptList", None) is None:
            dst.ScriptList = src.ScriptList
        for tag in ("rlig", "liga"):
            _expand_langsys_features(dst_gsub, tag)
        return

    offset = len(dst.LookupList.Lookup)
    dst.LookupList.Lookup.extend(src.LookupList.Lookup)

    existing = {rec.FeatureTag: rec for rec in dst.FeatureList.FeatureRecord}
    for rec in src.FeatureList.FeatureRecord:
        new_indices = [i + offset for i in (rec.Feature.LookupListIndex or [])]
        target = existing.get(rec.FeatureTag)
        if target is None:
            rec.Feature.LookupListIndex = new_indices
            dst.FeatureList.FeatureRecord.append(rec)
            existing[rec.FeatureTag] = rec
        else:
            for idx in new_indices:
                if idx not in target.Feature.LookupListIndex:
                    target.Feature.LookupListIndex.append(idx)

    for tag in ("rlig", "liga", "calt"):
        _expand_langsys_features(dst_gsub, tag)


def _apply_word_swap_gsub(font: TTFont, swaps: Sequence[Tuple[str, str]]) -> int:
    """Add GSUB collapse/expand rules to ``font``; returns the number of rules compiled."""
    cmap = font.getBestCmap() or {}
    deduped: Dict[str, str] = {}
    for item in swaps:
        if isinstance(item, tuple):
            orig_word, pois_word = item
        else:  # duck-typed WordSwapPair
            orig_word, pois_word = item.original, item.substituted
        if orig_word and pois_word and orig_word != pois_word:
            deduped[pois_word] = orig_word
    ordered_swaps = sorted(deduped.items(), key=lambda kv: len(kv[0]), reverse=True)

    lig_rules: List[str] = []
    single_in_rules: List[str] = []
    multi_out_rules: List[str] = []
    single_out_rules: List[str] = []

    for idx, (pois_word, orig_word) in enumerate(ordered_swaps):
        pois_glyphs = [cmap.get(ord(ch)) for ch in pois_word]
        orig_glyphs = [cmap.get(ord(ch)) for ch in orig_word]
        if any(g is None for g in pois_glyphs) or any(g is None for g in orig_glyphs):
            continue

        mid_glyph = f"es_swap_{idx}"
        _add_empty_glyph(font, mid_glyph)

        pois_seq = " ".join(pois_glyphs)  # type: ignore[arg-type]
        orig_seq = " ".join(orig_glyphs)  # type: ignore[arg-type]

        if len(pois_glyphs) == 1:
            single_in_rules.append(f"    sub {pois_seq} by {mid_glyph};")
        else:
            lig_rules.append(f"    sub {pois_seq} by {mid_glyph};")

        if len(orig_glyphs) == 1:
            single_out_rules.append(f"    sub {mid_glyph} by {orig_seq};")
        else:
            multi_out_rules.append(f"    sub {mid_glyph} by {orig_seq};")

    if not (lig_rules or single_in_rules):
        return 0

    fea_lines: List[str] = [
        "languagesystem DFLT dflt;",
        "languagesystem latn dflt;",
        "",
    ]
    lookup_names: List[str] = []
    if lig_rules:
        fea_lines.append("lookup es_collapse_lig {")
        fea_lines.extend(lig_rules)
        fea_lines.append("} es_collapse_lig;")
        fea_lines.append("")
        lookup_names.append("es_collapse_lig")
    if single_in_rules:
        fea_lines.append("lookup es_collapse_single {")
        fea_lines.extend(single_in_rules)
        fea_lines.append("} es_collapse_single;")
        fea_lines.append("")
        lookup_names.append("es_collapse_single")
    if multi_out_rules:
        fea_lines.append("lookup es_expand_multi {")
        fea_lines.extend(multi_out_rules)
        fea_lines.append("} es_expand_multi;")
        fea_lines.append("")
        lookup_names.append("es_expand_multi")
    if single_out_rules:
        fea_lines.append("lookup es_expand_single {")
        fea_lines.extend(single_out_rules)
        fea_lines.append("} es_expand_single;")
        fea_lines.append("")
        lookup_names.append("es_expand_single")

    # Required Ligatures are always applied by shaping engines; Standard
    # Ligatures are what Word's <w14:ligatures w14:val="standard"/> turns on.
    for feat_tag in ("rlig", "liga"):
        fea_lines.append(f"feature {feat_tag} {{")
        for lk in lookup_names:
            fea_lines.append(f"    lookup {lk};")
        fea_lines.append(f"}} {feat_tag};")
        fea_lines.append("")

    fea_code = "\n".join(fea_lines)

    had_gsub = "GSUB" in font
    original_gsub = font["GSUB"] if had_gsub else None
    if had_gsub:
        del font["GSUB"]

    addOpenTypeFeaturesFromString(font, fea_code, tables=["GSUB"])
    new_gsub = font["GSUB"]

    if original_gsub is not None:
        _merge_gsub_tables(original_gsub, new_gsub)
        font["GSUB"] = original_gsub
    return len(ordered_swaps)


# ---------------------------------------------------------------------------
# Public font builders
# ---------------------------------------------------------------------------


def build_composite_variant_font(
    base_font_path: str,
    family_name: str,
    out_ttf: str,
    digit_perm: Optional[Dict[str, str]] = None,
    char_map: Optional[Dict[str, str]] = None,
    swaps: Optional[Sequence[Tuple[str, str]]] = None,
    preserve_family_name: bool = False,
    ps_name: Optional[str] = None,
    full_name: Optional[str] = None,
) -> str:
    """Build a single variant font carrying every requested transform.

    ``digit_perm`` / ``char_map`` map ``true_char -> stored_char``; ``swaps`` is a
    sequence of ``(true_word, stored_word)`` pairs compiled into GSUB.  All three
    may be combined because E1 (digits) and E3/Layer D (letters) operate on
    disjoint character classes and E2 works at the glyph-sequence level.

    ``preserve_family_name=True`` keeps the base font's own family name (e.g.
    ``Times New Roman``) so document ``w:rFonts`` and ``fontTable.xml`` never
    change and PDF font inspectors still read ``TimesNewRomanPSMT``.
    """
    os.makedirs(os.path.dirname(os.path.abspath(out_ttf)), exist_ok=True)
    with TTFont(base_font_path) as font:
        _assert_open_licensed_font(font, base_font_path)

        combined: Dict[str, str] = {}
        if digit_perm:
            combined.update(digit_perm)
        if char_map:
            combined.update(char_map)
        cmap_changes = _remap_unicode_cmaps(font, combined)

        swap_count = 0
        if swaps:
            swap_count = _apply_word_swap_gsub(font, swaps)

        _set_installable_and_rename(
            font,
            family_name,
            preserve_family_name=preserve_family_name,
            ps_name=ps_name,
            full_name=full_name,
        )
        font.save(out_ttf)

    if not swap_count and not cmap_changes:
        raise ValueError(
            f"No usable transform could be built for '{family_name}' from {base_font_path}"
        )
    return out_ttf


def build_digit_variant_font(
    base_font_path: str,
    family_name: str,
    digit_perm: Dict[str, str],
    out_ttf: str,
    preserve_family_name: bool = False,
    ps_name: Optional[str] = None,
    full_name: Optional[str] = None,
) -> str:
    """Build a TTF whose cmap maps each stored digit to its true digit glyph.

    ``digit_perm`` maps ``true_digit -> stored_digit``. For example, if
    ``digit_perm['5'] == '8'``, then the stored character ``'8'`` renders as the
    glyph for ``'5'``, preserving exact digit metrics.
    """
    return build_composite_variant_font(
        base_font_path,
        family_name,
        out_ttf,
        digit_perm=digit_perm,
        preserve_family_name=preserve_family_name,
        ps_name=ps_name,
        full_name=full_name,
    )


def build_letter_cipher_font(
    base_font_path: str,
    family_name: str,
    char_map: Dict[str, str],
    out_ttf: str,
    preserve_family_name: bool = False,
    ps_name: Optional[str] = None,
    full_name: Optional[str] = None,
) -> str:
    """Build a TTF whose cmap maps stored cipher chars to true letter glyphs.

    ``char_map`` maps ``true_char -> stored_cipher_char``.
    """
    return build_composite_variant_font(
        base_font_path,
        family_name,
        out_ttf,
        char_map=char_map,
        preserve_family_name=preserve_family_name,
        ps_name=ps_name,
        full_name=full_name,
    )


def build_word_swap_font(
    base_font_path: str,
    family_name: str,
    swaps: Sequence[Tuple[str, str]],
    out_ttf: str,
    preserve_family_name: bool = False,
    ps_name: Optional[str] = None,
    full_name: Optional[str] = None,
) -> str:
    """Build a TTF with OpenType GSUB rules that render substituted words as true words.

    ``swaps`` is a sequence of ``(true_original_word, stored_substituted_word)``
    tuples.  When the stored ``substituted_word`` is shaped by HarfBuzz,
    DirectWrite, or CoreText, a ``LigatureSubst`` collapses the substituted glyph
    sequence into an intermediate glyph and a subsequent
    ``MultipleSubst``/``SingleSubst`` expands it into the exact glyph sequence of
    ``true_original_word``.  Any GSUB features the base font already ships are
    merged, never replaced.
    """
    return build_composite_variant_font(
        base_font_path,
        family_name,
        out_ttf,
        swaps=swaps,
        preserve_family_name=preserve_family_name,
        ps_name=ps_name,
        full_name=full_name,
    )


# ---------------------------------------------------------------------------
# OOXML .odttf packaging
# ---------------------------------------------------------------------------


def obfuscate_odttf(ttf_bytes: bytes, guid_str: str) -> bytes:
    """Obfuscate TrueType font bytes into OOXML .odttf format.

    Implements ECMA-376 Part 2 §14.2.1: XOR the first 32 bytes with the
    reversed 16-byte GUID twice (bytes 0..15 and 16..31).
    """
    clean = re.sub(r"[^0-9A-Fa-f]", "", guid_str)
    if len(clean) != 32:
        raise ValueError(f"Invalid GUID string for .odttf obfuscation: {guid_str!r}")
    if len(ttf_bytes) < 32:
        raise ValueError("Font payload is shorter than 32 bytes")
    key = bytes.fromhex(clean)[::-1]
    buf = bytearray(ttf_bytes)
    for i in range(32):
        buf[i] ^= key[i % 16]
    return bytes(buf)


def _next_rid(rels_root: etree._Element) -> str:
    existing = set()
    for rel in rels_root.findall(f"{{{_REL_NS}}}Relationship"):
        rid = rel.get("Id")
        if rid:
            existing.add(rid)
    n = 1
    while f"rId{n}" in existing:
        n += 1
    return f"rId{n}"


def embed_font_in_docx_parts(
    zip_files: Dict[str, bytes],
    font_family: str,
    ttf_bytes: bytes,
    bold: bool = False,
    italic: bool = False,
) -> None:
    """Embed a TrueType font into in-memory OOXML zip parts as an obfuscated .odttf.

    Updates ``word/fonts/font_<id>.odttf``, ``word/fontTable.xml``,
    ``word/_rels/fontTable.xml.rels``, ``[Content_Types].xml``, and ``word/settings.xml``.
    """
    style_tag = (
        "embedBoldItalic"
        if (bold and italic)
        else "embedBold"
        if bold
        else "embedItalic"
        if italic
        else "embedRegular"
    )

    # Deterministic GUID and filename derived from (font_family, bold, italic)
    font_uuid = uuid.uuid5(uuid.NAMESPACE_DNS, f"blindeyes.font.{font_family}.{style_tag}")
    guid_str = "{" + str(font_uuid).upper() + "}"
    short_id = hashlib.sha256(f"{font_family}:{style_tag}".encode("utf-8")).hexdigest()[:10]
    odttf_rel_target = f"fonts/font_{short_id}.odttf"
    odttf_zip_path = f"word/{odttf_rel_target}"

    zip_files[odttf_zip_path] = obfuscate_odttf(ttf_bytes, guid_str)

    # 1. Update word/_rels/fontTable.xml.rels
    rels_path = "word/_rels/fontTable.xml.rels"
    if rels_path in zip_files:
        rels_root = etree.fromstring(zip_files[rels_path])
    else:
        rels_root = etree.Element(f"{{{_REL_NS}}}Relationships", nsmap={None: _REL_NS})

    rid: str = ""
    for rel in rels_root.findall(f"{{{_REL_NS}}}Relationship"):
        if rel.get("Target") == odttf_rel_target:
            rid = rel.get("Id") or ""
            break
    if not rid:
        rid = _next_rid(rels_root)
        etree.SubElement(
            rels_root,
            f"{{{_REL_NS}}}Relationship",
            Id=rid,
            Type=_FONT_REL_TYPE,
            Target=odttf_rel_target,
        )
    zip_files[rels_path] = etree.tostring(
        rels_root, xml_declaration=True, encoding="UTF-8", standalone=True
    )

    # 2. Update word/fontTable.xml
    ft_path = "word/fontTable.xml"
    if ft_path in zip_files:
        ft_root = etree.fromstring(zip_files[ft_path])
    else:
        ft_root = etree.Element(
            f"{{{_W_NS}}}fonts", nsmap={"w": _W_NS, "r": _R_NS}
        )

    font_el = None
    for el in ft_root.findall(f"{{{_W_NS}}}font"):
        if el.get(f"{{{_W_NS}}}name") == font_family:
            font_el = el
            break
    if font_el is None:
        font_el = etree.SubElement(
            ft_root, f"{{{_W_NS}}}font", {f"{{{_W_NS}}}name": font_family}
        )
        etree.SubElement(font_el, f"{{{_W_NS}}}charset", {f"{{{_W_NS}}}val": "00"})
        etree.SubElement(font_el, f"{{{_W_NS}}}family", {f"{{{_W_NS}}}val": "auto"})
        etree.SubElement(font_el, f"{{{_W_NS}}}pitch", {f"{{{_W_NS}}}val": "variable"})

    emb_el = font_el.find(f"{{{_W_NS}}}{style_tag}")
    if emb_el is None:
        emb_el = etree.SubElement(font_el, f"{{{_W_NS}}}{style_tag}")
    emb_el.set(f"{{{_R_NS}}}id", rid)
    emb_el.set(f"{{{_W_NS}}}fontKey", guid_str)

    zip_files[ft_path] = etree.tostring(
        ft_root, xml_declaration=True, encoding="UTF-8", standalone=True
    )

    # 3. Update [Content_Types].xml
    ct_path = "[Content_Types].xml"
    if ct_path in zip_files:
        ct_root = etree.fromstring(zip_files[ct_path])
        has_odttf = any(
            el.get("Extension", "").lower() == "odttf"
            for el in ct_root.findall(f"{{{_CT_NS}}}Default")
        )
        if not has_odttf:
            etree.SubElement(
                ct_root,
                f"{{{_CT_NS}}}Default",
                Extension="odttf",
                ContentType=_ODTTF_CONTENT_TYPE,
            )
        zip_files[ct_path] = etree.tostring(
            ct_root, xml_declaration=True, encoding="UTF-8", standalone=True
        )

    # 4. Enable w:embedTrueTypeFonts in word/settings.xml
    settings_path = "word/settings.xml"
    if settings_path in zip_files:
        settings_root = etree.fromstring(zip_files[settings_path])
    else:
        settings_root = etree.Element(f"{{{_W_NS}}}settings", nsmap={"w": _W_NS})

    if settings_root.find(f"{{{_W_NS}}}embedTrueTypeFonts") is None:
        etree.SubElement(settings_root, f"{{{_W_NS}}}embedTrueTypeFonts")
    # Do not let the consumer silently drop our embedded faces.
    if settings_root.find(f"{{{_W_NS}}}saveSubsetFonts") is not None:
        for el in settings_root.findall(f"{{{_W_NS}}}saveSubsetFonts"):
            el.set(f"{{{_W_NS}}}val", "0")

    zip_files[settings_path] = etree.tostring(
        settings_root, xml_declaration=True, encoding="UTF-8", standalone=True
    )
