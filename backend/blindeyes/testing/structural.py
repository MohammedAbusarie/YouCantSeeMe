"""Structural OOXML integrity validator for Blind Eyes.

Verifies that an encoded `.docx` archive:
1. Is a valid ZIP archive with zero CRC/corruption errors.
2. Has well-formed XML across every `.xml` and `.rels` part (parsed via `lxml.etree`).
3. Preserves identical SHA-256 hashes for all binary assets (`word/media/*`,
   `word/embeddings/*`, etc.) and `.rels` parts (with controlled allowances for
   embedded fonts when `allow_added_fonts=True`).
4. Preserves the non-text XML structure (ignoring expected Blind Eyes mutations
   such as `w:t`/`m:t` text, `xml:space="preserve"`, `w:noProof`, `w:rFonts/@w:cs`,
   `w:szCs`, `w:bCs`, `w:iCs`, and Layer D/E font references when `allow_added_fonts=True`).
5. Does NOT inject hidden prompt/instruction text (`w:vanish`, `w:webHidden`,
   white-on-white text runs, or microscopic <=1pt runs).
"""

from __future__ import annotations

import copy
import hashlib
import zipfile
from typing import Dict, List, Optional, Set, Tuple

from lxml import etree
from pydantic import BaseModel, Field

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
XML_NS = "http://www.w3.org/XML/1998/namespace"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"

W_T = f"{{{W_NS}}}t"
W_DEL_TEXT = f"{{{W_NS}}}delText"
M_T = f"{{{M_NS}}}t"
XML_SPACE = f"{{{XML_NS}}}space"

W_R = f"{{{W_NS}}}r"
W_P = f"{{{W_NS}}}p"
W_RPR = f"{{{W_NS}}}rPr"
W_NO_PROOF = f"{{{W_NS}}}noProof"
W_RFONTS = f"{{{W_NS}}}rFonts"
W_CS_ATTR = f"{{{W_NS}}}cs"
W_SZ_CS = f"{{{W_NS}}}szCs"
W_B_CS = f"{{{W_NS}}}bCs"
W_I_CS = f"{{{W_NS}}}iCs"
W_VANISH = f"{{{W_NS}}}vanish"
W_WEB_HIDDEN = f"{{{W_NS}}}webHidden"
W_COLOR = f"{{{W_NS}}}color"
W_SZ = f"{{{W_NS}}}sz"
W_VAL = f"{{{W_NS}}}val"
W_EMBED_TTF = f"{{{W_NS}}}embedTrueTypeFonts"
A_NS = "http://schemas.openxmlformats.org/drawingml/2006/main"
A_LATIN = f"{{{A_NS}}}latin"
A_CS = f"{{{A_NS}}}cs"
A_EA = f"{{{A_NS}}}ea"

TEXT_TAGS = {W_T, M_T, W_DEL_TEXT}
IGNORED_RPR_CHILDREN = {W_NO_PROOF, W_SZ_CS, W_B_CS, W_I_CS}
WHITE_COLORS = {"FFFFFF", "FEFEFE", "FDFDFD", "WHITE"}

FONT_REL_TYPES = {
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/fontTable",
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/font",
}


# ---------------------------------------------------------------------------
# Pydantic report models
# ---------------------------------------------------------------------------


class StructuralDiffItem(BaseModel):
    """A single unexpected structural difference in an XML part."""

    part_name: str
    path: str
    kind: str = Field(description="e.g. 'missing_part', 'extra_part', 'tag_mismatch', 'attr_mismatch', 'child_count'")
    detail: str


class StructuralReport(BaseModel):
    """Structured OOXML structural integrity validation report."""

    passed: bool
    valid_zip: bool
    xml_errors: List[str] = Field(default_factory=list)
    binary_asset_mismatches: List[str] = Field(default_factory=list)
    rels_mismatches: List[str] = Field(default_factory=list)
    structural_diffs: List[StructuralDiffItem] = Field(default_factory=list)
    hidden_text_violations: List[str] = Field(default_factory=list)
    checked_parts_count: int = 0
    binary_assets_verified: int = 0


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _is_xml_part(name: str) -> bool:
    lower = name.lower()
    return lower.endswith(".xml") or lower.endswith(".rels")


def _is_binary_asset(name: str) -> bool:
    lower = name.lower()
    if _is_xml_part(lower):
        return False
    return True


def _is_font_related_part(name: str) -> bool:
    lower = name.lower()
    return (
        lower.startswith("word/fonts/")
        or lower == "word/fonttable.xml"
        or lower == "word/_rels/fonttable.xml.rels"
        or lower == "[content_types].xml"
    )


def _short_tag(tag: str) -> str:
    if isinstance(tag, str) and tag.startswith("{"):
        ns, local = tag[1:].split("}", 1)
        if ns == W_NS:
            return f"w:{local}"
        if ns == M_NS:
            return f"m:{local}"
        return local
    return str(tag)


def _normalize_element(elem: etree._Element, allow_added_fonts: bool) -> None:
    """Normalize an XML subtree in-place so expected Blind Eyes edits are ignored."""
    # Recurse bottom-up
    for child in list(elem):
        if not isinstance(child.tag, str):
            # Ignore XML comments / processing instructions in structural diff
            elem.remove(child)
            continue
        _normalize_element(child, allow_added_fonts=allow_added_fonts)

    tag = elem.tag

    # 1. Ignore text inside w:t, m:t, w:delText and xml:space="preserve"
    if tag in TEXT_TAGS:
        elem.text = None
        if XML_SPACE in elem.attrib:
            del elem.attrib[XML_SPACE]
    else:
        # Ignore pure whitespace text/tail formatting differences
        if elem.text is not None and not elem.text.strip():
            elem.text = None
    if elem.tail is not None and not elem.tail.strip():
        elem.tail = None

    # 2. Ignore w:rFonts/@w:cs (and all w:rFonts attrs + theme font switches if allow_added_fonts=True)
    if tag == W_RFONTS:
        if allow_added_fonts:
            elem.attrib.clear()
        elif W_CS_ATTR in elem.attrib:
            del elem.attrib[W_CS_ATTR]

    if allow_added_fonts and tag in (A_LATIN, A_CS, A_EA):
        if "typeface" in elem.attrib:
            del elem.attrib["typeface"]

    if allow_added_fonts:
        for child in list(elem):
            if child.tag == W_EMBED_TTF:
                elem.remove(child)

    # 3. Inside w:rPr, strip w:noProof, w:szCs, w:bCs, w:iCs, and empty w:rFonts
    if tag == W_RPR:
        for child in list(elem):
            if child.tag in IGNORED_RPR_CHILDREN:
                elem.remove(child)
            elif child.tag == W_RFONTS and not child.attrib and len(child) == 0:
                elem.remove(child)

    # 4. Remove empty w:rPr left behind by stripping ignored children
    for child in list(elem):
        if child.tag == W_RPR and not child.attrib and len(child) == 0:
            elem.remove(child)


def _diff_trees(
    orig: etree._Element,
    enc: etree._Element,
    part_name: str,
    path: str,
    allow_added_fonts: bool,
    diffs: List[StructuralDiffItem],
    max_diffs: int = 100,
) -> None:
    """Recursively compare two normalized XML trees."""
    if len(diffs) >= max_diffs:
        return

    if orig.tag != enc.tag:
        diffs.append(
            StructuralDiffItem(
                part_name=part_name,
                path=path,
                kind="tag_mismatch",
                detail=f"Expected {_short_tag(orig.tag)}, got {_short_tag(enc.tag)}",
            )
        )
        return

    # Compare attributes
    orig_attrs = dict(orig.attrib)
    enc_attrs = dict(enc.attrib)
    if orig_attrs != enc_attrs:
        missing_keys = sorted(set(orig_attrs) - set(enc_attrs))
        extra_keys = sorted(set(enc_attrs) - set(orig_attrs))
        changed_keys = sorted(
            k for k in (set(orig_attrs) & set(enc_attrs)) if orig_attrs[k] != enc_attrs[k]
        )
        diffs.append(
            StructuralDiffItem(
                part_name=part_name,
                path=path,
                kind="attr_mismatch",
                detail=(
                    f"missing={missing_keys}, extra={extra_keys}, "
                    f"changed={[(k, orig_attrs[k], enc_attrs[k]) for k in changed_keys]}"
                ),
            )
        )

    orig_children = list(orig)
    enc_children = list(enc)

    # When allow_added_fonts=True (Layer D/E), runs inside a paragraph may be split
    # so that specific words/numbers use the embedded font. Collapse consecutive pure
    # text runs (w:r containing only w:rPr / w:t) inside w:p for comparison.
    if allow_added_fonts and orig.tag == W_P:
        orig_children = _collapse_text_runs(orig_children)
        enc_children = _collapse_text_runs(enc_children)

    if len(orig_children) != len(enc_children):
        orig_tags = [_short_tag(c.tag) for c in orig_children[:10]]
        enc_tags = [_short_tag(c.tag) for c in enc_children[:10]]
        diffs.append(
            StructuralDiffItem(
                part_name=part_name,
                path=path,
                kind="child_count",
                detail=(
                    f"Expected {len(orig_children)} children ({orig_tags}), "
                    f"got {len(enc_children)} ({enc_tags})"
                ),
            )
        )
        return

    for idx, (oc, ec) in enumerate(zip(orig_children, enc_children)):
        child_path = f"{path}/{_short_tag(oc.tag)}[{idx}]"
        _diff_trees(oc, ec, part_name, child_path, allow_added_fonts, diffs, max_diffs)


def _is_pure_text_run(elem: etree._Element) -> bool:
    if elem.tag != W_R:
        return False
    for ch in elem:
        if ch.tag not in (W_RPR, W_T):
            return False
    return True


def _collapse_text_runs(children: List[etree._Element]) -> List[etree._Element]:
    """Collapse consecutive pure-text `w:r` elements into a single placeholder run."""
    collapsed: List[etree._Element] = []
    prev_was_text_run = False
    for ch in children:
        if _is_pure_text_run(ch):
            if not prev_was_text_run:
                placeholder = etree.Element(W_R)
                collapsed.append(placeholder)
                prev_was_text_run = True
        else:
            collapsed.append(ch)
            prev_was_text_run = False
    return collapsed


def _validate_rels_with_added_fonts(orig_bytes: bytes, enc_bytes: bytes) -> Optional[str]:
    """Allow added font/fontTable relationships in `.rels` when `allow_added_fonts=True`."""
    try:
        orig_root = etree.fromstring(orig_bytes)
        enc_root = etree.fromstring(enc_bytes)
    except etree.XMLSyntaxError as exc:
        return f"Malformed rels XML: {exc}"

    orig_rels: Set[Tuple[str, str, str]] = set()
    for rel in orig_root.findall(f"{{{REL_NS}}}Relationship"):
        orig_rels.add(
            (rel.get("Type", ""), rel.get("Target", ""), rel.get("TargetMode", ""))
        )

    enc_rels: Set[Tuple[str, str, str]] = set()
    for rel in enc_root.findall(f"{{{REL_NS}}}Relationship"):
        enc_rels.add(
            (rel.get("Type", ""), rel.get("Target", ""), rel.get("TargetMode", ""))
        )

    missing = orig_rels - enc_rels
    if missing:
        return f"Missing original relationships: {sorted(missing)}"

    extra = enc_rels - orig_rels
    disallowed_extra = [r for r in extra if r[0] not in FONT_REL_TYPES]
    if disallowed_extra:
        return f"Unexpected added non-font relationships: {disallowed_extra}"

    return None


def _count_hidden_runs(root: etree._Element) -> Dict[str, int]:
    """Count potentially invisible runs runs in an XML part."""
    counts = {"vanish": 0, "webHidden": 0, "white_text": 0, "tiny_font": 0}
    for run in root.iter(W_R):
        # Only inspect runs that actually contain non-empty text
        run_text = "".join(t.text or "" for t in run.iter(W_T))
        if not run_text.strip():
            continue

        rpr = run.find(W_RPR)
        if rpr is None:
            continue

        vanish = rpr.find(W_VANISH)
        if vanish is not None and vanish.get(W_VAL, "1").lower() not in ("0", "false"):
            counts["vanish"] += 1

        web_hidden = rpr.find(W_WEB_HIDDEN)
        if web_hidden is not None and web_hidden.get(W_VAL, "1").lower() not in ("0", "false"):
            counts["webHidden"] += 1

        color = rpr.find(W_COLOR)
        if color is not None:
            val = color.get(W_VAL, "").strip().upper()
            if val in WHITE_COLORS:
                counts["white_text"] += 1

        sz = rpr.find(W_SZ)
        if sz is not None:
            try:
                # w:sz is in half-points; <= 2 means <= 1pt
                if int(sz.get(W_VAL, "20")) <= 2:
                    counts["tiny_font"] += 1
            except ValueError:
                pass

    return counts


# ---------------------------------------------------------------------------
# Public validation API
# ---------------------------------------------------------------------------


def validate_structural_integrity(
    original_docx: str,
    encoded_docx: str,
    allow_added_fonts: bool = False,
) -> StructuralReport:
    """Validate ZIP, XML, binary asset hashes, structure, and absence of invisible runs.

    Args:
        original_docx: Path to the original `.docx` file.
        encoded_docx: Path to the encoded `.docx` file.
        allow_added_fonts: Set True when Layer D or Layer E embedded fonts are used.
    """
    xml_errors: List[str] = []
    binary_mismatches: List[str] = []
    rels_mismatches: List[str] = []
    structural_diffs: List[StructuralDiffItem] = []
    hidden_violations: List[str] = []

    # 1. Verify encoded_docx is a valid ZIP archive
    try:
        with zipfile.ZipFile(encoded_docx, "r") as enc_zf:
            bad_member = enc_zf.testzip()
            if bad_member is not None:
                return StructuralReport(
                    passed=False,
                    valid_zip=False,
                    xml_errors=[f"Corrupt ZIP member: {bad_member}"],
                )
            enc_files: Dict[str, bytes] = {
                name: enc_zf.read(name) for name in enc_zf.namelist()
            }
    except (zipfile.BadZipFile, OSError) as exc:
        return StructuralReport(
            passed=False,
            valid_zip=False,
            xml_errors=[f"Invalid ZIP archive: {exc}"],
        )

    with zipfile.ZipFile(original_docx, "r") as orig_zf:
        orig_files: Dict[str, bytes] = {
            name: orig_zf.read(name) for name in orig_zf.namelist()
        }

    # 2. Verify every XML/rels part in encoded parses cleanly with lxml
    enc_parsed: Dict[str, etree._Element] = {}
    orig_parsed: Dict[str, etree._Element] = {}

    for name, data in enc_files.items():
        if _is_xml_part(name):
            try:
                enc_parsed[name] = etree.fromstring(data)
            except etree.XMLSyntaxError as exc:
                xml_errors.append(f"{name}: {exc}")

    for name, data in orig_files.items():
        if _is_xml_part(name):
            try:
                orig_parsed[name] = etree.fromstring(data)
            except etree.XMLSyntaxError as exc:
                xml_errors.append(f"[original] {name}: {exc}")

    # 3. Check part inventory (missing / extra parts)
    orig_names = set(orig_files.keys())
    enc_names = set(enc_files.keys())

    for missing in sorted(orig_names - enc_names):
        structural_diffs.append(
            StructuralDiffItem(
                part_name=missing,
                path="/",
                kind="missing_part",
                detail=f"Part {missing} present in original but missing in encoded",
            )
        )

    for extra in sorted(enc_names - orig_names):
        if allow_added_fonts and _is_font_related_part(extra):
            continue
        structural_diffs.append(
            StructuralDiffItem(
                part_name=extra,
                path="/",
                kind="extra_part",
                detail=f"Unexpected extra part {extra} in encoded archive",
            )
        )

    # 4. Verify SHA-256 hashes of all binary assets (word/media/*, embeddings, etc.)
    binary_verified = 0
    for name in sorted(orig_names & enc_names):
        if _is_binary_asset(name):
            if allow_added_fonts and name.lower().startswith("word/fonts/"):
                continue
            binary_verified += 1
            if _sha256(orig_files[name]) != _sha256(enc_files[name]):
                binary_mismatches.append(
                    f"{name}: SHA-256 mismatch (orig={_sha256(orig_files[name])[:12]}, "
                    f"enc={_sha256(enc_files[name])[:12]})"
                )

    # 5. Verify `.rels` parts
    for name in sorted(orig_names & enc_names):
        if not name.lower().endswith(".rels"):
            continue
        if _sha256(orig_files[name]) == _sha256(enc_files[name]):
            continue
        if allow_added_fonts and name.lower() in (
            "word/_rels/document.xml.rels",
            "word/_rels/fonttable.xml.rels",
        ):
            err = _validate_rels_with_added_fonts(orig_files[name], enc_files[name])
            if err:
                rels_mismatches.append(f"{name}: {err}")
        else:
            rels_mismatches.append(f"{name}: SHA-256 mismatch")

    # 6. Diff non-text XML structure & check invisible runs injections
    checked_parts = 0
    for name in sorted(orig_names & enc_names):
        if not name.lower().endswith(".xml"):
            continue
        if name not in orig_parsed or name not in enc_parsed:
            continue
        if allow_added_fonts and _is_font_related_part(name):
            continue

        checked_parts += 1

        # 6a. Hidden prompt/instruction text check (no newly injected vanish/white/tiny runs)
        orig_hidden = _count_hidden_runs(orig_parsed[name])
        enc_hidden = _count_hidden_runs(enc_parsed[name])
        for key, enc_val in enc_hidden.items():
            orig_val = orig_hidden.get(key, 0)
            if enc_val > orig_val:
                hidden_violations.append(
                    f"{name}: newly injected {key} runs ({orig_val} -> {enc_val})"
                )

        # 6b. Structural XML tree diff (on normalized deep copies)
        orig_copy = copy.deepcopy(orig_parsed[name])
        enc_copy = copy.deepcopy(enc_parsed[name])
        _normalize_element(orig_copy, allow_added_fonts=allow_added_fonts)
        _normalize_element(enc_copy, allow_added_fonts=allow_added_fonts)

        _diff_trees(
            orig_copy,
            enc_copy,
            part_name=name,
            path=f"/{_short_tag(orig_copy.tag)}",
            allow_added_fonts=allow_added_fonts,
            diffs=structural_diffs,
        )

    passed = (
        not xml_errors
        and not binary_mismatches
        and not rels_mismatches
        and not structural_diffs
        and not hidden_violations
    )

    return StructuralReport(
        passed=passed,
        valid_zip=True,
        xml_errors=xml_errors,
        binary_asset_mismatches=binary_mismatches,
        rels_mismatches=rels_mismatches,
        structural_diffs=structural_diffs,
        hidden_text_violations=hidden_violations,
        checked_parts_count=checked_parts,
        binary_assets_verified=binary_verified,
    )
