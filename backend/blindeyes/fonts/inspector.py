"""Font discovery, OOXML embedded font extraction, and glyph/table verification."""

from __future__ import annotations

import os
import re
import zipfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from fontTools.pens.recordingPen import DecomposingRecordingPen
from fontTools.ttLib import TTCollection, TTFont
from lxml import etree

from .confusables import (
    CONFUSABLE_CANDIDATES,
    VISUAL_EXACT_CONFUSABLE_CANDIDATES,
    VARIATION_SELECTORS_BMP,
    VARIATION_SELECTORS_SUPP,
    is_variation_selector,
)

# XML namespaces used in word/fontTable.xml and .rels
_W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"

_FONT_EXTENSIONS = {".ttf", ".otf", ".ttc"}
_DEFAULT_LIGATURES: Set[str] = {"fi", "fl", "ff", "ffi", "ffl"}

# Process-wide cache of parsed font file metadata: path -> list of (family_lower, bold, italic, font_index)
_FILE_META_CACHE: Dict[str, List[Tuple[str, bool, bool, int]]] = {}


def _deobfuscate_odttf_bytes(data: bytes, guid_str: str) -> bytes:
    """De-obfuscate (or obfuscate) OOXML .odttf font bytes using the 16-byte reversed GUID XOR."""
    clean = re.sub(r"[^0-9A-Fa-f]", "", guid_str)
    if len(clean) != 32 or len(data) < 32:
        return data
    key = bytes.fromhex(clean)[::-1]
    buf = bytearray(data)
    for i in range(32):
        buf[i] ^= key[i % 16]
    return bytes(buf)


def _decode_name_record(font: TTFont, name_id: int) -> Optional[str]:
    """Read a preferred English/Unicode string from the OpenType ``name`` table."""
    if "name" not in font:
        return None
    name_table = font["name"]
    # Prefer Windows Unicode BMP (3, 1, 0x0409), then any Windows Unicode, then Mac Roman
    for platform_id, enc_id, lang_id in ((3, 1, 0x0409), (3, 10, 0x0409), (0, 3, 0), (1, 0, 0)):
        rec = name_table.getName(name_id, platform_id, enc_id, lang_id)
        if rec is not None:
            try:
                text = rec.toUnicode().strip()
                if text:
                    return text
            except Exception:
                continue
    for rec in name_table.names:
        if rec.nameID == name_id:
            try:
                text = rec.toUnicode().strip()
                if text:
                    return text
            except Exception:
                continue
    return None


def _extract_font_face_meta(font: TTFont) -> Tuple[List[str], bool, bool]:
    """Extract (family_names_lower, bold, italic) from an open TTFont."""
    families: List[str] = []
    for nid in (16, 1):
        val = _decode_name_record(font, nid)
        if val:
            low = val.lower()
            if low not in families:
                families.append(low)

    bold = False
    italic = False
    if "OS/2" in font:
        fs_sel = getattr(font["OS/2"], "fsSelection", 0)
        italic = bool(fs_sel & 0x0001)
        bold = bool(fs_sel & 0x0020)
    elif "head" in font:
        mac_style = getattr(font["head"], "macStyle", 0)
        bold = bool(mac_style & 0x0001)
        italic = bool(mac_style & 0x0002)

    subfamily = (_decode_name_record(font, 17) or _decode_name_record(font, 2) or "").lower()
    if "bold" in subfamily:
        bold = True
    if "italic" in subfamily or "oblique" in subfamily:
        italic = True

    return families, bold, italic


def _inspect_font_file_meta(path: str) -> List[Tuple[str, bool, bool, int]]:
    """Return list of (family_lower, bold, italic, font_index) entries for a font file."""
    if path in _FILE_META_CACHE:
        return _FILE_META_CACHE[path]

    entries: List[Tuple[str, bool, bool, int]] = []
    ext = os.path.splitext(path)[1].lower()
    try:
        if ext == ".ttc":
            ttc = TTCollection(path, lazy=True)
            try:
                for idx, font in enumerate(ttc.fonts):
                    fams, bold, italic = _extract_font_face_meta(font)
                    for fam in fams:
                        entries.append((fam, bold, italic, idx))
            finally:
                ttc.close()
        else:
            with TTFont(path, lazy=True) as font:
                fams, bold, italic = _extract_font_face_meta(font)
                for fam in fams:
                    entries.append((fam, bold, italic, 0))
    except Exception:
        entries = []

    _FILE_META_CACHE[path] = entries
    return entries


def _outlines_match(
    ops_a: Sequence[Tuple[str, Tuple[Any, ...]]],
    ops_b: Sequence[Tuple[str, Tuple[Any, ...]]],
    tol: float = 1.0,
) -> bool:
    """Compare two RecordingPen command sequences with coordinate tolerance ``tol``."""
    if len(ops_a) != len(ops_b):
        return False
    for (op_a, args_a), (op_b, args_b) in zip(ops_a, ops_b):
        if op_a != op_b or len(args_a) != len(args_b):
            return False
        for pt_a, pt_b in zip(args_a, args_b):
            if isinstance(pt_a, tuple) and isinstance(pt_b, tuple):
                if len(pt_a) != len(pt_b):
                    return False
                for ca, cb in zip(pt_a, pt_b):
                    if abs(float(ca) - float(cb)) > tol:
                        return False
            elif pt_a != pt_b:
                return False
    return True


def _is_ascii_letter(ch: str) -> bool:
    return len(ch) == 1 and (("A" <= ch <= "Z") or ("a" <= ch <= "z"))


class FontInspector:
    """Discovers system/embedded fonts and verifies homoglyphs, ignorables, ligatures, and kerning."""

    def __init__(self, extra_font_dirs: Optional[Sequence[str]] = None) -> None:
        self._font_dirs: List[str] = []
        self._index: Dict[Tuple[str, bool, bool], Tuple[str, int]] = {}
        self._families: Set[str] = set()

        # Per-font verification caches keyed by (font_path, font_index, ...)
        self._homoglyph_cache: Dict[Tuple[str, int, bool], Dict[str, str]] = {}
        self._ignorable_cache: Dict[Tuple[str, int, bool], List[str]] = {}
        self._zw_cache: Dict[Tuple[str, int], List[str]] = {}
        self._ligature_cache: Dict[Tuple[str, int], Set[str]] = {}
        self._kerning_cache: Dict[Tuple[str, int], Set[Tuple[str, str]]] = {}

        default_dirs = [
            r"C:\Windows\Fonts",
            str(Path.home() / "AppData" / "Local" / "Microsoft" / "Windows" / "Fonts"),
            "/usr/share/fonts",
            "/usr/local/share/fonts",
            str(Path.home() / ".fonts"),
            str(Path.home() / ".local" / "share" / "fonts"),
        ]
        for d in default_dirs:
            if d and os.path.isdir(d):
                self._font_dirs.append(d)

        if extra_font_dirs:
            for d in extra_font_dirs:
                if d and os.path.isdir(d) and d not in self._font_dirs:
                    self._font_dirs.append(d)

        self._scan_dirs(self._font_dirs)

    def _scan_dirs(self, dirs: Sequence[str], override: bool = False) -> None:
        for base in dirs:
            for root, _subdirs, files in os.walk(base):
                for fname in files:
                    if os.path.splitext(fname)[1].lower() not in _FONT_EXTENSIONS:
                        continue
                    fpath = os.path.join(root, fname)
                    self.register_font_file(fpath, override=override)

    def register_font_file(self, font_path: str, override: bool = False) -> None:
        """Index a single font file (.ttf, .otf, .ttc) into the inspector."""
        for fam, bold, italic, idx in _inspect_font_file_meta(font_path):
            key = (fam, bold, italic)
            self._families.add(fam)
            if override or key not in self._index:
                self._index[key] = (font_path, idx)

    def add_font_dir(self, dir_path: str, override: bool = True) -> None:
        """Scan an additional directory and index its fonts."""
        if os.path.isdir(dir_path):
            if dir_path not in self._font_dirs:
                self._font_dirs.append(dir_path)
            self._scan_dirs([dir_path], override=override)

    def extract_embedded_fonts(self, docx_path: str, dest_dir: str) -> List[str]:
        """Extract embedded fonts from ``word/fonts/*`` in a .docx, de-obfuscating .odttf files.

        Extracted fonts are automatically registered into this ``FontInspector`` with
        higher priority than system fonts so verification reflects the document's exact glyphs.
        """
        os.makedirs(dest_dir, exist_ok=True)
        extracted: List[str] = []

        with zipfile.ZipFile(docx_path, "r") as zf:
            names = set(zf.namelist())
            rels_map: Dict[str, str] = {}

            rels_path = "word/_rels/fontTable.xml.rels"
            if rels_path in names:
                rels_root = etree.fromstring(zf.read(rels_path))
                for rel in rels_root.findall(f"{{{_REL_NS}}}Relationship"):
                    rid = rel.get("Id")
                    target = rel.get("Target")
                    if rid and target:
                        norm = target.lstrip("/")
                        if not norm.startswith("word/"):
                            norm = f"word/{norm}"
                        rels_map[rid] = norm

            handled_zip_entries: Set[str] = set()
            font_table_path = "word/fontTable.xml"
            if font_table_path in names:
                ft_root = etree.fromstring(zf.read(font_table_path))
                embed_tags = ("embedRegular", "embedBold", "embedItalic", "embedBoldItalic")
                for font_el in ft_root.findall(f"{{{_W_NS}}}font"):
                    font_name = font_el.get(f"{{{_W_NS}}}name") or "embedded"
                    safe_name = re.sub(r"[^A-Za-z0-9._-]+", "_", font_name)
                    for tag in embed_tags:
                        emb = font_el.find(f"{{{_W_NS}}}{tag}")
                        if emb is None:
                            continue
                        rid = emb.get(f"{{{_R_NS}}}id")
                        font_key = emb.get(f"{{{_W_NS}}}fontKey")
                        if not rid or rid not in rels_map:
                            continue
                        target = rels_map[rid]
                        if target not in names:
                            continue
                        raw = zf.read(target)
                        handled_zip_entries.add(target)
                        if font_key and (target.lower().endswith(".odttf") or True):
                            raw = _deobfuscate_odttf_bytes(raw, font_key)
                        out_name = f"{safe_name}_{tag}.ttf"
                        out_path = os.path.join(dest_dir, out_name)
                        with open(out_path, "wb") as f:
                            f.write(raw)
                        self.register_font_file(out_path, override=True)
                        extracted.append(out_path)

            # Also extract any plain .ttf/.otf files under word/fonts/ not referenced above
            for entry in names:
                if entry in handled_zip_entries:
                    continue
                if entry.startswith("word/fonts/") and os.path.splitext(entry)[1].lower() in _FONT_EXTENSIONS:
                    out_path = os.path.join(dest_dir, os.path.basename(entry))
                    with open(out_path, "wb") as f:
                        f.write(zf.read(entry))
                    self.register_font_file(out_path, override=True)
                    extracted.append(out_path)

        return extracted

    def is_font_available(self, family: str) -> bool:
        """Return True if ``family`` is found in the indexed system or embedded fonts."""
        return family.strip().lower() in self._families

    def resolve_font(
        self, family: str, bold: bool = False, italic: bool = False
    ) -> Optional[Tuple[str, int]]:
        """Resolve ``(family, bold, italic)`` to ``(font_path, font_index)`` with graceful fallback."""
        fam = family.strip().lower()
        if not fam:
            return None
        for key in (
            (fam, bold, italic),
            (fam, bold, False),
            (fam, False, italic),
            (fam, False, False),
        ):
            if key in self._index:
                return self._index[key]
        return None

    def get_font_path(
        self, family: str, bold: bool = False, italic: bool = False
    ) -> Optional[str]:
        """Return the file path for ``family`` (or None if unavailable)."""
        res = self.resolve_font(family, bold=bold, italic=italic)
        return res[0] if res else None

    find_font_path = get_font_path

    def get_verified_homoglyphs(
        self, family: str, bold: bool = False, italic: bool = False, strict: bool = False
    ) -> Dict[str, str]:
        """Return ``{latin_char: confusable_char}`` verified for identical outline and advance width.

        When ``strict=True``, restricts candidates to ``VISUAL_EXACT_CONFUSABLE_CANDIDATES``
        (core Cyrillic/Greek only) and requires exact 0-unit advance-width and LSB match.
        If the font cannot be resolved, returns ``{}``.
        """
        resolved = self.resolve_font(family, bold=bold, italic=italic)
        if resolved is None:
            return {}
        cache_key = (resolved[0], resolved[1], strict)
        if cache_key in self._homoglyph_cache:
            return dict(self._homoglyph_cache[cache_key])

        path, font_index = resolved
        candidate_map = VISUAL_EXACT_CONFUSABLE_CANDIDATES if strict else CONFUSABLE_CANDIDATES
        metric_tol = 0 if strict else 1
        outline_tol = 0.5 if strict else 1.0
        verified: Dict[str, str] = {}
        try:
            with TTFont(path, fontNumber=font_index) as font:
                cmap = font.getBestCmap() or {}
                hmtx = font["hmtx"].metrics
                glyph_set = font.getGlyphSet()

                for latin_ch, candidates in candidate_map.items():
                    latin_cp = ord(latin_ch)
                    if latin_cp not in cmap:
                        continue
                    latin_gname = cmap[latin_cp]
                    if latin_gname not in hmtx or latin_gname not in glyph_set:
                        continue
                    latin_aw, latin_lsb = hmtx[latin_gname]

                    latin_pen = DecomposingRecordingPen(glyph_set)
                    try:
                        glyph_set[latin_gname].draw(latin_pen)
                    except Exception:
                        continue

                    for cand in candidates:
                        cand_cp = ord(cand)
                        if cand_cp not in cmap:
                            continue
                        cand_gname = cmap[cand_cp]
                        if cand_gname == latin_gname:
                            verified[latin_ch] = cand
                            break
                        if cand_gname not in hmtx or cand_gname not in glyph_set:
                            continue
                        cand_aw, cand_lsb = hmtx[cand_gname]
                        if abs(cand_aw - latin_aw) > metric_tol or abs(cand_lsb - latin_lsb) > metric_tol:
                            continue

                        cand_pen = DecomposingRecordingPen(glyph_set)
                        try:
                            glyph_set[cand_gname].draw(cand_pen)
                        except Exception:
                            continue

                        if _outlines_match(latin_pen.value, cand_pen.value, tol=outline_tol):
                            verified[latin_ch] = cand
                            break
        except Exception:
            verified = {}

        self._homoglyph_cache[cache_key] = verified
        return dict(verified)

    def get_verified_ignorables(
        self,
        family: str,
        bold: bool = False,
        italic: bool = False,
        include_supplemental: bool = False,
    ) -> List[str]:
        """Return variation selectors verified safe (invisible, zero advance width) in ``family``."""
        resolved = self.resolve_font(family, bold=bold, italic=italic)
        if resolved is None:
            return []
        cache_key = (resolved[0], resolved[1], include_supplemental)
        if cache_key in self._ignorable_cache:
            return list(self._ignorable_cache[cache_key])

        path, font_index = resolved
        candidates = list(VARIATION_SELECTORS_BMP)
        if include_supplemental:
            candidates.extend(VARIATION_SELECTORS_SUPP)

        safe: List[str] = []
        try:
            with TTFont(path, fontNumber=font_index) as font:
                cmap = font.getBestCmap() or {}
                hmtx = font["hmtx"].metrics
                glyph_set = font.getGlyphSet()

                # Check format-14 UVS subtables for any selector that alters ASCII Latin letters
                ascii_uvs_selectors: Set[int] = set()
                if "cmap" in font:
                    for table in font["cmap"].tables:
                        if getattr(table, "format", None) == 14 and hasattr(table, "uvsDict"):
                            for sel_cp, pairs in table.uvsDict.items():
                                for base_cp, _gname in pairs:
                                    if (0x41 <= base_cp <= 0x5A) or (0x61 <= base_cp <= 0x7A):
                                        ascii_uvs_selectors.add(sel_cp)
                                        break

                # Prefer U+200E (LRM) when present in cmap with 0 advance width and empty outline:
                # renders with SSIM=1.000 in LibreOffice and >=0.9996 in Word while bloating BPE tokens.
                if 0x200E in cmap:
                    g_lrm = cmap[0x200E]
                    if g_lrm != ".notdef" and g_lrm in hmtx and hmtx[g_lrm][0] == 0:
                        safe.append("\u200E")

                # Only fall back to unmapped variation selectors if U+200E is absent from cmap,
                # because unmapped U+FE00..U+FE0D can cause subtle kerning/fallback shifts in Word/LO.
                if not safe:
                    for ch in candidates:
                        if not is_variation_selector(ch):
                            continue
                        cp = ord(ch)
                        if cp in (0xFE0E, 0xFE0F):
                            continue
                        if cp in ascii_uvs_selectors:
                            continue
                        if cp in cmap:
                            gname = cmap[cp]
                            if gname == ".notdef":
                                continue
                            if gname not in hmtx:
                                continue
                            aw, _lsb = hmtx[gname]
                            if aw != 0:
                                continue
                            if gname in glyph_set:
                                pen = DecomposingRecordingPen(glyph_set)
                                try:
                                    glyph_set[gname].draw(pen)
                                except Exception:
                                    continue
                                if len(pen.value) > 0:
                                    continue
                            safe.append(ch)
                        else:
                            safe.append(ch)
        except Exception:
            safe = []

        self._ignorable_cache[cache_key] = safe
        return list(safe)

    def get_verified_zero_width(
        self,
        family: str,
        bold: bool = False,
        italic: bool = False,
    ) -> List[str]:
        """Return safe non-breaking zero-width chars verified to exist with width=0 in ``family``.

        Prevents Word DirectWrite font-fallback/tofu shifts when U+2060 or U+FEFF is absent from a font's cmap.
        """
        resolved = self.resolve_font(family, bold=bold, italic=italic)
        if resolved is None:
            return []
        if resolved in self._zw_cache:
            return list(self._zw_cache[resolved])
        path, font_index = resolved
        verified: List[str] = []
        try:
            with TTFont(path, fontNumber=font_index) as font:
                cmap = font.getBestCmap() or {}
                hmtx = font["hmtx"].metrics
                glyph_set = font.getGlyphSet()
                # Prefer U+200E (LRM) when present in cmap with width=0:
                # U+2060 can cause sub-pixel kerning/wrap shifts in LibreOffice on dense Times New Roman tables,
                # whereas U+200E renders with SSIM=1.000 in LibreOffice and >=0.9996 in Word.
                if 0x200E in cmap:
                    g_lrm = cmap[0x200E]
                    if g_lrm != ".notdef" and g_lrm in hmtx and hmtx[g_lrm][0] == 0:
                        verified.append("\u200E")
                if not verified:
                    for ch in ("\u2060", "\uFEFF"):
                        cp = ord(ch)
                        if cp not in cmap:
                            continue
                        gname = cmap[cp]
                        if gname == ".notdef" or gname not in hmtx:
                            continue
                        if hmtx[gname][0] != 0:
                            continue
                        if gname in glyph_set:
                            pen = DecomposingRecordingPen(glyph_set)
                            try:
                                glyph_set[gname].draw(pen)
                            except Exception:
                                continue
                            if len(pen.value) > 0:
                                continue
                        verified.append(ch)
        except Exception:
            verified = []
        self._zw_cache[resolved] = verified
        return list(verified)

    def get_ligature_pairs(
        self, family: str, bold: bool = False, italic: bool = False
    ) -> Set[str]:
        """Return 2-3 char ASCII Latin ligature sequences from GSUB ``liga``/``clig`` plus defaults."""
        result = set(_DEFAULT_LIGATURES)
        resolved = self.resolve_font(family, bold=bold, italic=italic)
        if resolved is None:
            return result
        if resolved in self._ligature_cache:
            return set(self._ligature_cache[resolved])

        path, font_index = resolved
        try:
            with TTFont(path, fontNumber=font_index) as font:
                cmap = font.getBestCmap() or {}
                rev_cmap: Dict[str, str] = {}
                for cp, gname in cmap.items():
                    ch = chr(cp)
                    if _is_ascii_letter(ch) and gname not in rev_cmap:
                        rev_cmap[gname] = ch

                if "GSUB" in font and font["GSUB"].table is not None:
                    gsub = font["GSUB"].table
                    lookup_indices: Set[int] = set()
                    if gsub.FeatureList and gsub.FeatureList.FeatureRecord:
                        for feat_rec in gsub.FeatureList.FeatureRecord:
                            if feat_rec.FeatureTag in ("liga", "clig"):
                                lookup_indices.update(feat_rec.Feature.LookupListIndex)

                    if gsub.LookupList and gsub.LookupList.Lookup:
                        for idx in lookup_indices:
                            if idx >= len(gsub.LookupList.Lookup):
                                continue
                            lookup = gsub.LookupList.Lookup[idx]
                            for st in lookup.SubTable:
                                actual = st.ExtSubTable if lookup.LookupType == 7 else st
                                if getattr(actual, "LookupType", lookup.LookupType) != 4 and not hasattr(
                                    actual, "ligatures"
                                ):
                                    continue
                                lig_map = getattr(actual, "ligatures", None)
                                if not lig_map:
                                    continue
                                for first_g, ligs in lig_map.items():
                                    first_ch = rev_cmap.get(first_g)
                                    if not first_ch:
                                        continue
                                    for lig in ligs:
                                        comps = lig.Component
                                        if not (1 <= len(comps) <= 2):
                                            continue
                                        chars = [first_ch]
                                        ok = True
                                        for cg in comps:
                                            c = rev_cmap.get(cg)
                                            if not c:
                                                ok = False
                                                break
                                            chars.append(c)
                                        if ok:
                                            result.add("".join(chars))
        except Exception:
            pass

        self._ligature_cache[resolved] = result
        return set(result)

    def get_kerning_pairs(
        self, family: str, bold: bool = False, italic: bool = False
    ) -> Set[Tuple[str, str]]:
        """Return pairs of ASCII letters with non-zero kerning in ``kern`` or ``GPOS``."""
        resolved = self.resolve_font(family, bold=bold, italic=italic)
        if resolved is None:
            return set()
        if resolved in self._kerning_cache:
            return set(self._kerning_cache[resolved])

        path, font_index = resolved
        pairs: Set[Tuple[str, str]] = set()
        try:
            with TTFont(path, fontNumber=font_index) as font:
                cmap = font.getBestCmap() or {}
                rev_cmap: Dict[str, str] = {}
                for cp, gname in cmap.items():
                    ch = chr(cp)
                    if _is_ascii_letter(ch) and gname not in rev_cmap:
                        rev_cmap[gname] = ch

                # 1. Legacy 'kern' table
                if "kern" in font:
                    for subtable in font["kern"].kernTables:
                        kt = getattr(subtable, "kernTable", None)
                        if not kt:
                            continue
                        for (g1, g2), val in kt.items():
                            if val != 0 and g1 in rev_cmap and g2 in rev_cmap:
                                pairs.add((rev_cmap[g1], rev_cmap[g2]))

                # 2. OpenType GPOS 'kern' feature (PairPos format 1 and format 2)
                if "GPOS" in font and font["GPOS"].table is not None:
                    gpos = font["GPOS"].table
                    lookup_indices: Set[int] = set()
                    if gpos.FeatureList and gpos.FeatureList.FeatureRecord:
                        for feat_rec in gpos.FeatureList.FeatureRecord:
                            if feat_rec.FeatureTag == "kern":
                                lookup_indices.update(feat_rec.Feature.LookupListIndex)

                    if gpos.LookupList and gpos.LookupList.Lookup:
                        for idx in lookup_indices:
                            if idx >= len(gpos.LookupList.Lookup):
                                continue
                            lookup = gpos.LookupList.Lookup[idx]
                            for st in lookup.SubTable:
                                actual = st.ExtSubTable if lookup.LookupType == 9 else st
                                fmt = getattr(actual, "Format", None)
                                if fmt == 1 and hasattr(actual, "PairSet"):
                                    cov_glyphs = actual.Coverage.glyphs
                                    for first_g, pair_set in zip(cov_glyphs, actual.PairSet):
                                        c1 = rev_cmap.get(first_g)
                                        if not c1:
                                            continue
                                        for pvr in pair_set.PairValueRecord:
                                            c2 = rev_cmap.get(pvr.SecondGlyph)
                                            if not c2:
                                                continue
                                            xadv = getattr(pvr.Value1, "XAdvance", 0) if pvr.Value1 else 0
                                            if xadv:
                                                pairs.add((c1, c2))
                                elif fmt == 2 and hasattr(actual, "Class1Record"):
                                    cov_set = set(actual.Coverage.glyphs)
                                    # Build class -> ASCII chars maps
                                    c1_map: Dict[int, List[str]] = {}
                                    c2_map: Dict[int, List[str]] = {}
                                    cd1 = actual.ClassDef1.classDefs
                                    cd2 = actual.ClassDef2.classDefs
                                    for g, ch in rev_cmap.items():
                                        if g in cov_set:
                                            cls1 = cd1.get(g, 0)
                                            c1_map.setdefault(cls1, []).append(ch)
                                        cls2 = cd2.get(g, 0)
                                        c2_map.setdefault(cls2, []).append(ch)

                                    for cls1, c1_rec in enumerate(actual.Class1Record):
                                        chars1 = c1_map.get(cls1)
                                        if not chars1:
                                            continue
                                        for cls2, c2_rec in enumerate(c1_rec.Class2Record):
                                            chars2 = c2_map.get(cls2)
                                            if not chars2:
                                                continue
                                            xadv = getattr(c2_rec.Value1, "XAdvance", 0) if c2_rec.Value1 else 0
                                            if xadv:
                                                for ch1 in chars1:
                                                    for ch2 in chars2:
                                                        pairs.add((ch1, ch2))
        except Exception:
            pass

        self._kerning_cache[resolved] = pairs
        return set(pairs)
