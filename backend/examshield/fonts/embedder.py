"""Open-licensed TrueType font modification and OOXML .odttf embedding for Layers D & E."""

from __future__ import annotations

import hashlib
import os
import re
import uuid
from typing import Dict, List, Sequence, Set, Tuple

from fontTools.feaLib.builder import addOpenTypeFeaturesFromString
from fontTools.ttLib import TTFont
from fontTools.ttLib.tables._g_l_y_f import Glyph
from lxml import etree

from .inspector import _decode_name_record

# Allowlist of open-licensed font families (OFL / Apache / GPL+FE / Bitstream Vera).
# ExamShield NEVER modifies proprietary fonts (Calibri, Cambria, Times New Roman, Arial, etc.).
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

_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
_CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"
_FONT_REL_TYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/font"
_ODTTF_CONTENT_TYPE = "application/vnd.openxmlformats-officedocument.obfuscatedFont"


def _assert_open_licensed_font(font: TTFont, base_font_path: str) -> None:
    """Raise ValueError if ``font`` is not from an allowlisted open-licensed family."""
    candidates: List[str] = []
    for nid in (16, 1, 4):
        val = _decode_name_record(font, nid)
        if val:
            candidates.append(val.strip().lower())

    for cand in candidates:
        if cand in OPEN_LICENSED_FAMILIES:
            return
        for allowed in OPEN_LICENSED_FAMILIES:
            if cand == allowed or cand.startswith(f"{allowed} "):
                return

    # Also allow already-generated ExamShield open fonts (ESNum_, ESLig_, ESCip_)
    for cand in candidates:
        if cand.startswith(("esnum_", "eslig_", "escip_")):
            return

    raise ValueError(
        f"Refusing to modify non-open-licensed font '{candidates[0] if candidates else base_font_path}'. "
        "Only open-licensed fonts (Carlito, Caladea, Liberation, DejaVu, Noto, etc.) may be modified."
    )


def _set_installable_and_rename(font: TTFont, family_name: str) -> None:
    """Set ``OS/2.fsType = 0`` (installable embedding) and rename the font family."""
    if "OS/2" in font:
        font["OS/2"].fsType = 0

    ps_name = re.sub(r"[^A-Za-z0-9_-]+", "", family_name)[:63] or "ExamShieldFont"
    subfamily = _decode_name_record(font, 2) or "Regular"
    full_name = family_name if subfamily.lower() == "regular" else f"{family_name} {subfamily}"
    unique_id = f"ExamShield:{family_name}:{subfamily}"

    name_table = font["name"]
    updates = {
        1: family_name,
        2: subfamily,
        3: unique_id,
        4: full_name,
        6: ps_name,
        16: family_name,
        17: subfamily,
    }
    for name_id, value in updates.items():
        # Windows Unicode BMP (English US)
        name_table.setName(value, name_id, 3, 1, 0x0409)
        # Macintosh Roman (English)
        name_table.setName(value, name_id, 1, 0, 0)


def _remap_unicode_cmaps(font: TTFont, true_to_stored: Dict[str, str]) -> None:
    """Remap all Unicode cmap subtables so ``ord(stored)`` resolves to ``orig_cmap[ord(true)]``."""
    orig_best = dict(font.getBestCmap() or {})
    cp_remap: Dict[int, str] = {}
    for true_ch, stored_ch in true_to_stored.items():
        true_cp = ord(true_ch)
        stored_cp = ord(stored_ch)
        if true_cp in orig_best:
            cp_remap[stored_cp] = orig_best[true_cp]

    for table in font["cmap"].tables:
        if not table.isUnicode() or not hasattr(table, "cmap"):
            continue
        for stored_cp, gname in cp_remap.items():
            if table.format == 4 and stored_cp > 0xFFFF:
                continue
            table.cmap[stored_cp] = gname


def build_digit_poison_font(
    base_font_path: str,
    family_name: str,
    digit_perm: Dict[str, str],
    out_ttf: str,
) -> str:
    """Build an open-licensed TTF whose cmap maps each stored digit to its true digit glyph.

    ``digit_perm`` maps ``true_digit -> stored_digit``. For example, if
    ``digit_perm['5'] == '8'``, then the stored character ``'8'`` renders as the
    glyph for ``'5'``, preserving exact digit metrics.
    """
    os.makedirs(os.path.dirname(os.path.abspath(out_ttf)), exist_ok=True)
    with TTFont(base_font_path) as font:
        _assert_open_licensed_font(font, base_font_path)
        _remap_unicode_cmaps(font, digit_perm)
        _set_installable_and_rename(font, family_name)
        font.save(out_ttf)
    return out_ttf


def build_letter_cipher_font(
    base_font_path: str,
    family_name: str,
    char_map: Dict[str, str],
    out_ttf: str,
) -> str:
    """Build an open-licensed TTF whose cmap maps stored cipher chars to true letter glyphs.

    ``char_map`` maps ``true_char -> stored_cipher_char``.
    """
    os.makedirs(os.path.dirname(os.path.abspath(out_ttf)), exist_ok=True)
    with TTFont(base_font_path) as font:
        _assert_open_licensed_font(font, base_font_path)
        _remap_unicode_cmaps(font, char_map)
        _set_installable_and_rename(font, family_name)
        font.save(out_ttf)
    return out_ttf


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


def build_word_swap_font(
    base_font_path: str,
    family_name: str,
    swaps: Sequence[Tuple[str, str]],
    out_ttf: str,
) -> str:
    """Build an open-licensed TTF with OpenType GSUB rules that render poisoned words as true words.

    ``swaps`` is a sequence of ``(true_original_word, stored_poisoned_word)`` tuples.
    When the stored ``poisoned_word`` is shaped by HarfBuzz, DirectWrite, or CoreText,
    a ``LigatureSubst`` collapses the poisoned glyph sequence into an intermediate glyph
    and a subsequent ``MultipleSubst``/``SingleSubst`` expands it into the exact glyph
    sequence of ``true_original_word``.
    """
    os.makedirs(os.path.dirname(os.path.abspath(out_ttf)), exist_ok=True)
    with TTFont(base_font_path) as font:
        _assert_open_licensed_font(font, base_font_path)
        cmap = font.getBestCmap() or {}

        # Sort longest poisoned word first so longer matches take precedence in GSUB
        deduped: Dict[str, str] = {}
        for item in swaps:
            if isinstance(item, tuple):
                orig_word, pois_word = item
            else:
                orig_word, pois_word = item.original, item.poisoned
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

        if lig_rules or single_in_rules:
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

            # Register under rlig (Required Ligatures) and liga (Standard Ligatures)
            for feat_tag in ("rlig", "liga"):
                fea_lines.append(f"feature {feat_tag} {{")
                for lk in lookup_names:
                    fea_lines.append(f"    lookup {lk};")
                fea_lines.append(f"}} {feat_tag};")
                fea_lines.append("")

            fea_code = "\n".join(fea_lines)
            addOpenTypeFeaturesFromString(font, fea_code, tables=["GSUB"])

        _set_installable_and_rename(font, family_name)
        font.save(out_ttf)
    return out_ttf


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
    font_uuid = uuid.uuid5(uuid.NAMESPACE_DNS, f"examshield.font.{font_family}.{style_tag}")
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

    zip_files[settings_path] = etree.tostring(
        settings_root, xml_declaration=True, encoding="UTF-8", standalone=True
    )
