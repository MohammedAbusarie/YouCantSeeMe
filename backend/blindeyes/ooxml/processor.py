"""OOXML (.docx) inspection, reversible transformation, restoration and text extraction.

The processor is the neutral core of Blind Eyes: it walks ``w:t`` / ``m:t`` text nodes,
applies whichever rendering-fidelity transforms a study selects, records every change so
that :func:`decode_docx` can restore the file byte-for-byte, and exposes the "machine view"
(text a parser would extract) next to the rendered view.
"""

from __future__ import annotations

import base64
import hashlib
import os
import random
import re
import tempfile
import unicodedata
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from lxml import etree
from pydantic import BaseModel, Field

from blindeyes.config import (
    DEFAULT_CS_WORD_SWAPS,
    PROPRIETARY_TO_OPEN_FONT,
    EncodeConfig,
    WordSwapPair,
)
from blindeyes.fonts.embedder import (
    build_composite_variant_font,
    build_digit_variant_font,
    build_letter_cipher_font,
    build_word_swap_font,
    embed_font_in_docx_parts,
    read_font_identity,
)
from blindeyes.fonts.inspector import FontInspector
from blindeyes.layers.layer_a import apply_layer_a, is_rtl_text
from blindeyes.layers.layer_b import apply_layer_b
from blindeyes.layers.layer_c import apply_layer_c
from blindeyes.layers.layer_d import apply_layer_d, create_layer_d_cipher
from blindeyes.layers.layer_e import (
    apply_e1_numbers,
    apply_e2_swaps,
    apply_e3_cipher,
    create_digit_derangement,
    find_e2_candidates,
    generate_substitution_map,
)
from blindeyes.ooxml.highlight_targeter import TargetMatcher
from blindeyes.ooxml.keyfile import (
    EmbeddedFontRecord,
    KeyFile,
    LayerEMetadata,
    RprRecord,
    TextNodeRecord,
    load_keyfile,
    save_keyfile,
)

# ---------------------------------------------------------------------------
# OOXML Namespaces & Qualified Tags
# ---------------------------------------------------------------------------

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
WP_NS = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
MC_NS = "http://schemas.openxmlformats.org/markup-compatibility/2006"
W14_NS = "http://schemas.microsoft.com/office/word/2010/wordml"
XML_NS = "http://www.w3.org/XML/1998/namespace"
R_NS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
DC_NS = "http://purl.org/dc/elements/1.1/"
CP_NS = "http://schemas.openxmlformats.org/package/2006/metadata/core-properties"
EP_NS = "http://schemas.openxmlformats.org/officeDocument/2006/extended-properties"

# Register canonical namespace prefixes so newly added elements serialize cleanly
etree.register_namespace("w", W_NS)
etree.register_namespace("m", M_NS)
etree.register_namespace("a", A_NS)
etree.register_namespace("wp", WP_NS)
etree.register_namespace("mc", MC_NS)
etree.register_namespace("w14", W14_NS)
etree.register_namespace("r", R_NS)

W_P = f"{{{W_NS}}}p"
W_PPR = f"{{{W_NS}}}pPr"
W_PSTYLE = f"{{{W_NS}}}pStyle"
W_OUTLINELVL = f"{{{W_NS}}}outlineLvl"
W_R = f"{{{W_NS}}}r"
W_RPR = f"{{{W_NS}}}rPr"
W_RSTYLE = f"{{{W_NS}}}rStyle"
W_T = f"{{{W_NS}}}t"
W_TAB = f"{{{W_NS}}}tab"
W_BR = f"{{{W_NS}}}br"
W_CR = f"{{{W_NS}}}cr"
W_DELTEXT = f"{{{W_NS}}}delText"
W_INSTRTEXT = f"{{{W_NS}}}instrText"
W_RFONTS = f"{{{W_NS}}}rFonts"
W_SZ = f"{{{W_NS}}}sz"
W_SZCS = f"{{{W_NS}}}szCs"
W_B = f"{{{W_NS}}}b"
W_BCS = f"{{{W_NS}}}bCs"
W_I = f"{{{W_NS}}}i"
W_ICS = f"{{{W_NS}}}iCs"
W_CAPS = f"{{{W_NS}}}caps"
W_SMALLCAPS = f"{{{W_NS}}}smallCaps"
W_RTL = f"{{{W_NS}}}rtl"
W_BIDI = f"{{{W_NS}}}bidi"
W_NOPROOF = f"{{{W_NS}}}noProof"
W_INS = f"{{{W_NS}}}ins"
W_DEL = f"{{{W_NS}}}del"
W_TBL = f"{{{W_NS}}}tbl"
W_TXBXCONTENT = f"{{{W_NS}}}txbxContent"
W_SDT = f"{{{W_NS}}}sdt"
W_HYPERLINK = f"{{{W_NS}}}hyperlink"
W_STYLE = f"{{{W_NS}}}style"
W_NAME = f"{{{W_NS}}}name"
W_BASEDON = f"{{{W_NS}}}basedOn"
W_DOCDEFAULTS = f"{{{W_NS}}}docDefaults"
W_RPRDEFAULT = f"{{{W_NS}}}rPrDefault"
W_COMMENT = f"{{{W_NS}}}comment"
W_VAL = f"{{{W_NS}}}val"
W_TYPE = f"{{{W_NS}}}type"
W_STYLEID = f"{{{W_NS}}}styleId"
W_DEFAULT = f"{{{W_NS}}}default"
W_ASCII = f"{{{W_NS}}}ascii"
W_HANSI = f"{{{W_NS}}}hAnsi"
W_CS = f"{{{W_NS}}}cs"
W_EASTASIA = f"{{{W_NS}}}eastAsia"
W_ASCIITHEME = f"{{{W_NS}}}asciiTheme"
W_HANSITHEME = f"{{{W_NS}}}hAnsiTheme"
W_CSTHEME = f"{{{W_NS}}}csTheme"

M_T = f"{{{M_NS}}}t"
M_R = f"{{{M_NS}}}r"
M_OMATH = f"{{{M_NS}}}oMath"

A_FONTSCHEME = f"{{{A_NS}}}fontScheme"
A_MAJORFONT = f"{{{A_NS}}}majorFont"
A_MINORFONT = f"{{{A_NS}}}minorFont"
A_LATIN = f"{{{A_NS}}}latin"
A_CS = f"{{{A_NS}}}cs"
A_EA = f"{{{A_NS}}}ea"

WP_DOCPR = f"{{{WP_NS}}}docPr"
W14_LIGATURES = f"{{{W14_NS}}}ligatures"
W14_CNTXTALTS = f"{{{W14_NS}}}cntxtAlts"
W14_VAL = f"{{{W14_NS}}}val"
XML_SPACE = f"{{{XML_NS}}}space"

OLE2_MAGIC = b"\xD0\xCF\x11\xE0"
XML_PARSER = etree.XMLParser(remove_blank_text=False, resolve_entities=False)

# Canonical child order inside <w:rPr> for schema-compliant insertions
_RPR_ORDER = [
    W_RSTYLE,
    W_RFONTS,
    W_B,
    W_BCS,
    W_I,
    W_ICS,
    f"{{{W_NS}}}caps",
    f"{{{W_NS}}}smallCaps",
    f"{{{W_NS}}}strike",
    f"{{{W_NS}}}dstrike",
    f"{{{W_NS}}}outline",
    f"{{{W_NS}}}shadow",
    f"{{{W_NS}}}emboss",
    f"{{{W_NS}}}imprint",
    W_NOPROOF,
    f"{{{W_NS}}}snapToGrid",
    f"{{{W_NS}}}vanish",
    f"{{{W_NS}}}webHidden",
    f"{{{W_NS}}}color",
    f"{{{W_NS}}}spacing",
    f"{{{W_NS}}}w",
    f"{{{W_NS}}}kern",
    f"{{{W_NS}}}position",
    W_SZ,
    W_SZCS,
    f"{{{W_NS}}}highlight",
    f"{{{W_NS}}}u",
    f"{{{W_NS}}}effect",
    f"{{{W_NS}}}bdr",
    f"{{{W_NS}}}shd",
    f"{{{W_NS}}}fitText",
    f"{{{W_NS}}}vertAlign",
    W_RTL,
    f"{{{W_NS}}}cs",
    f"{{{W_NS}}}em",
    f"{{{W_NS}}}lang",
    f"{{{W_NS}}}eastAsianLayout",
    f"{{{W_NS}}}specVanish",
    f"{{{W_NS}}}oMath",
    W14_LIGATURES,
    W14_CNTXTALTS,
]
_RPR_ORDER_INDEX: Dict[str, int] = {tag: idx for idx, tag in enumerate(_RPR_ORDER)}


# ---------------------------------------------------------------------------
# Exceptions & Pydantic Result Models
# ---------------------------------------------------------------------------


class DocxFormatError(ValueError):
    """Raised when an input file is encrypted, legacy .doc, or not a valid .docx."""


class EncodeResult(BaseModel):
    """Comprehensive report returned by encode_docx()."""

    input_path: str
    output_path: str
    key_path: Optional[str] = None
    seed: int
    original_sha256: str
    encoded_sha256: str
    original_char_count: int = 0
    encoded_char_count: int = 0
    expansion_ratio: float = 1.0
    paragraphs_processed: int = 0
    runs_modified: int = 0
    equations_modified: int = 0
    alt_texts_modified: int = 0
    skipped_rtl_runs: int = 0
    skipped_excluded_runs: int = 0
    layer_stats: Dict[str, Any] = Field(default_factory=dict)
    warnings: List[str] = Field(default_factory=list)
    missing_fonts: List[str] = Field(default_factory=list)
    unprotected_elements: Dict[str, int] = Field(default_factory=dict)
    token_bloat_cap_hit: bool = False
    embedded_fonts: List[str] = Field(default_factory=list)
    open_font_switches: Dict[str, str] = Field(default_factory=dict)
    substitution_map: Dict[str, Any] = Field(default_factory=dict)
    machine_view: List[Dict[str, Any]] = Field(default_factory=list)
    targeted_mode: bool = False
    target_paragraphs_matched: int = 0
    target_paragraphs_skipped: int = 0


class DecodeResult(BaseModel):
    """Report returned by decode_docx()."""

    encoded_path: str
    key_path: str
    output_path: str
    restored_text_nodes: int = 0
    restored_rpr_nodes: int = 0
    removed_embedded_fonts: List[str] = Field(default_factory=list)
    restored_backup_parts: List[str] = Field(default_factory=list)
    verified_hash_match: bool = False
    warnings: List[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Low-level File & XML Helpers
# ---------------------------------------------------------------------------


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _parse_xml(data: bytes) -> etree._Element:
    return etree.fromstring(data, parser=XML_PARSER)


def _serialize_xml(root: etree._Element) -> bytes:
    return etree.tostring(
        root,
        xml_declaration=True,
        encoding="UTF-8",
        standalone=True,
        pretty_print=False,
    )


def _parse_ooxml_bool(elem: Optional[etree._Element]) -> Optional[bool]:
    """Parse an OOXML toggle element like <w:b/>, <w:b w:val='0'/>, <w:i w:val='false'/>."""
    if elem is None:
        return None
    val = elem.get(W_VAL)
    if val is None:
        return True
    return val.lower() not in ("0", "false", "off", "none")


def _insert_rpr_child(rpr: etree._Element, child: etree._Element) -> None:
    """Insert a child element into <w:rPr> respecting canonical OOXML schema order."""
    target_order = _RPR_ORDER_INDEX.get(child.tag, 999)
    for idx, existing in enumerate(rpr):
        existing_order = _RPR_ORDER_INDEX.get(existing.tag, 999)
        if existing_order > target_order:
            rpr.insert(idx, child)
            return
    rpr.append(child)


def validate_docx(docx_path: str) -> Dict[str, Any]:
    """Validate that a file is an unencrypted .docx/.docm archive.

    Raises DocxFormatError for encrypted .docx, legacy binary .doc, or corrupt archives.
    Returns metadata flags (is_docm).
    """
    p = Path(docx_path)
    if not p.exists():
        raise FileNotFoundError(f"File not found: {docx_path}")

    header = p.read_bytes()[:4096]
    if header.startswith(OLE2_MAGIC):
        full_bytes = p.read_bytes()
        if (
            b"EncryptedPackage" in full_bytes
            or b"E\x00n\x00c\x00r\x00y\x00p\x00t\x00e\x00d\x00P\x00a\x00c\x00k\x00a\x00g\x00e\x00"
            in full_bytes
        ):
            raise DocxFormatError(
                "Encrypted or password-protected .docx files are not supported. "
                "Please remove password protection in Microsoft Word and try again."
            )
        raise DocxFormatError(
            "Legacy binary .doc files are not supported. "
            "Please save or convert the file to .docx format first."
        )

    if not zipfile.is_zipfile(docx_path):
        raise DocxFormatError(f"File is not a valid .docx ZIP archive: {docx_path}")

    with zipfile.ZipFile(docx_path, "r") as zf:
        names = set(zf.namelist())
        if "EncryptedPackage" in names:
            raise DocxFormatError(
                "Encrypted or password-protected .docx files are not supported. "
                "Please remove password protection in Microsoft Word and try again."
            )
        if "word/document.xml" not in names:
            raise DocxFormatError(
                "Invalid .docx archive: missing required part 'word/document.xml'."
            )
        is_docm = p.suffix.lower() == ".docm" or "word/vbaProject.bin" in names

    return {"is_docm": is_docm}


def _read_docx_zip(
    docx_path: str,
) -> Tuple[Dict[str, bytes], Dict[str, zipfile.ZipInfo]]:
    """Read all ZIP entries preserving exact entry order and ZipInfo metadata."""
    zip_files: Dict[str, bytes] = {}
    zip_infos: Dict[str, zipfile.ZipInfo] = {}
    with zipfile.ZipFile(docx_path, "r") as zf:
        for info in zf.infolist():
            zip_infos[info.filename] = info
            zip_files[info.filename] = zf.read(info.filename)
    return zip_files, zip_infos


def _write_docx_zip(
    output_path: str,
    zip_files: Dict[str, bytes],
    original_infos: Dict[str, zipfile.ZipInfo],
    modified_parts: Set[str],
) -> None:
    """Write ZIP entries preserving exact entry order, compression, and untouched binary parts."""
    out = Path(output_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w") as zf:
        for name, data in zip_files.items():
            orig_info = original_infos.get(name)
            if orig_info is not None:
                new_info = zipfile.ZipInfo(
                    filename=orig_info.filename,
                    date_time=orig_info.date_time,
                )
                new_info.compress_type = orig_info.compress_type
                new_info.external_attr = orig_info.external_attr
                new_info.flag_bits = orig_info.flag_bits
                zf.writestr(new_info, data, compress_type=orig_info.compress_type)
            else:
                zf.writestr(name, data, compress_type=zipfile.ZIP_DEFLATED)


# ---------------------------------------------------------------------------
# Style & Theme Resolver
# ---------------------------------------------------------------------------


@dataclass
class RprProps:
    """Partial or resolved run formatting properties."""

    font_family: Optional[str] = None
    sz: Optional[str] = None  # Half-points string, e.g. "22" for 11pt
    bold: Optional[bool] = None
    italic: Optional[bool] = None
    rtl: Optional[bool] = None
    caps: Optional[bool] = None
    small_caps: Optional[bool] = None


@dataclass
class ResolvedRunProps:
    """Fully resolved effective properties for a run."""

    font_family: str = "Calibri"
    sz: str = "22"
    bold: bool = False
    italic: bool = False
    rtl: bool = False
    caps: bool = False
    small_caps: bool = False
    style_names: Set[str] = field(default_factory=set)
    is_heading: bool = False


@dataclass
class _StyleDef:
    style_id: str
    name: str
    style_type: str
    based_on: Optional[str]
    is_default: bool
    rpr: RprProps
    ppr_bidi: Optional[bool] = None
    has_outline_lvl: bool = False


class StyleResolver:
    """Resolves effective font, size, bold, italic, rtl, and style names from OOXML parts."""

    def __init__(self, zip_files: Dict[str, bytes]) -> None:
        self.major_font: str = "Calibri Light"
        self.minor_font: str = "Calibri"
        self.doc_defaults: RprProps = RprProps()
        self.styles: Dict[str, _StyleDef] = {}
        self.default_para_style_id: Optional[str] = None

        self._parse_theme(zip_files.get("word/theme/theme1.xml"))
        self._parse_styles(zip_files.get("word/styles.xml"))

    def _parse_theme(self, theme_bytes: Optional[bytes]) -> None:
        if not theme_bytes:
            return
        try:
            root = _parse_xml(theme_bytes)
        except etree.XMLSyntaxError:
            return
        font_scheme = root.find(f".//{A_FONTSCHEME}")
        if font_scheme is None:
            return
        major = font_scheme.find(f"{A_MAJORFONT}/{A_LATIN}")
        if major is not None and major.get("typeface"):
            self.major_font = major.get("typeface", self.major_font)
        minor = font_scheme.find(f"{A_MINORFONT}/{A_LATIN}")
        if minor is not None and minor.get("typeface"):
            self.minor_font = minor.get("typeface", self.minor_font)

    def _resolve_theme_font(self, theme_attr: Optional[str]) -> Optional[str]:
        if not theme_attr:
            return None
        low = theme_attr.lower()
        if low.startswith("major"):
            return self.major_font
        if low.startswith("minor"):
            return self.minor_font
        return None

    def _extract_rpr_props(self, rpr: Optional[etree._Element]) -> RprProps:
        props = RprProps()
        if rpr is None:
            return props
        rfonts = rpr.find(W_RFONTS)
        if rfonts is not None:
            font = rfonts.get(W_ASCII) or rfonts.get(W_HANSI)
            if not font:
                font = self._resolve_theme_font(
                    rfonts.get(W_ASCIITHEME) or rfonts.get(W_HANSITHEME)
                )
            if font:
                props.font_family = font
        sz = rpr.find(W_SZ)
        if sz is not None and sz.get(W_VAL):
            props.sz = sz.get(W_VAL)
        props.bold = _parse_ooxml_bool(rpr.find(W_B))
        props.italic = _parse_ooxml_bool(rpr.find(W_I))
        props.rtl = _parse_ooxml_bool(rpr.find(W_RTL))
        props.caps = _parse_ooxml_bool(rpr.find(W_CAPS))
        props.small_caps = _parse_ooxml_bool(rpr.find(W_SMALLCAPS))
        return props

    def _parse_styles(self, styles_bytes: Optional[bytes]) -> None:
        if not styles_bytes:
            return
        try:
            root = _parse_xml(styles_bytes)
        except etree.XMLSyntaxError:
            return

        doc_def_rpr = root.find(f"{W_DOCDEFAULTS}/{W_RPRDEFAULT}/{W_RPR}")
        self.doc_defaults = self._extract_rpr_props(doc_def_rpr)

        for style_el in root.findall(W_STYLE):
            style_id = style_el.get(W_STYLEID, "")
            if not style_id:
                continue
            style_type = style_el.get(W_TYPE, "")
            is_default = style_el.get(W_DEFAULT) in ("1", "true")
            name_el = style_el.find(W_NAME)
            name = name_el.get(W_VAL, style_id) if name_el is not None else style_id
            based_el = style_el.find(W_BASEDON)
            based_on = based_el.get(W_VAL) if based_el is not None else None
            rpr = self._extract_rpr_props(style_el.find(W_RPR))
            ppr = style_el.find(W_PPR)
            ppr_bidi = _parse_ooxml_bool(ppr.find(W_BIDI)) if ppr is not None else None
            has_outline = (
                ppr.find(W_OUTLINELVL) is not None if ppr is not None else False
            )

            self.styles[style_id] = _StyleDef(
                style_id=style_id,
                name=name,
                style_type=style_type,
                based_on=based_on,
                is_default=is_default,
                rpr=rpr,
                ppr_bidi=ppr_bidi,
                has_outline_lvl=has_outline,
            )
            if style_type == "paragraph" and is_default:
                self.default_para_style_id = style_id

    def _style_chain(self, style_id: Optional[str]) -> List[_StyleDef]:
        """Return style inheritance chain from root ancestor down to style_id."""
        chain: List[_StyleDef] = []
        visited: Set[str] = set()
        curr = style_id
        while curr and curr not in visited and curr in self.styles:
            visited.add(curr)
            st = self.styles[curr]
            chain.append(st)
            curr = st.based_on
        chain.reverse()
        return chain

    @staticmethod
    def _merge(base: RprProps, override: RprProps) -> RprProps:
        return RprProps(
            font_family=override.font_family or base.font_family,
            sz=override.sz or base.sz,
            bold=override.bold if override.bold is not None else base.bold,
            italic=override.italic if override.italic is not None else base.italic,
            rtl=override.rtl if override.rtl is not None else base.rtl,
            caps=override.caps if override.caps is not None else base.caps,
            small_caps=override.small_caps if override.small_caps is not None else base.small_caps,
        )

    def resolve_paragraph_style_info(
        self, p_elem: etree._Element
    ) -> Tuple[Optional[str], Set[str], bool, bool]:
        """Return (p_style_id, style_names_lower, is_heading, para_bidi)."""
        ppr = p_elem.find(W_PPR)
        p_style_id: Optional[str] = None
        para_bidi = False
        is_heading = False
        style_names: Set[str] = set()

        if ppr is not None:
            ps = ppr.find(W_PSTYLE)
            if ps is not None:
                p_style_id = ps.get(W_VAL)
            if ppr.find(W_OUTLINELVL) is not None:
                is_heading = True
            direct_bidi = _parse_ooxml_bool(ppr.find(W_BIDI))
            if direct_bidi is not None:
                para_bidi = direct_bidi

        effective_id = p_style_id or self.default_para_style_id
        for st in self._style_chain(effective_id):
            style_names.add(st.style_id.lower())
            style_names.add(st.name.lower())
            if st.has_outline_lvl or st.name.lower().startswith("heading") or st.style_id.lower().startswith("heading"):
                is_heading = True
            if st.ppr_bidi is not None and (ppr is None or ppr.find(W_BIDI) is None):
                para_bidi = st.ppr_bidi

        return effective_id, style_names, is_heading, para_bidi

    def resolve_run(
        self, p_elem: etree._Element, r_elem: etree._Element
    ) -> ResolvedRunProps:
        """Resolve full effective properties for a run inside a paragraph."""
        props = RprProps(
            font_family=self.minor_font,
            sz="22",
            bold=False,
            italic=False,
            rtl=False,
        )
        props = self._merge(props, self.doc_defaults)

        p_style_id, style_names, is_heading, para_bidi = (
            self.resolve_paragraph_style_info(p_elem)
        )
        if para_bidi:
            props.rtl = True

        # Paragraph style chain
        for st in self._style_chain(p_style_id):
            props = self._merge(props, st.rpr)

        # Paragraph-level rPr (if present on pPr)
        ppr = p_elem.find(W_PPR)
        if ppr is not None:
            ppr_rpr = ppr.find(W_RPR)
            if ppr_rpr is not None:
                props = self._merge(props, self._extract_rpr_props(ppr_rpr))

        # Run style chain + direct run rPr
        rpr = r_elem.find(W_RPR)
        if rpr is not None:
            rs = rpr.find(W_RSTYLE)
            if rs is not None and rs.get(W_VAL):
                for st in self._style_chain(rs.get(W_VAL)):
                    style_names.add(st.style_id.lower())
                    style_names.add(st.name.lower())
                    props = self._merge(props, st.rpr)
            props = self._merge(props, self._extract_rpr_props(rpr))

        return ResolvedRunProps(
            font_family=props.font_family or self.minor_font or "Calibri",
            sz=props.sz or "22",
            bold=bool(props.bold),
            italic=bool(props.italic),
            rtl=bool(props.rtl),
            caps=bool(props.caps),
            small_caps=bool(props.small_caps),
            style_names=style_names,
            is_heading=is_heading,
        )


# ---------------------------------------------------------------------------
# Run Collection & Structural Helpers
# ---------------------------------------------------------------------------


def _has_ancestor(elem: etree._Element, tag: str) -> bool:
    parent = elem.getparent()
    while parent is not None:
        if parent.tag == tag:
            return True
        parent = parent.getparent()
    return False


def _collect_paragraph_runs(
    p_elem: etree._Element,
    include_ins: bool = True,
) -> List[etree._Element]:
    """Collect direct <w:r> elements belonging to p_elem without crossing nested scopes."""
    runs: List[etree._Element] = []

    def _walk(node: etree._Element) -> None:
        for child in node:
            tag = child.tag
            if tag == W_R:
                # Skip runs that only contain field instructions (<w:instrText>)
                if child.find(W_INSTRTEXT) is not None and child.find(W_T) is None:
                    continue
                if child.find(W_T) is not None:
                    runs.append(child)
            elif tag in (W_P, W_TXBXCONTENT, W_TBL, M_OMATH, W_DEL, W_PPR):
                continue
            elif tag == W_INS:
                if include_ins:
                    _walk(child)
            else:
                # Descend into w:hyperlink, w:sdt, w:sdtContent, w:smartTag, w:fldSimple, etc.
                _walk(child)

    _walk(p_elem)
    return runs


def _strip_tracked_changes(root: etree._Element) -> bool:
    """Accept w:ins (unwrap children) and remove w:del elements. Returns True if modified."""
    modified = False
    for del_el in list(root.iter(W_DEL)):
        parent = del_el.getparent()
        if parent is not None:
            parent.remove(del_el)
            modified = True

    for ins_el in list(root.iter(W_INS)):
        parent = ins_el.getparent()
        if parent is not None:
            idx = list(parent).index(ins_el)
            for child in list(ins_el):
                ins_el.remove(child)
                parent.insert(idx, child)
                idx += 1
            parent.remove(ins_el)
            modified = True
    return modified


def _get_target_xml_parts(
    zip_files: Dict[str, bytes],
    config: EncodeConfig,
) -> List[str]:
    """Return ordered list of XML part names to process according to ScopeConfig."""
    targets: List[str] = []
    if "word/document.xml" in zip_files:
        targets.append("word/document.xml")

    if config.scope.encode_headers_footers:
        for name in zip_files:
            if re.fullmatch(r"word/(header|footer)\d*\.xml", name):
                targets.append(name)

    if config.scope.encode_footnotes_endnotes:
        for name in ("word/footnotes.xml", "word/endnotes.xml"):
            if name in zip_files:
                targets.append(name)

    if config.scope.tracked_changes_mode == "encode":
        if "word/comments.xml" in zip_files:
            targets.append("word/comments.xml")

    return targets


def _split_excluded_words(
    text: str,
    exclude_words: List[str],
) -> List[Tuple[str, bool]]:
    """Split text into [(segment, is_excluded), ...] respecting case-insensitive whole words."""
    clean_words = [w.strip() for w in exclude_words if w and w.strip()]
    if not clean_words or not text:
        return [(text, False)]
    pattern = re.compile(
        r"\b(?:" + "|".join(re.escape(w) for w in sorted(clean_words, key=len, reverse=True)) + r")\b",
        re.IGNORECASE,
    )
    segments: List[Tuple[str, bool]] = []
    last = 0
    for m in pattern.finditer(text):
        if m.start() > last:
            segments.append((text[last : m.start()], False))
        segments.append((m.group(0), True))
        last = m.end()
    if last < len(text):
        segments.append((text[last:], False))
    return segments


# ---------------------------------------------------------------------------
# Critical OOXML rPr Manipulation Helpers
# ---------------------------------------------------------------------------


def _ensure_rpr(run_elem: etree._Element) -> etree._Element:
    """Get or create <w:rPr> as the first child of <w:r> or <m:r>."""
    rpr = run_elem.find(W_RPR)
    if rpr is None:
        rpr = etree.Element(W_RPR)
        run_elem.insert(0, rpr)
    return rpr


def _add_no_proof(rpr: etree._Element) -> None:
    """Ensure <w:noProof/> is present inside <w:rPr>."""
    if rpr.find(W_NOPROOF) is None:
        _insert_rpr_child(rpr, etree.Element(W_NOPROOF))


def _sync_bidi_cs_props(rpr: etree._Element, resolved: ResolvedRunProps) -> None:
    """Sync complex-script font, size, bold, and italic for Layer A (bidi) runs."""
    # 1. w:rFonts/@w:cs = ascii/hAnsi font
    rfonts = rpr.find(W_RFONTS)
    if rfonts is None:
        rfonts = etree.Element(W_RFONTS)
        _insert_rpr_child(rpr, rfonts)
    target_font = (
        rfonts.get(W_ASCII) or rfonts.get(W_HANSI) or resolved.font_family
    )
    rfonts.set(W_CS, target_font)
    # Remove csTheme if present so explicit w:cs takes precedence
    if W_CSTHEME in rfonts.attrib:
        del rfonts.attrib[W_CSTHEME]

    # 2. w:szCs = w:sz
    sz_el = rpr.find(W_SZ)
    target_sz = sz_el.get(W_VAL) if (sz_el is not None and sz_el.get(W_VAL)) else resolved.sz
    sz_cs = rpr.find(W_SZCS)
    if sz_cs is None:
        sz_cs = etree.Element(W_SZCS)
        _insert_rpr_child(rpr, sz_cs)
    sz_cs.set(W_VAL, target_sz)

    # 3. w:bCs mirrors w:b
    b_cs = rpr.find(W_BCS)
    if b_cs is None:
        b_cs = etree.Element(W_BCS)
        _insert_rpr_child(rpr, b_cs)
    if resolved.bold:
        if W_VAL in b_cs.attrib:
            del b_cs.attrib[W_VAL]
    else:
        b_cs.set(W_VAL, "0")

    # 4. w:iCs mirrors w:i
    i_cs = rpr.find(W_ICS)
    if i_cs is None:
        i_cs = etree.Element(W_ICS)
        _insert_rpr_child(rpr, i_cs)
    if resolved.italic:
        if W_VAL in i_cs.attrib:
            del i_cs.attrib[W_VAL]
    else:
        i_cs.set(W_VAL, "0")


def _set_run_font_family(rpr: etree._Element, font_family: str) -> None:
    """Switch a run's ascii, hAnsi, and cs font to font_family, clearing theme refs."""
    rfonts = rpr.find(W_RFONTS)
    if rfonts is None:
        rfonts = etree.Element(W_RFONTS)
        _insert_rpr_child(rpr, rfonts)
    for theme_attr in (W_ASCIITHEME, W_HANSITHEME, W_CSTHEME):
        if theme_attr in rfonts.attrib:
            del rfonts.attrib[theme_attr]
    rfonts.set(W_ASCII, font_family)
    rfonts.set(W_HANSI, font_family)
    rfonts.set(W_CS, font_family)


def _enable_w14_ligatures(rpr: etree._Element) -> None:
    """Enable OpenType standard ligatures and contextual alternates for Layer E2."""
    lig = rpr.find(W14_LIGATURES)
    if lig is None:
        lig = etree.Element(W14_LIGATURES)
        _insert_rpr_child(rpr, lig)
    lig.set(W14_VAL, "standard")

    calt = rpr.find(W14_CNTXTALTS)
    if calt is None:
        calt = etree.Element(W14_CNTXTALTS)
        _insert_rpr_child(rpr, calt)


# ---------------------------------------------------------------------------
# Open-Font Switch & Metadata Clearing Helpers
# ---------------------------------------------------------------------------


def _map_proprietary_font(font_name: Optional[str]) -> Optional[str]:
    if not font_name:
        return None
    return PROPRIETARY_TO_OPEN_FONT.get(font_name.strip().lower())


def _apply_open_font_switch(
    zip_files: Dict[str, bytes],
    part_backups_b64: Dict[str, str],
    modified_parts: Set[str],
    parsed_roots: Dict[str, etree._Element],
    snapshot_rpr_cb: Callable[[str, etree._Element], None],
) -> Dict[str, str]:
    """Replace proprietary font names with metric-compatible open fonts across theme, styles, and docs."""
    switches: Dict[str, str] = {}

    # 1. word/theme/theme1.xml
    theme_part = "word/theme/theme1.xml"
    if theme_part in zip_files:
        orig_bytes = zip_files[theme_part]
        root = _parse_xml(orig_bytes)
        changed = False
        for tag in (A_LATIN, A_CS, A_EA):
            for el in root.iter(tag):
                tf = el.get("typeface")
                replacement = _map_proprietary_font(tf)
                if replacement and tf:
                    el.set("typeface", replacement)
                    switches[tf] = replacement
                    changed = True
        if changed:
            part_backups_b64[theme_part] = base64.b64encode(orig_bytes).decode("ascii")
            zip_files[theme_part] = _serialize_xml(root)
            modified_parts.add(theme_part)

    # 2. word/styles.xml
    styles_part = "word/styles.xml"
    if styles_part in zip_files:
        orig_bytes = zip_files[styles_part]
        root = _parse_xml(orig_bytes)
        changed = False
        for rfonts in root.iter(W_RFONTS):
            for attr in (W_ASCII, W_HANSI, W_CS, W_EASTASIA):
                val = rfonts.get(attr)
                replacement = _map_proprietary_font(val)
                if replacement and val:
                    rfonts.set(attr, replacement)
                    switches[val] = replacement
                    changed = True
        if changed:
            part_backups_b64[styles_part] = base64.b64encode(orig_bytes).decode("ascii")
            zip_files[styles_part] = _serialize_xml(root)
            modified_parts.add(styles_part)

    # 3. Direct <w:rFonts> inside parsed text parts (document.xml, headers, footers, etc.)
    for part_name, root in parsed_roots.items():
        part_changed = False
        for r_el in root.iter(W_R):
            rpr = r_el.find(W_RPR)
            if rpr is None:
                continue
            rfonts = rpr.find(W_RFONTS)
            if rfonts is None:
                continue
            needs_switch = any(
                _map_proprietary_font(rfonts.get(attr)) is not None
                for attr in (W_ASCII, W_HANSI, W_CS, W_EASTASIA)
            )
            if needs_switch:
                snapshot_rpr_cb(part_name, r_el)
                for attr in (W_ASCII, W_HANSI, W_CS, W_EASTASIA):
                    val = rfonts.get(attr)
                    replacement = _map_proprietary_font(val)
                    if replacement and val:
                        rfonts.set(attr, replacement)
                        switches[val] = replacement
                part_changed = True
        if part_changed:
            modified_parts.add(part_name)

    return switches


def _clear_doc_metadata(
    zip_files: Dict[str, bytes],
    part_backups_b64: Dict[str, str],
    modified_parts: Set[str],
) -> None:
    """Clear identifying metadata from docProps/core.xml and docProps/app.xml."""
    core_part = "docProps/core.xml"
    if core_part in zip_files:
        orig = zip_files[core_part]
        root = _parse_xml(orig)
        changed = False
        core_tags = {
            f"{{{DC_NS}}}creator",
            f"{{{CP_NS}}}lastModifiedBy",
            f"{{{DC_NS}}}title",
            f"{{{DC_NS}}}subject",
            f"{{{DC_NS}}}description",
            f"{{{CP_NS}}}keywords",
            f"{{{CP_NS}}}category",
        }
        for el in root:
            if el.tag in core_tags and el.text:
                el.text = ""
                changed = True
        if changed:
            part_backups_b64[core_part] = base64.b64encode(orig).decode("ascii")
            zip_files[core_part] = _serialize_xml(root)
            modified_parts.add(core_part)

    app_part = "docProps/app.xml"
    if app_part in zip_files:
        orig = zip_files[app_part]
        root = _parse_xml(orig)
        changed = False
        app_tags = {f"{{{EP_NS}}}Company", f"{{{EP_NS}}}Manager"}
        for el in root:
            if el.tag in app_tags and el.text:
                el.text = ""
                changed = True
        if changed:
            part_backups_b64[app_part] = base64.b64encode(orig).decode("ascii")
            zip_files[app_part] = _serialize_xml(root)
            modified_parts.add(app_part)


# ---------------------------------------------------------------------------
# Plain Text & Machine-View Extraction
# ---------------------------------------------------------------------------

_INVISIBLE_LABELS: Dict[int, str] = {
    0x202A: "[LRE]",
    0x202B: "[RLE]",
    0x202C: "[PDF]",
    0x202D: "[LRO]",
    0x202E: "[RLO]",
    0x2066: "[LRI]",
    0x2067: "[RLI]",
    0x2068: "[FSI]",
    0x2069: "[PDI]",
    0x200E: "[LRM]",
    0x200F: "[RLM]",
    0x2060: "[WJ]",
    0x034F: "[CGJ]",
    0x00AD: "[SHY]",
    0xFEFF: "[BOM]",
}


def _format_machine_view(text: str) -> str:
    """Render invisible, bidi, and variation-selector codepoints as visible tokens."""
    out: List[str] = []
    for ch in text:
        cp = ord(ch)
        if cp in _INVISIBLE_LABELS:
            out.append(_INVISIBLE_LABELS[cp])
        elif 0xFE00 <= cp <= 0xFE0F:
            out.append(f"[VS{cp - 0xFE00 + 1}]")
        elif 0xE0100 <= cp <= 0xE01EF:
            out.append(f"[VS{cp - 0xE0100 + 17}]")
        elif unicodedata.category(ch) == "Cf":
            out.append(f"[U+{cp:04X}]")
        else:
            out.append(ch)
    return "".join(out)


def _extract_paragraphs_from_xml(root: etree._Element) -> List[str]:
    """Extract paragraph strings from a WordprocessingML root element."""
    paragraphs: List[str] = []
    for p_el in root.iter(W_P):
        parts: List[str] = []

        def _walk(node: etree._Element) -> None:
            for child in node:
                tag = child.tag
                if tag in (W_P, W_TXBXCONTENT, W_TBL, W_DEL, W_PPR):
                    continue
                if tag == W_T or tag == M_T:
                    if child.text:
                        parts.append(child.text)
                elif tag == W_TAB:
                    parts.append("\t")
                elif tag in (W_BR, W_CR):
                    parts.append("\n")
                elif tag == W_INSTRTEXT:
                    continue
                else:
                    _walk(child)

        _walk(p_el)
        paragraphs.append("".join(parts))
    return paragraphs


def extract_plain_text(docx_path: str) -> str:
    """Extract plain text from word/document.xml (paragraphs joined by newlines)."""
    validate_docx(docx_path)
    with zipfile.ZipFile(docx_path, "r") as zf:
        root = _parse_xml(zf.read("word/document.xml"))
    return "\n".join(_extract_paragraphs_from_xml(root))


def extract_paragraphs_with_machine_view(
    original_path: str,
    encoded_path: str,
) -> List[Dict[str, Any]]:
    """Compare paragraphs between original and encoded .docx with machine-view annotations."""
    validate_docx(original_path)
    validate_docx(encoded_path)
    with zipfile.ZipFile(original_path, "r") as zf_orig:
        orig_paras = _extract_paragraphs_from_xml(_parse_xml(zf_orig.read("word/document.xml")))
    with zipfile.ZipFile(encoded_path, "r") as zf_enc:
        enc_paras = _extract_paragraphs_from_xml(_parse_xml(zf_enc.read("word/document.xml")))

    max_len = max(len(orig_paras), len(enc_paras))
    result: List[Dict[str, Any]] = []
    for idx in range(max_len):
        orig = orig_paras[idx] if idx < len(orig_paras) else ""
        enc = enc_paras[idx] if idx < len(enc_paras) else ""
        if not orig and not enc:
            continue
        result.append(
            {
                "index": idx,
                "original": orig,
                "encoded": enc,
                "machine_view": _format_machine_view(enc),
                "original_len": len(orig),
                "encoded_len": len(enc),
                "changed": orig != enc,
            }
        )
    return result


# ---------------------------------------------------------------------------
# Document Inspection
# ---------------------------------------------------------------------------


def inspect_docx(
    docx_path: str,
    extra_font_dirs: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Inspect a .docx/.docm file for structure, fonts, warnings, and E2 swap candidates."""
    meta = validate_docx(docx_path)
    zip_files, _ = _read_docx_zip(docx_path)
    resolver = StyleResolver(zip_files)

    warnings: List[str] = []
    if meta["is_docm"]:
        warnings.append(
            "Macro-enabled document (.docm) detected; VBA macros will be preserved untouched."
        )

    # Structural element counts
    charts = [n for n in zip_files if n.startswith("word/charts/") and n.endswith(".xml")]
    smartart = [n for n in zip_files if n.startswith("word/diagrams/") and n.endswith(".xml")]
    embeddings = [n for n in zip_files if n.startswith("word/embeddings/")]

    if charts:
        warnings.append(f"Document contains {len(charts)} chart(s) whose labels are not encoded.")
    if smartart:
        warnings.append(f"Document contains {len(smartart)} SmartArt diagram part(s) which are not encoded.")
    if embeddings:
        warnings.append(f"Document contains {len(embeddings)} embedded OLE object(s) which are not encoded.")

    # Inspect XML parts
    ins_count = 0
    del_count = 0
    comment_count = 0
    rtl_run_count = 0
    paragraph_count = 0
    table_count = 0
    textbox_count = 0
    equation_count = 0
    fonts_used: Set[str] = set()
    all_text_chunks: List[str] = []

    xml_parts = [
        n
        for n in zip_files
        if n == "word/document.xml"
        or re.fullmatch(r"word/(header|footer)\d*\.xml", n)
        or n in ("word/footnotes.xml", "word/endnotes.xml")
    ]

    for part_name in xml_parts:
        root = _parse_xml(zip_files[part_name])
        ins_count += sum(1 for _ in root.iter(W_INS))
        del_count += sum(1 for _ in root.iter(W_DEL))
        table_count += sum(1 for _ in root.iter(W_TBL))
        textbox_count += sum(1 for _ in root.iter(W_TXBXCONTENT))
        equation_count += sum(1 for _ in root.iter(M_OMATH))

        for p_el in root.iter(W_P):
            paragraph_count += 1
            for r_el in _collect_paragraph_runs(p_el, include_ins=True):
                rprops = resolver.resolve_run(p_el, r_el)
                fonts_used.add(rprops.font_family)
                run_text = "".join(t.text or "" for t in r_el.findall(W_T))
                if run_text:
                    all_text_chunks.append(run_text)
                    if rprops.rtl or is_rtl_text(run_text):
                        rtl_run_count += 1

    if "word/comments.xml" in zip_files:
        c_root = _parse_xml(zip_files["word/comments.xml"])
        comment_count = sum(1 for _ in c_root.iter(W_COMMENT))

    if ins_count or del_count:
        warnings.append(
            f"Document contains tracked changes ({ins_count} insertions, {del_count} deletions)."
        )
    if comment_count:
        warnings.append(f"Document contains {comment_count} comment(s).")
    if rtl_run_count:
        warnings.append(
            f"Document contains {rtl_run_count} RTL run(s); RTL runs will be skipped by Layers A and C."
        )

    # Check font availability & proprietary open-font recommendations
    with tempfile.TemporaryDirectory(prefix="blindeyes_inspect_") as tmp_dir:
        inspector = FontInspector(extra_font_dirs=list(extra_font_dirs or []))
        embedded_extracted = inspector.extract_embedded_fonts(docx_path, tmp_dir)
        font_details: List[Dict[str, Any]] = []
        proprietary_fonts: Dict[str, str] = {}
        missing_fonts: List[str] = []

        for fam in sorted(fonts_used):
            avail = inspector.is_font_available(fam)
            open_alt = _map_proprietary_font(fam)
            if not avail:
                missing_fonts.append(fam)
            if open_alt:
                proprietary_fonts[fam] = open_alt
            font_details.append(
                {
                    "family": fam,
                    "available": avail,
                    "proprietary": open_alt is not None,
                    "open_alternative": open_alt,
                }
            )

    full_text = " ".join(all_text_chunks)
    e2_candidates = find_e2_candidates(full_text, DEFAULT_CS_WORD_SWAPS)

    return {
        "file_path": docx_path,
        "is_docm": meta["is_docm"],
        "paragraph_count": paragraph_count,
        "word_count": len(full_text.split()),
        "char_count": len(full_text),
        "table_count": table_count,
        "textbox_count": textbox_count,
        "equation_count": equation_count,
        "tracked_changes": {
            "insertions": ins_count,
            "deletions": del_count,
            "has_tracked_changes": (ins_count + del_count) > 0,
        },
        "comments_count": comment_count,
        "unprotected_elements": {
            "charts": len(charts),
            "smartart": len(smartart),
            "ole_embeddings": len(embeddings),
        },
        "rtl_run_count": rtl_run_count,
        "fonts": font_details,
        "missing_fonts": missing_fonts,
        "proprietary_fonts_needing_open_switch": proprietary_fonts,
        "embedded_fonts_in_docx": len(embedded_extracted),
        "e2_candidates": e2_candidates,
        "warnings": warnings,
    }


# ---------------------------------------------------------------------------
# Variant Font Builder & Embedder Coordinator
# ---------------------------------------------------------------------------


@dataclass
class _PendingVariantFont:
    """A variant face waiting to be built from the document's own typeface."""

    base_path: str
    base_family: str
    family_name: str
    bold: bool
    italic: bool
    swaps: Set[Tuple[str, str]] = field(default_factory=set)


class _VariantFontManager:
    """Builds, composes, and embeds Layer D / Layer E variant fonts.

    Faces are *allocated* while runs are walked (so ``w:rFonts`` can point at
    them) and *built* once at :meth:`finalize`, because one face has to carry
    every active transform for that style — E1 digit remap + E3/D letter cipher
    + E2 GSUB word swaps — and the case-matched swap list is only complete after
    the whole document has been processed.

    The base font is the document's own typeface unless
    ``preserve_font_identity`` is off, in which case the legacy metric-compatible
    open font (Liberation Serif for Times New Roman, Carlito for Calibri, ...) is
    used instead.
    """

    def __init__(
        self,
        inspector: FontInspector,
        zip_files: Dict[str, bytes],
        tmp_dir: str,
        warnings: List[str],
        config: Optional[Any] = None,
        digit_perm: Optional[Dict[str, str]] = None,
        e3_cipher: Optional[Dict[str, str]] = None,
        layer_d_cipher: Optional[Dict[str, str]] = None,
    ) -> None:
        self.inspector = inspector
        self.zip_files = zip_files
        self.tmp_dir = tmp_dir
        self.warnings = warnings
        self.config = config
        self.digit_perm = dict(digit_perm or {})
        self.e3_cipher = dict(e3_cipher or {})
        self.layer_d_cipher = dict(layer_d_cipher or {})
        self._counter = 0
        self._names: Dict[Tuple[str, bool, bool], Optional[str]] = {}
        self._aliases: Dict[str, str] = {}
        self._pending: Dict[Tuple[str, bool, bool], _PendingVariantFont] = {}
        self.embedded_records: List[EmbeddedFontRecord] = []
        self.embedded_families: List[str] = []

        # Snapshot original font-table/rels/content-types before any embedding occurs
        self._orig_font_table = zip_files.get("word/fontTable.xml")
        self._orig_font_table_rels = zip_files.get("word/_rels/fontTable.xml.rels")
        self._orig_doc_rels = zip_files.get("word/_rels/document.xml.rels")
        self._orig_content_types = zip_files.get("[Content_Types].xml")

    # -- configuration helpers ------------------------------------------------

    def _cfg(self, name: str, default: Any) -> Any:
        value = getattr(self.config, name, None) if self.config is not None else None
        return default if value is None else value

    @property
    def preserve_identity(self) -> bool:
        return bool(self._cfg("preserve_font_identity", True))

    @property
    def keep_family_name(self) -> bool:
        return bool(self._cfg("keep_original_family_name", False))

    @property
    def letters_cipher(self) -> Dict[str, str]:
        """Letter-level remap: E3 when active, otherwise the Layer D cipher."""
        return self.e3_cipher or self.layer_d_cipher

    # -- name allocation ------------------------------------------------------

    def _next_family(self, prefix: str) -> str:
        self._counter += 1
        return f"ES{prefix}{self._counter}"

    def _alias_for(self, base_family: str) -> str:
        """Pick a private family name Word cannot map onto an installed family.

        ``w:rFonts`` must name the embedded face exactly, but Word's font mapper
        also fuzzy-matches near-misses (``Times New Roman PS``, ``Times New
        RomanX`` both resolve to the installed Times New Roman, whose metrics
        then drive layout while our glyphs drive the picture - the document
        reflows).  A name that shares no prefix with any installed family forces
        Word to use the embedded copy for layout *and* rendering.
        """
        cached = self._aliases.get(base_family)
        if cached:
            return cached

        initials = "".join(
            part[0] for part in re.split(r"[^A-Za-z]+", base_family) if part
        ).upper() or "ES"

        explicit = str(self._cfg("font_alias", "") or "").strip()
        candidates: List[str] = []
        if explicit:
            expanded = explicit.replace("{base}", base_family).replace("{initials}", initials)
            candidates.append(expanded.strip())
        candidates.append(f"{initials} Std")
        candidates.append(f"{initials}{len(self._aliases) + 1}")
        candidates.append(self._next_family("Enc"))

        base_lower = base_family.strip().lower()
        for cand in candidates:
            if not cand:
                continue
            lowered = cand.lower()
            if lowered == base_lower or lowered.startswith(base_lower) or base_lower.startswith(lowered):
                continue
            try:
                installed = self.inspector.is_font_available(cand)
            except Exception:
                installed = False
            if installed:
                continue
            self._aliases[base_family] = cand
            return cand

        fallback = self._next_family("Enc")
        self._aliases[base_family] = fallback
        return fallback

    # -- public API used by the encode loop ----------------------------------

    def _resolve(self, base_family: str, bold: bool, italic: bool) -> Optional[str]:
        key = (base_family, bold, italic)
        if key in self._names:
            return self._names[key]

        base_path = self.inspector.find_font_path(base_family, bold=bold, italic=italic)
        effective_family = base_family

        if not base_path:
            # Fall back to the metric-compatible clone so encoding still happens.
            fallback = _map_proprietary_font(base_family)
            if fallback:
                fallback_path = self.inspector.find_font_path(fallback, bold=bold, italic=italic)
                if fallback_path:
                    base_path = fallback_path
                    effective_family = fallback
                    self.warnings.append(
                        f"Font '{base_family}' is not available; using metric-compatible "
                        f"'{fallback}' as the variant-font base."
                    )

        if not base_path:
            self.warnings.append(
                f"Layer E/D skipped for font '{base_family}' (bold={bold}, italic={italic}): "
                "font file not found."
            )
            self._names[key] = None
            return None

        if self.keep_family_name:
            family = effective_family
        else:
            family = self._alias_for(effective_family)

        self._pending[key] = _PendingVariantFont(
            base_path=base_path,
            base_family=effective_family,
            family_name=family,
            bold=bold,
            italic=italic,
        )
        self._names[key] = family
        return family

    def get_e1_font(
        self,
        base_family: str,
        bold: bool,
        italic: bool,
        digit_perm: Optional[Dict[str, str]] = None,
    ) -> Optional[str]:
        if digit_perm:
            self.digit_perm = dict(digit_perm)
        return self._resolve(base_family, bold, italic)

    def get_e2_font(
        self,
        base_family: str,
        bold: bool,
        italic: bool,
        swaps: Any = None,
    ) -> Optional[str]:
        family = self._resolve(base_family, bold, italic)
        if family:
            key = (base_family, bold, italic)
            pending = self._pending.get(key)
            if pending is not None:
                pending.swaps.update(_normalize_swap_pairs(swaps))
        return family

    def get_cipher_font(
        self,
        kind: str,
        base_family: str,
        bold: bool,
        italic: bool,
        char_map: Optional[Dict[str, str]] = None,
    ) -> Optional[str]:
        if char_map:
            if kind == "e3":
                self.e3_cipher = dict(char_map)
            elif kind == "d":
                self.layer_d_cipher = dict(char_map)
        return self._resolve(base_family, bold, italic)

    # -- build & embed --------------------------------------------------------

    def _embed(
        self,
        family_name: str,
        ttf_path: str,
        bold: bool,
        italic: bool,
    ) -> str:
        before_keys = set(self.zip_files.keys())
        ttf_bytes = Path(ttf_path).read_bytes()
        embed_font_in_docx_parts(
            self.zip_files,
            family_name,
            ttf_bytes,
            bold=bold,
            italic=italic,
        )
        after_keys = set(self.zip_files.keys())
        added_parts = sorted(after_keys - before_keys)

        is_first = len(self.embedded_records) == 0
        self.embedded_records.append(
            EmbeddedFontRecord(
                font_family=family_name,
                added_parts=added_parts,
                original_font_table_b64=(
                    base64.b64encode(self._orig_font_table).decode("ascii")
                    if (is_first and self._orig_font_table is not None)
                    else None
                ),
                original_font_table_rels_b64=(
                    base64.b64encode(self._orig_font_table_rels).decode("ascii")
                    if (is_first and self._orig_font_table_rels is not None)
                    else None
                ),
                original_doc_rels_b64=(
                    base64.b64encode(self._orig_doc_rels).decode("ascii")
                    if (is_first and self._orig_doc_rels is not None)
                    else None
                ),
                original_content_types_b64=(
                    base64.b64encode(self._orig_content_types).decode("ascii")
                    if (is_first and self._orig_content_types is not None)
                    else None
                ),
            )
        )
        self.embedded_families.append(family_name)
        return family_name

    def finalize(self) -> List[str]:
        """Build every pending variant face and embed it into the archive."""
        letters = self.letters_cipher or None
        built: List[str] = []

        for key, pending in list(self._pending.items()):
            if key not in self._names or not self._names[key]:
                continue
            if not self.digit_perm and not letters and not pending.swaps:
                continue

            identity = read_font_identity(pending.base_path)
            if self.preserve_identity:
                ps_name = identity.get("ps") or pending.base_family
                full_name = identity.get("full") or pending.base_family
            else:
                ps_name = pending.family_name
                full_name = None

            safe = re.sub(r"[^A-Za-z0-9_-]+", "_", pending.family_name)[:48] or "variant"
            out_ttf = os.path.join(
                self.tmp_dir,
                f"{safe}_{'B' if pending.bold else ''}{'I' if pending.italic else ''}R.ttf",
            )
            try:
                build_composite_variant_font(
                    pending.base_path,
                    pending.family_name,
                    out_ttf,
                    digit_perm=self.digit_perm or None,
                    char_map=letters,
                    swaps=sorted(pending.swaps) or None,
                    preserve_family_name=self.keep_family_name,
                    ps_name=ps_name,
                    full_name=full_name,
                )
            except Exception as exc:  # pragma: no cover - defensive
                self.warnings.append(
                    f"Could not build variant font '{pending.family_name}' from "
                    f"{os.path.basename(pending.base_path)}: {exc}"
                )
                continue

            self._embed(pending.family_name, out_ttf, pending.bold, pending.italic)
            built.append(pending.family_name)

        return built


def _normalize_swap_pairs(swaps: Any) -> Set[Tuple[str, str]]:
    """Coerce any accepted swap record shape into ``{(true_word, stored_word)}``."""
    pairs: Set[Tuple[str, str]] = set()
    if not swaps:
        return pairs
    for item in swaps:
        if isinstance(item, dict):
            orig = item.get("original") or item.get("true_word") or ""
            pois = item.get("substituted") or item.get("stored") or ""
        elif isinstance(item, (tuple, list)) and len(item) >= 2:
            orig, pois = item[0], item[1]
        else:
            orig = getattr(item, "original", "")
            pois = getattr(item, "substituted", "")
        if orig and pois and orig != pois:
            pairs.add((str(orig), str(pois)))
    return pairs




# ---------------------------------------------------------------------------
# Encode Pipeline
# ---------------------------------------------------------------------------


def encode_docx(
    input_path: str,
    output_path: str,
    config: EncodeConfig,
    key_path: Optional[str] = None,
) -> EncodeResult:
    """Encode a .docx/.docm file with Blind Eyes layers without modifying input_path."""
    meta = validate_docx(input_path)
    original_sha256 = _sha256_file(input_path)

    seed = config.seed if config.seed is not None else random.SystemRandom().randint(1, 2**31 - 1)
    rng = random.Random(seed)

    zip_files, original_infos = _read_docx_zip(input_path)
    modified_parts: Set[str] = set()
    part_backups_b64: Dict[str, str] = {}
    warnings: List[str] = []

    if meta["is_docm"]:
        warnings.append(
            "Macro-enabled document (.docm) detected; VBA macros preserved untouched."
        )

    unprotected = {
        "charts": sum(1 for n in zip_files if n.startswith("word/charts/") and n.endswith(".xml")),
        "smartart": sum(1 for n in zip_files if n.startswith("word/diagrams/") and n.endswith(".xml")),
        "ole_embeddings": sum(1 for n in zip_files if n.startswith("word/embeddings/")),
    }
    if any(unprotected.values()):
        warnings.append(
            f"Unprotected embedded elements present (charts={unprotected['charts']}, "
            f"smartart={unprotected['smartart']}, ole={unprotected['ole_embeddings']})."
        )

    if config.layer_d.enabled and not config.layer_d.acknowledge_non_extractable:
        warnings.append(
            "Layer D is enabled without acknowledge_non_extractable=True; running anyway "
            "(gate disabled). Copied text will not match what is displayed."
        )

    target_parts = _get_target_xml_parts(zip_files, config)
    parsed_roots: Dict[str, etree._Element] = {
        part: _parse_xml(zip_files[part]) for part in target_parts
    }

    # Handle tracked_changes_mode == "strip" before indexing runs/text nodes
    if config.scope.tracked_changes_mode == "strip":
        for part_name, root in parsed_roots.items():
            if _strip_tracked_changes(root):
                modified_parts.add(part_name)

    # Track original <w:rPr> snapshots keyed by (part_name, id(run_el))
    rpr_snapshots: Dict[Tuple[str, int], Tuple[etree._Element, str, bool, Optional[str]]] = {}

    def _snapshot_rpr(part_name: str, run_el: etree._Element, run_tag: str = "w:r") -> None:
        key = (part_name, id(run_el))
        if key in rpr_snapshots:
            return
        rpr = run_el.find(W_RPR)
        if rpr is None:
            rpr_snapshots[key] = (run_el, run_tag, False, None)
        else:
            rpr_xml = etree.tostring(rpr, encoding="unicode")
            rpr_snapshots[key] = (run_el, run_tag, True, rpr_xml)

    # Optional Layer E proprietary -> open font switch (Calibri->Carlito, Times->Liberation).
    # Skipped entirely in the default native-font mode so a Times New Roman manuscript
    # keeps rendering Times New Roman.
    open_font_switches: Dict[str, str] = {}
    use_open_font_switch = bool(
        config.layer_e.enabled
        and config.layer_e.switch_to_open_font
        and not config.layer_e.preserve_font_identity
    )
    if use_open_font_switch:
        open_font_switches = _apply_open_font_switch(
            zip_files=zip_files,
            part_backups_b64=part_backups_b64,
            modified_parts=modified_parts,
            parsed_roots=parsed_roots,
            snapshot_rpr_cb=lambda pn, r: _snapshot_rpr(pn, r, "w:r"),
        )

    # Optional metadata clearing
    if config.scope.clear_metadata:
        _clear_doc_metadata(zip_files, part_backups_b64, modified_parts)

    # Resolve styles AFTER any open-font switch
    resolver = StyleResolver(zip_files)

    # Pre-compute total original chars for Layer B token bloat budget
    orig_total_chars = 0
    for root in parsed_roots.values():
        for t_el in root.iter(W_T):
            if t_el.text:
                orig_total_chars += len(t_el.text)
        for mt_el in root.iter(M_T):
            if mt_el.text:
                orig_total_chars += len(mt_el.text)

    max_allowed_total = min(
        int(orig_total_chars * config.layer_b.max_expansion_ratio),
        config.layer_b.max_total_chars,
    )
    budget_remaining = max(0, max_allowed_total - orig_total_chars)
    token_bloat_cap_hit = False

    # Prepare Layer D / E ciphers and derangements deterministically
    digit_perm: Dict[str, str] = {}
    if config.layer_e.enabled and config.layer_e.e1_number_substitution:
        digit_perm = create_digit_derangement(rng)

    approved_e2_swaps: List[WordSwapPair] = (
        [s for s in config.layer_e.e2_approved_swaps if s.enabled]
        if (config.layer_e.enabled and config.layer_e.e2_word_swaps)
        else []
    )

    e3_cipher: Dict[str, str] = {}
    if config.layer_e.enabled and config.layer_e.e3_letter_cipher and config.layer_e.e3_marked_words:
        e3_cipher = create_layer_d_cipher(
            rng,
            style=config.layer_e.e3_cipher_style,
            substitution_rate=config.layer_e.e3_cipher_substitution_rate,
        )

    # A single face cannot carry both a letter cipher (which rewrites the cmap of
    # every letter) and GSUB word swaps (which match on base glyph sequences):
    # the swap lookups would never fire. The cipher wins.
    if approved_e2_swaps and e3_cipher:
        warnings.append(
            "Layer E2 (GSUB word swaps) disabled because E3 letter cipher is active; "
            "a cmap cipher and GSUB word matching cannot share one embedded face."
        )
        approved_e2_swaps = []

    layer_d_active = config.layer_d.enabled
    layer_d_cipher: Dict[str, str] = (
        create_layer_d_cipher(
            rng,
            style=config.layer_d.cipher_style,
            substitution_rate=config.layer_d.cipher_substitution_rate,
        )
        if layer_d_active
        else {}
    )

    # Caches and counters
    scope_exclude_styles = {s.strip().lower() for s in config.scope.exclude_styles}
    layer_e_exclude_styles = {s.strip().lower() for s in config.layer_e.exclude_styles}
    mono_fonts = {f.strip().lower() for f in config.scope.monospace_fonts}
    include_ins = config.scope.tracked_changes_mode != "skip"

    missing_fonts_set: Set[str] = set()
    font_data_cache: Dict[
        Tuple[str, bool, bool],
        Tuple[Dict[str, str], List[str], Set[str], Set[Tuple[str, str]]],
    ] = {}

    e1_all_records: List[Dict[str, Any]] = []
    e2_all_records: List[Dict[str, Any]] = []
    e3_all_records: List[Dict[str, Any]] = []

    text_records_by_el: Dict[Tuple[str, str, int], Tuple[etree._Element, str, bool, Optional[str]]] = {}
    paragraphs_processed = 0
    runs_modified = 0
    equations_modified = 0
    alt_texts_modified = 0
    skipped_rtl_runs = 0
    skipped_excluded_runs = 0
    skipped_caps_runs = 0
    target_matcher = (
        TargetMatcher(
            config.scope.target_phrases,
            expand_chars=config.scope.target_expand_chars,
        )
        if (config.scope.target_only_highlighted and config.scope.target_phrases)
        else None
    )
    target_paragraphs_matched = 0
    target_paragraphs_skipped = 0

    layer_stats: Dict[str, Dict[str, int]] = {
        "layer_a": {"runs_touched": 0},
        "layer_b": {"runs_touched": 0, "chars_added": 0},
        "layer_c": {"runs_touched": 0},
        "layer_d": {"runs_touched": 0},
        "layer_e1": {"runs_touched": 0, "numbers_substituted": 0},
        "layer_e2": {"runs_touched": 0, "words_swapped": 0},
        "layer_e3": {"runs_touched": 0, "words_ciphered": 0},
    }

    with tempfile.TemporaryDirectory(prefix="blindeyes_enc_") as tmp_dir:
        inspector = FontInspector(extra_font_dirs=list(config.extra_font_dirs))
        inspector.extract_embedded_fonts(input_path, tmp_dir)
        variant_mgr = _VariantFontManager(
            inspector,
            zip_files,
            tmp_dir,
            warnings,
            config=config.layer_e,
            digit_perm=digit_perm,
            e3_cipher=e3_cipher,
            layer_d_cipher=layer_d_cipher if layer_d_active else {},
        )

        def _get_font_tables(
            family: str, bold: bool, italic: bool
        ) -> Tuple[Dict[str, str], List[str], Set[str], Set[Tuple[str, str]]]:
            ckey = (family, bold, italic)
            if ckey in font_data_cache:
                return font_data_cache[ckey]
            if not inspector.is_font_available(family):
                missing_fonts_set.add(family)
            homoglyphs = inspector.get_verified_homoglyphs(
                family, bold=bold, italic=italic, strict=config.layer_c.strict_homoglyphs
            )
            ignorables = inspector.get_verified_ignorables(
                family,
                bold=bold,
                italic=italic,
                include_supplemental=config.layer_b.use_supplemental_plane,
            )
            ligatures = inspector.get_ligature_pairs(family, bold=bold, italic=italic)
            kerning = inspector.get_kerning_pairs(family, bold=bold, italic=italic)
            font_data_cache[ckey] = (homoglyphs, ignorables, ligatures, kerning)
            return font_data_cache[ckey]

        # ------------------------------------------------------------------
        # Process each target XML part
        # ------------------------------------------------------------------
        for part_name, root in parsed_roots.items():
            part_modified = False
            is_header_or_footer = bool(re.fullmatch(r"word/(header|footer)\d*\.xml", part_name))
            e_excluded_by_part = is_header_or_footer and (
                "header" in layer_e_exclude_styles or "footer" in layer_e_exclude_styles
            )

            # 1. Process paragraphs & runs
            for p_el in root.iter(W_P):
                if not config.scope.encode_tables and _has_ancestor(p_el, W_TBL):
                    continue
                if not config.scope.encode_textboxes and _has_ancestor(p_el, W_TXBXCONTENT):
                    continue

                _, _, p_is_heading, _ = resolver.resolve_paragraph_style_info(p_el)
                if p_is_heading and not config.scope.encode_headings:
                    continue

                runs = _collect_paragraph_runs(p_el, include_ins=include_ins)
                if not runs:
                    continue

                p_target_intervals: Optional[List[Tuple[int, int, bool]]] = None
                if target_matcher is not None:
                    p_plain = "".join(
                        (t.text or "") for r_el in runs for t in r_el.findall(W_T)
                    )
                    if not target_matcher.matches_text(p_plain):
                        target_paragraphs_skipped += 1
                        continue
                    target_paragraphs_matched += 1
                    p_target_intervals = target_matcher.get_target_intervals(p_plain)

                paragraphs_processed += 1
                p_char_cursor = 0

                for r_el in runs:
                    t_elems = r_el.findall(W_T)
                    if not t_elems:
                        continue

                    run_full_text = "".join(t.text or "" for t in t_elems)
                    rprops = resolver.resolve_run(p_el, r_el)
                    caps_run = bool(rprops.caps or rprops.small_caps)

                    # Font assignment happens per run, so a targeted region is honoured at
                    # run granularity: if any highlighted character falls inside this run,
                    # the whole run is encoded (splitting runs would break reversibility and
                    # re-flow the text).
                    run_targeted = True
                    if p_target_intervals is not None:
                        run_start = p_char_cursor
                        run_end = run_start + len(run_full_text)
                        run_targeted = any(
                            is_tgt and iv_start < run_end and iv_end > run_start
                            for iv_start, iv_end, is_tgt in p_target_intervals
                        )

                    # Scope exclusions: style & monospace
                    if rprops.style_names & scope_exclude_styles:
                        skipped_excluded_runs += 1
                        p_char_cursor += len(run_full_text)
                        continue
                    if (
                        config.scope.exclude_monospace
                        and rprops.font_family.strip().lower() in mono_fonts
                    ):
                        skipped_excluded_runs += 1
                        p_char_cursor += len(run_full_text)
                        continue

                    if not run_full_text.strip():
                        p_char_cursor += len(run_full_text)
                        continue

                    # RTL exclusion
                    if rprops.rtl or is_rtl_text(run_full_text):
                        skipped_rtl_runs += 1
                        p_char_cursor += len(run_full_text)
                        continue

                    homoglyphs, ignorables, ligatures, kerning = _get_font_tables(
                        rprops.font_family, rprops.bold, rprops.italic
                    )

                    e_allowed = (
                        config.layer_e.enabled
                        and not e_excluded_by_part
                        and not (rprops.style_names & layer_e_exclude_styles)
                    )

                    run_touched_a = False
                    run_touched_b = False
                    run_touched_c = False
                    run_touched_d = False
                    run_touched_e1 = False
                    run_touched_e2 = False
                    run_touched_e3 = False
                    run_any_changed = False
                    target_variant_font: Optional[str] = None

                    for t_el in t_elems:
                        orig_text = t_el.text or ""
                        t_start = p_char_cursor
                        t_end = t_start + len(orig_text)
                        p_char_cursor = t_end

                        if not orig_text or not orig_text.strip():
                            continue

                        if p_target_intervals is not None:
                            if run_targeted:
                                segments: List[Tuple[str, bool]] = [(orig_text, False)]
                            else:
                                segments = [(orig_text, True)]
                        else:
                            segments = _split_excluded_words(orig_text, config.scope.exclude_words)
                        new_segments: List[str] = []

                        for seg, is_excl in segments:
                            if is_excl or not seg:
                                new_segments.append(seg)
                                continue

                            cur = seg
                            skip_abc = False

                            # Layer E2: Whole-word swaps (requires GSUB ligature font; skip A/B/C)
                            if e_allowed and approved_e2_swaps:
                                e2_text, e2_recs = apply_e2_swaps(cur, approved_e2_swaps)
                                if e2_recs:
                                    e2_fam = variant_mgr.get_e2_font(
                                        rprops.font_family,
                                        rprops.bold,
                                        rprops.italic,
                                        e2_recs,
                                    )
                                    if e2_fam:
                                        cur = e2_text
                                        e2_all_records.extend(e2_recs)
                                        layer_stats["layer_e2"]["words_swapped"] += len(e2_recs)
                                        run_touched_e2 = True
                                        target_variant_font = e2_fam
                                        skip_abc = True

                            # Layer E3: Marked-word letter cipher (skip A/B/C)
                            if (
                                not skip_abc
                                and e_allowed
                                and not caps_run
                                and e3_cipher
                                and config.layer_e.e3_marked_words
                            ):
                                e3_text, e3_recs = apply_e3_cipher(
                                    cur, config.layer_e.e3_marked_words, e3_cipher
                                )
                                if e3_recs:
                                    e3_fam = variant_mgr.get_cipher_font(
                                        "e3",
                                        rprops.font_family,
                                        rprops.bold,
                                        rprops.italic,
                                        e3_cipher,
                                    )
                                    if e3_fam:
                                        cur = e3_text
                                        e3_all_records.extend(e3_recs)
                                        layer_stats["layer_e3"]["words_ciphered"] += len(e3_recs)
                                        run_touched_e3 = True
                                        target_variant_font = e3_fam
                                        skip_abc = True

                            # Layer E1: Number substitution (compatible with A/B/C on alphabetic words)
                            if not skip_abc and e_allowed and digit_perm:
                                e1_text, e1_recs = apply_e1_numbers(cur, digit_perm)
                                if e1_recs:
                                    e1_fam = variant_mgr.get_e1_font(
                                        rprops.font_family,
                                        rprops.bold,
                                        rprops.italic,
                                        digit_perm,
                                    )
                                    if e1_fam:
                                        cur = e1_text
                                        e1_all_records.extend(e1_recs)
                                        layer_stats["layer_e1"]["numbers_substituted"] += len(e1_recs)
                                        run_touched_e1 = True
                                        target_variant_font = e1_fam

                            # Layer D: non_extractable remapped font (if no Layer E font used).
                            # Runs with w:caps / w:smallCaps are skipped: Word builds the
                            # case-folded small-caps glyph run with system-font metrics, so a
                            # cmap-ciphered run would render true glyphs at cipher advances
                            # (visible width drift). Headings stay plain instead.
                            if caps_run and layer_d_active and target_variant_font is None:
                                skipped_caps_runs += 1
                            if not skip_abc and layer_d_active and not caps_run and target_variant_font is None:
                                d_text, _d_stats = apply_layer_d(
                                    cur, layer_d_cipher, config.layer_d.intensity, rng
                                )
                                if d_text != cur:
                                    d_fam = variant_mgr.get_cipher_font(
                                        "d",
                                        rprops.font_family,
                                        rprops.bold,
                                        rprops.italic,
                                        layer_d_cipher,
                                    )
                                    if d_fam:
                                        cur = d_text
                                        run_touched_d = True
                                        target_variant_font = d_fam
                                        skip_abc = True

                            # Layers A + C + B
                            if not skip_abc:
                                def _inner_transform(chunk: str) -> str:
                                    nonlocal budget_remaining, token_bloat_cap_hit
                                    nonlocal run_touched_b, run_touched_c
                                    out_c = chunk
                                    if config.layer_c.enabled:
                                        v_zw = inspector.get_verified_zero_width(
                                            rprops.font_family, bold=rprops.bold, italic=rprops.italic
                                        )
                                        # Never apply homoglyphs on w:caps / w:smallCaps runs:
                                        # Word's case-folding engine leaves some non-Latin homoglyphs
                                        # lowercase or maps them to visually distinct uppercase glyphs
                                        # (e.g. Cyrillic 'у' -> 'У' instead of Latin 'Y').
                                        eff_homoglyphs = {} if (rprops.caps or rprops.small_caps) else homoglyphs
                                        c_res = apply_layer_c(
                                            out_c,
                                            config.layer_c,
                                            rng,
                                            eff_homoglyphs,
                                            ligatures,
                                            kerning,
                                            is_equation=False,
                                            verified_zero_width=v_zw,
                                        )
                                        if c_res != out_c:
                                            run_touched_c = True
                                            out_c = c_res
                                    if config.layer_b.enabled:
                                        if budget_remaining > 0:
                                            b_res, was_capped = apply_layer_b(
                                                out_c,
                                                config.layer_b,
                                                rng,
                                                ignorables,
                                                ligatures,
                                                kerning,
                                                budget_remaining=budget_remaining,
                                            )
                                            if was_capped:
                                                token_bloat_cap_hit = True
                                            added = max(0, len(b_res) - len(out_c))
                                            if added > 0:
                                                budget_remaining = max(0, budget_remaining - added)
                                                layer_stats["layer_b"]["chars_added"] += added
                                                run_touched_b = True
                                                out_c = b_res
                                        else:
                                            token_bloat_cap_hit = True
                                    return out_c

                                if config.layer_a.enabled:
                                    v_zw_a = inspector.get_verified_zero_width(
                                        rprops.font_family, bold=rprops.bold, italic=rprops.italic
                                    )
                                    glue = next((c for c in v_zw_a if c in ("\u2060", "\uFEFF")), "")
                                    a_res = apply_layer_a(
                                        cur,
                                        config.layer_a,
                                        rng,
                                        inner_transform=_inner_transform,
                                        ligature_pairs=ligatures,
                                        kerning_pairs=kerning,
                                        glue_char=glue,
                                    )
                                    if a_res != cur:
                                        # Check if bidi control characters were actually inserted
                                        if any(
                                            ord(ch) in (0x202A, 0x202B, 0x202C, 0x202D, 0x202E, 0x2066, 0x2067, 0x2068, 0x2069)
                                            for ch in a_res
                                        ):
                                            run_touched_a = True
                                        cur = a_res
                                else:
                                    cur = _inner_transform(cur)

                            new_segments.append(cur)

                        final_text = "".join(new_segments)
                        if final_text != orig_text:
                            had_xs = XML_SPACE in t_el.attrib
                            orig_xs = t_el.get(XML_SPACE)
                            text_records_by_el[(part_name, "w:t", id(t_el))] = (
                                t_el,
                                orig_text,
                                had_xs,
                                orig_xs,
                            )
                            t_el.text = final_text
                            t_el.set(XML_SPACE, "preserve")
                            run_any_changed = True
                            part_modified = True

                    # Apply critical OOXML rPr updates for modified runs
                    if run_any_changed:
                        runs_modified += 1
                        _snapshot_rpr(part_name, r_el, "w:r")
                        rpr = _ensure_rpr(r_el)

                        if target_variant_font and target_variant_font != rprops.font_family:
                            _set_run_font_family(rpr, target_variant_font)
                        if run_touched_e2:
                            _enable_w14_ligatures(rpr)
                        if run_touched_a:
                            # If font was switched to a variant font, reflect that in resolved props
                            eff_props = ResolvedRunProps(
                                font_family=target_variant_font or rprops.font_family,
                                sz=rprops.sz,
                                bold=rprops.bold,
                                italic=rprops.italic,
                                rtl=rprops.rtl,
                                style_names=rprops.style_names,
                                is_heading=rprops.is_heading,
                            )
                            _sync_bidi_cs_props(rpr, eff_props)
                            layer_stats["layer_a"]["runs_touched"] += 1
                        if run_touched_b:
                            layer_stats["layer_b"]["runs_touched"] += 1
                        if run_touched_c:
                            layer_stats["layer_c"]["runs_touched"] += 1
                        if run_touched_d:
                            layer_stats["layer_d"]["runs_touched"] += 1
                        if run_touched_e1:
                            layer_stats["layer_e1"]["runs_touched"] += 1
                        if run_touched_e2:
                            layer_stats["layer_e2"]["runs_touched"] += 1
                        if run_touched_e3:
                            layer_stats["layer_e3"]["runs_touched"] += 1

                        # Suppress red spell-check squiggles on every encoded run
                        _add_no_proof(rpr)

            # 2. Process OMML Equations (<m:oMath> -> <m:r>/<m:t>)
            if target_matcher is None and config.scope.encode_equations and config.layer_c.enabled:
                math_homoglyphs, _, math_ligs, math_kerns = _get_font_tables(
                    "Cambria Math", False, False
                )
                for mr_el in root.iter(M_R):
                    mt_elems = mr_el.findall(M_T)
                    if not mt_elems:
                        continue
                    mr_changed = False
                    for mt_el in mt_elems:
                        orig_mt = mt_el.text or ""
                        if not orig_mt or not orig_mt.strip() or is_rtl_text(orig_mt):
                            continue
                        new_mt = apply_layer_c(
                            orig_mt,
                            config.layer_c,
                            rng,
                            math_homoglyphs,
                            math_ligs,
                            math_kerns,
                            is_equation=True,
                        )
                        if new_mt != orig_mt:
                            had_xs = XML_SPACE in mt_el.attrib
                            orig_xs = mt_el.get(XML_SPACE)
                            text_records_by_el[(part_name, "m:t", id(mt_el))] = (
                                mt_el,
                                orig_mt,
                                had_xs,
                                orig_xs,
                            )
                            mt_el.text = new_mt
                            mt_el.set(XML_SPACE, "preserve")
                            mr_changed = True
                            part_modified = True
                    if mr_changed:
                        equations_modified += 1
                        _snapshot_rpr(part_name, mr_el, "m:r")
                        rpr = _ensure_rpr(mr_el)
                        _add_no_proof(rpr)

            # 3. Optional Image Alt-Text (<wp:docPr descr="..."/>)
            if config.scope.encode_alt_text and (config.layer_c.enabled or config.layer_b.enabled):
                alt_homoglyphs, alt_ignorables, alt_ligs, alt_kerns = _get_font_tables(
                    resolver.minor_font, False, False
                )
                for docpr in root.iter(WP_DOCPR):
                    orig_descr = docpr.get("descr")
                    if not orig_descr or not orig_descr.strip() or is_rtl_text(orig_descr):
                        continue
                    cur_descr = orig_descr
                    if config.layer_c.enabled:
                        cur_descr = apply_layer_c(
                            cur_descr,
                            config.layer_c,
                            rng,
                            alt_homoglyphs,
                            alt_ligs,
                            alt_kerns,
                            is_equation=False,
                        )
                    if config.layer_b.enabled and budget_remaining > 0:
                        b_descr, _ = apply_layer_b(
                            cur_descr,
                            config.layer_b,
                            rng,
                            alt_ignorables,
                            alt_ligs,
                            alt_kerns,
                            budget_remaining=budget_remaining,
                        )
                        added = max(0, len(b_descr) - len(cur_descr))
                        budget_remaining = max(0, budget_remaining - added)
                        cur_descr = b_descr
                    if cur_descr != orig_descr:
                        text_records_by_el[(part_name, "wp:docPr/@descr", id(docpr))] = (
                            docpr,
                            orig_descr,
                            False,
                            None,
                        )
                        docpr.set("descr", cur_descr)
                        alt_texts_modified += 1
                        part_modified = True

            if part_modified:
                modified_parts.add(part_name)

        # ------------------------------------------------------------------
        # Build deterministic KeyFile ordinal maps & serialize modified XML
        # ------------------------------------------------------------------
        text_map: List[TextNodeRecord] = []
        rpr_records: List[RprRecord] = []
        encoded_total_chars = 0

        for part_name, root in parsed_roots.items():
            # Index w:t
            for idx, t_el in enumerate(root.iter(W_T)):
                if t_el.text:
                    encoded_total_chars += len(t_el.text)
                rec = text_records_by_el.get((part_name, "w:t", id(t_el)))
                if rec is not None:
                    _, orig_text, had_xs, orig_xs = rec
                    text_map.append(
                        TextNodeRecord(
                            part_name=part_name,
                            node_type="w:t",
                            index=idx,
                            original_text=orig_text,
                            had_xml_space=had_xs,
                            original_xml_space=orig_xs,
                        )
                    )

            # Index m:t
            for idx, mt_el in enumerate(root.iter(M_T)):
                if mt_el.text:
                    encoded_total_chars += len(mt_el.text)
                rec = text_records_by_el.get((part_name, "m:t", id(mt_el)))
                if rec is not None:
                    _, orig_text, had_xs, orig_xs = rec
                    text_map.append(
                        TextNodeRecord(
                            part_name=part_name,
                            node_type="m:t",
                            index=idx,
                            original_text=orig_text,
                            had_xml_space=had_xs,
                            original_xml_space=orig_xs,
                        )
                    )

            # Index wp:docPr/@descr
            for idx, docpr in enumerate(root.iter(WP_DOCPR)):
                rec = text_records_by_el.get((part_name, "wp:docPr/@descr", id(docpr)))
                if rec is not None:
                    _, orig_text, _, _ = rec
                    text_map.append(
                        TextNodeRecord(
                            part_name=part_name,
                            node_type="wp:docPr/@descr",
                            index=idx,
                            original_text=orig_text,
                        )
                    )

            # Index w:r rPr snapshots
            for idx, r_el in enumerate(root.iter(W_R)):
                snap = rpr_snapshots.get((part_name, id(r_el)))
                if snap is not None:
                    _, rtag, had_rpr, orig_rpr_xml = snap
                    rpr_records.append(
                        RprRecord(
                            part_name=part_name,
                            run_index=idx,
                            run_tag=rtag,
                            had_rpr=had_rpr,
                            original_rpr_xml=orig_rpr_xml,
                        )
                    )

            # Index m:r rPr snapshots
            for idx, mr_el in enumerate(root.iter(M_R)):
                snap = rpr_snapshots.get((part_name, id(mr_el)))
                if snap is not None:
                    _, rtag, had_rpr, orig_rpr_xml = snap
                    rpr_records.append(
                        RprRecord(
                            part_name=part_name,
                            run_index=idx,
                            run_tag=rtag,
                            had_rpr=had_rpr,
                            original_rpr_xml=orig_rpr_xml,
                        )
                    )

            if part_name in modified_parts:
                zip_files[part_name] = _serialize_xml(root)

        # Build every variant face now that the full document (and the complete
        # case-matched word-swap list) is known, then embed it.
        variant_mgr.finalize()

        embedded_records = variant_mgr.embedded_records
        embedded_families = variant_mgr.embedded_families

    if token_bloat_cap_hit:
        warnings.append(
            f"Layer B token bloat cap reached (max_expansion_ratio={config.layer_b.max_expansion_ratio}, "
            f"max_total_chars={config.layer_b.max_total_chars})."
        )
    if skipped_rtl_runs > 0:
        warnings.append(f"Skipped {skipped_rtl_runs} RTL run(s) to preserve bidirectional shaping.")
    if skipped_caps_runs > 0:
        warnings.append(
            f"Left {skipped_caps_runs} w:caps/w:smallCaps run(s) unencoded: Word lays small-caps "
            "text out with system-font metrics, so a cmap cipher there would drift in width."
        )

    # Write encoded .docx
    _write_docx_zip(output_path, zip_files, original_infos, modified_parts)
    encoded_sha256 = _sha256_file(output_path)

    # Generate Layer E substituted answer key
    substitution_map: Dict[str, Any] = {}
    if e1_all_records or e2_all_records or e3_all_records:
        substitution_map = generate_substitution_map(
            e1_all_records, e2_all_records, e3_all_records
        )

    # Save KeyFile if requested
    saved_key_path: Optional[str] = None
    if key_path:
        key_obj = KeyFile(
            seed=seed,
            config=config.model_copy(update={"seed": seed}),
            original_sha256=original_sha256,
            encoded_sha256=encoded_sha256,
            text_map=text_map,
            modified_rpr_records=rpr_records,
            embedded_fonts_added=embedded_records,
            part_backups_b64=part_backups_b64,
            layer_e_metadata=LayerEMetadata(
                digit_perm=digit_perm,
                swaps=[s.model_dump() for s in approved_e2_swaps],
                e1_records=e1_all_records,
                e2_records=e2_all_records,
                e3_records=e3_all_records,
                substitution_map=substitution_map,
                layer_d_cipher=layer_d_cipher,
                open_font_switches=open_font_switches,
            ),
        )
        saved_key_path = save_keyfile(key_obj, key_path)

    machine_view = extract_paragraphs_with_machine_view(input_path, output_path)
    expansion_ratio = (
        round(encoded_total_chars / orig_total_chars, 3) if orig_total_chars > 0 else 1.0
    )

    return EncodeResult(
        input_path=input_path,
        output_path=output_path,
        key_path=saved_key_path,
        seed=seed,
        original_sha256=original_sha256,
        encoded_sha256=encoded_sha256,
        original_char_count=orig_total_chars,
        encoded_char_count=encoded_total_chars,
        expansion_ratio=expansion_ratio,
        paragraphs_processed=paragraphs_processed,
        runs_modified=runs_modified,
        equations_modified=equations_modified,
        alt_texts_modified=alt_texts_modified,
        skipped_rtl_runs=skipped_rtl_runs,
        skipped_excluded_runs=skipped_excluded_runs,
        layer_stats=layer_stats,
        warnings=warnings,
        missing_fonts=sorted(missing_fonts_set),
        unprotected_elements=unprotected,
        token_bloat_cap_hit=token_bloat_cap_hit,
        embedded_fonts=embedded_families,
        open_font_switches=open_font_switches,
        substitution_map=substitution_map,
        machine_view=machine_view,
        targeted_mode=target_matcher is not None,
        target_paragraphs_matched=target_paragraphs_matched,
        target_paragraphs_skipped=target_paragraphs_skipped,
    )


# ---------------------------------------------------------------------------
# Decode Pipeline
# ---------------------------------------------------------------------------


def decode_docx(
    encoded_path: str,
    key_path: str,
    output_path: str,
) -> DecodeResult:
    """Restore an encoded .docx using its KeyFile so every text node and rPr matches the original."""
    validate_docx(encoded_path)
    key = load_keyfile(key_path)
    warnings: List[str] = []

    enc_sha = _sha256_file(encoded_path)
    verified_hash_match = enc_sha == key.encoded_sha256
    if not verified_hash_match:
        warnings.append(
            "Encoded file SHA-256 differs from keyfile (the file may have been resaved); "
            "proceeding with positional restoration."
        )

    zip_files, original_infos = _read_docx_zip(encoded_path)
    modified_parts: Set[str] = set()
    removed_fonts: List[str] = []
    restored_backups: List[str] = []

    # 1. Remove added Layer D/E embedded fonts and restore fontTable/rels/Content_Types
    if key.embedded_fonts_added:
        for rec in key.embedded_fonts_added:
            removed_fonts.append(rec.font_family)
            for added_part in rec.added_parts:
                zip_files.pop(added_part, None)

        first_rec = key.embedded_fonts_added[0]
        restore_pairs = [
            ("word/fontTable.xml", first_rec.original_font_table_b64),
            ("word/_rels/fontTable.xml.rels", first_rec.original_font_table_rels_b64),
            ("word/_rels/document.xml.rels", first_rec.original_doc_rels_b64),
            ("[Content_Types].xml", first_rec.original_content_types_b64),
        ]
        for part_name, b64_data in restore_pairs:
            if b64_data is not None:
                zip_files[part_name] = base64.b64decode(b64_data)
                modified_parts.add(part_name)
            elif part_name in ("word/fontTable.xml", "word/_rels/fontTable.xml.rels"):
                # Did not exist before embedding
                zip_files.pop(part_name, None)

    # 2. Restore auxiliary part backups (styles.xml, theme1.xml, docProps/*)
    for part_name, b64_data in key.part_backups_b64.items():
        zip_files[part_name] = base64.b64decode(b64_data)
        modified_parts.add(part_name)
        restored_backups.append(part_name)

    # 3. Group text_map and modified_rpr_records by part_name
    text_by_part: Dict[str, List[TextNodeRecord]] = {}
    for rec in key.text_map:
        text_by_part.setdefault(rec.part_name, []).append(rec)

    rpr_by_part: Dict[str, List[RprRecord]] = {}
    for rec in key.modified_rpr_records:
        rpr_by_part.setdefault(rec.part_name, []).append(rec)

    parts_to_restore = sorted(set(text_by_part.keys()) | set(rpr_by_part.keys()))
    restored_text_nodes = 0
    restored_rpr_nodes = 0

    for part_name in parts_to_restore:
        if part_name not in zip_files:
            warnings.append(f"Part '{part_name}' referenced in keyfile is missing from encoded .docx.")
            continue

        root = _parse_xml(zip_files[part_name])

        # Restore text nodes & attributes
        t_records = text_by_part.get(part_name, [])
        if t_records:
            wt_nodes = list(root.iter(W_T))
            mt_nodes = list(root.iter(M_T))
            docpr_nodes = list(root.iter(WP_DOCPR))

            for rec in t_records:
                if rec.node_type == "w:t":
                    if 0 <= rec.index < len(wt_nodes):
                        el = wt_nodes[rec.index]
                        el.text = rec.original_text
                        if rec.had_xml_space and rec.original_xml_space is not None:
                            el.set(XML_SPACE, rec.original_xml_space)
                        elif not rec.had_xml_space and XML_SPACE in el.attrib:
                            del el.attrib[XML_SPACE]
                        restored_text_nodes += 1
                    else:
                        warnings.append(f"Index out of range for w:t[{rec.index}] in {part_name}.")
                elif rec.node_type == "m:t":
                    if 0 <= rec.index < len(mt_nodes):
                        el = mt_nodes[rec.index]
                        el.text = rec.original_text
                        if rec.had_xml_space and rec.original_xml_space is not None:
                            el.set(XML_SPACE, rec.original_xml_space)
                        elif not rec.had_xml_space and XML_SPACE in el.attrib:
                            del el.attrib[XML_SPACE]
                        restored_text_nodes += 1
                    else:
                        warnings.append(f"Index out of range for m:t[{rec.index}] in {part_name}.")
                elif rec.node_type == "wp:docPr/@descr":
                    if 0 <= rec.index < len(docpr_nodes):
                        docpr_nodes[rec.index].set("descr", rec.original_text)
                        restored_text_nodes += 1
                    else:
                        warnings.append(f"Index out of range for wp:docPr[{rec.index}] in {part_name}.")

        # Restore <w:rPr> snapshots
        r_records = rpr_by_part.get(part_name, [])
        if r_records:
            wr_nodes = list(root.iter(W_R))
            mr_nodes = list(root.iter(M_R))

            for rec in r_records:
                target_list = wr_nodes if rec.run_tag == "w:r" else mr_nodes
                if 0 <= rec.run_index < len(target_list):
                    run_el = target_list[rec.run_index]
                    existing_rpr = run_el.find(W_RPR)
                    if existing_rpr is not None:
                        run_el.remove(existing_rpr)
                    if rec.had_rpr and rec.original_rpr_xml:
                        restored_rpr = etree.fromstring(
                            rec.original_rpr_xml.encode("utf-8"),
                            parser=XML_PARSER,
                        )
                        run_el.insert(0, restored_rpr)
                    restored_rpr_nodes += 1
                else:
                    warnings.append(
                        f"Index out of range for {rec.run_tag}[{rec.run_index}] in {part_name}."
                    )

        zip_files[part_name] = _serialize_xml(root)
        modified_parts.add(part_name)

    _write_docx_zip(output_path, zip_files, original_infos, modified_parts)

    return DecodeResult(
        encoded_path=encoded_path,
        key_path=key_path,
        output_path=output_path,
        restored_text_nodes=restored_text_nodes,
        restored_rpr_nodes=restored_rpr_nodes,
        removed_embedded_fonts=removed_fonts,
        restored_backup_parts=restored_backups,
        verified_hash_match=verified_hash_match,
        warnings=warnings,
    )
