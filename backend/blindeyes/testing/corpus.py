"""11-document regression corpus generator for Blind Eyes.

Generates deterministic, OOXML-valid `.docx` document fixtures covering:
  01. Basic Calibri OS document (numbers + CS terms)
  02. Complex tables (merged cells, shading) and numbered/bulleted lists
  03. Headers, footers, PAGE/NUMPAGES field codes, and OOXML footnotes
  04. Two-column justified layout with hyphenation, widow/orphan, keep-with-next
  05. Text boxes (`mc:AlternateContent` + `w:txbxContent`) + embedded PNG + alt-text
  06. Native Word OMML math equations (`m:oMath` / `m:t`) in Cambria / Cambria Math
  07. Code blocks in `Consolas` monospace and `Code` style (must remain excluded)
  08. Mixed Arabic (RTL) and English (LTR) bilingual document
  09. Mixed fonts, small caps, all caps, super/subscript, highlights, split runs, ligatures, kerning
  10. Long 22-page university document (performance & multi-page visual fidelity)
  11. Open-font (Carlito / Liberation Sans) document tailored for Layer E1/E2 + PDF export
"""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from typing import Callable, Dict, List, Tuple

import docx
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_COLOR_INDEX
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Pt, RGBColor
from lxml import etree
from PIL import Image, ImageDraw

W_NS = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
M_NS = "http://schemas.openxmlformats.org/officeDocument/2006/math"
REL_NS = "http://schemas.openxmlformats.org/package/2006/relationships"
CT_NS = "http://schemas.openxmlformats.org/package/2006/content-types"


# ---------------------------------------------------------------------------
# Low-level OOXML helpers
# ---------------------------------------------------------------------------


def _set_run_font(run, font_name: str, size_pt: float | None = None, bold: bool = False, italic: bool = False) -> None:
    run.font.name = font_name
    rpr = run._r.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), font_name)
    rfonts.set(qn("w:hAnsi"), font_name)
    rfonts.set(qn("w:cs"), font_name)
    if size_pt is not None:
        run.font.size = Pt(size_pt)
    if bold:
        run.bold = True
    if italic:
        run.italic = True


def _set_default_font(doc: docx.Document, font_name: str, size_pt: float = 11.0) -> None:
    normal = doc.styles["Normal"]
    normal.font.name = font_name
    normal.font.size = Pt(size_pt)
    rpr = normal.element.get_or_add_rPr()
    rfonts = rpr.find(qn("w:rFonts"))
    if rfonts is None:
        rfonts = OxmlElement("w:rFonts")
        rpr.insert(0, rfonts)
    rfonts.set(qn("w:ascii"), font_name)
    rfonts.set(qn("w:hAnsi"), font_name)
    rfonts.set(qn("w:cs"), font_name)


def _shade_cell(cell, fill_hex: str) -> None:
    tcpr = cell._tc.get_or_add_tcPr()
    shd = parse_xml(f'<w:shd {nsdecls("w")} w:val="clear" w:color="auto" w:fill="{fill_hex}"/>')
    tcpr.append(shd)


def _add_field(paragraph, field_code: str, font_name: str = "Calibri", size_pt: float = 9.0) -> None:
    """Append a Word field code (e.g. PAGE, NUMPAGES) to a paragraph."""
    r_begin = paragraph.add_run()
    _set_run_font(r_begin, font_name, size_pt)
    fld_begin = OxmlElement("w:fldChar")
    fld_begin.set(qn("w:fldCharType"), "begin")
    r_begin._r.append(fld_begin)

    r_instr = paragraph.add_run()
    _set_run_font(r_instr, font_name, size_pt)
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = f" {field_code} "
    r_instr._r.append(instr)

    r_sep = paragraph.add_run()
    _set_run_font(r_sep, font_name, size_pt)
    fld_sep = OxmlElement("w:fldChar")
    fld_sep.set(qn("w:fldCharType"), "separate")
    r_sep._r.append(fld_sep)

    r_val = paragraph.add_run("1")
    _set_run_font(r_val, font_name, size_pt)

    r_end = paragraph.add_run()
    _set_run_font(r_end, font_name, size_pt)
    fld_end = OxmlElement("w:fldChar")
    fld_end.set(qn("w:fldCharType"), "end")
    r_end._r.append(fld_end)


def _add_footnote_reference(paragraph, footnote_id: int) -> None:
    """Insert a `w:footnoteReference` run into a paragraph."""
    run = paragraph.add_run()
    rpr = run._r.get_or_add_rPr()
    vert = OxmlElement("w:vertAlign")
    vert.set(qn("w:val"), "superscript")
    rpr.append(vert)
    ref = OxmlElement("w:footnoteReference")
    ref.set(qn("w:id"), str(footnote_id))
    run._r.append(ref)


def _inject_footnotes_part(docx_path: Path, footnotes: List[Tuple[int, str]]) -> None:
    """Inject a valid `word/footnotes.xml` part + relationship + content type into a saved `.docx`."""
    fn_root = etree.Element(f"{{{W_NS}}}footnotes", nsmap={"w": W_NS})

    # Standard separator & continuationSeparator footnotes (-1 and 0)
    for special_id, special_type, child_tag in [
        ("-1", "separator", "separator"),
        ("0", "continuationSeparator", "continuationSeparator"),
    ]:
        fn = etree.SubElement(
            fn_root,
            f"{{{W_NS}}}footnote",
            {f"{{{W_NS}}}type": special_type, f"{{{W_NS}}}id": special_id},
        )
        p = etree.SubElement(fn, f"{{{W_NS}}}p")
        r = etree.SubElement(p, f"{{{W_NS}}}r")
        etree.SubElement(r, f"{{{W_NS}}}{child_tag}")

    for fn_id, text in footnotes:
        fn = etree.SubElement(fn_root, f"{{{W_NS}}}footnote", {f"{{{W_NS}}}id": str(fn_id)})
        p = etree.SubElement(fn, f"{{{W_NS}}}p")
        r_ref = etree.SubElement(p, f"{{{W_NS}}}r")
        rpr = etree.SubElement(r_ref, f"{{{W_NS}}}rPr")
        vert = etree.SubElement(rpr, f"{{{W_NS}}}vertAlign")
        vert.set(f"{{{W_NS}}}val", "superscript")
        etree.SubElement(r_ref, f"{{{W_NS}}}footnoteRef")

        r_txt = etree.SubElement(p, f"{{{W_NS}}}r")
        rpr2 = etree.SubElement(r_txt, f"{{{W_NS}}}rPr")
        sz = etree.SubElement(rpr2, f"{{{W_NS}}}sz")
        sz.set(f"{{{W_NS}}}val", "18")
        t = etree.SubElement(r_txt, f"{{{W_NS}}}t")
        t.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        t.text = f" {text}"

    footnotes_xml = etree.tostring(fn_root, xml_declaration=True, encoding="UTF-8", standalone=True)

    with zipfile.ZipFile(docx_path, "r") as zin:
        items = {name: zin.read(name) for name in zin.namelist()}

    # Update word/_rels/document.xml.rels
    rels_root = etree.fromstring(items["word/_rels/document.xml.rels"])
    existing_ids = {el.get("Id") for el in rels_root.findall(f"{{{REL_NS}}}Relationship")}
    new_rid = "rIdFootnotes1"
    while new_rid in existing_ids:
        new_rid += "x"
    etree.SubElement(
        rels_root,
        f"{{{REL_NS}}}Relationship",
        {
            "Id": new_rid,
            "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes",
            "Target": "footnotes.xml",
        },
    )
    items["word/_rels/document.xml.rels"] = etree.tostring(
        rels_root, xml_declaration=True, encoding="UTF-8", standalone=True
    )

    # Update [Content_Types].xml
    ct_root = etree.fromstring(items["[Content_Types].xml"])
    has_fn_ct = any(
        el.get("PartName") == "/word/footnotes.xml"
        for el in ct_root.findall(f"{{{CT_NS}}}Override")
    )
    if not has_fn_ct:
        etree.SubElement(
            ct_root,
            f"{{{CT_NS}}}Override",
            {
                "PartName": "/word/footnotes.xml",
                "ContentType": "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml",
            },
        )
    items["[Content_Types].xml"] = etree.tostring(
        ct_root, xml_declaration=True, encoding="UTF-8", standalone=True
    )

    items["word/footnotes.xml"] = footnotes_xml

    with zipfile.ZipFile(docx_path, "w", compression=zipfile.ZIP_DEFLATED) as zout:
        for name, data in items.items():
            zout.writestr(name, data)


def _generate_diagram_png() -> bytes:
    """Generate a clean process-state diagram PNG in memory via Pillow."""
    img = Image.new("RGB", (560, 220), color=(250, 252, 255))
    draw = ImageDraw.Draw(img)

    # Outer border
    draw.rectangle([2, 2, 557, 217], outline=(40, 75, 130), width=2)
    draw.text((170, 12), "OS Process State Transition Diagram", fill=(20, 40, 80))

    boxes = [
        (30, 80, 130, 130, "NEW", (225, 240, 255)),
        (170, 80, 270, 130, "READY", (220, 248, 225)),
        (310, 80, 410, 130, "RUNNING", (255, 240, 210)),
        (445, 80, 540, 130, "EXIT", (250, 225, 225)),
        (240, 155, 345, 200, "WAITING", (240, 230, 255)),
    ]
    for x0, y0, x1, y1, label, fill in boxes:
        draw.rectangle([x0, y0, x1, y1], fill=fill, outline=(40, 75, 130), width=2)
        draw.text((x0 + 18, y0 + 18), label, fill=(15, 25, 45))

    # Arrows
    draw.line([(130, 105), (170, 105)], fill=(40, 75, 130), width=2)
    draw.line([(270, 105), (310, 105)], fill=(40, 75, 130), width=2)
    draw.line([(410, 105), (445, 105)], fill=(40, 75, 130), width=2)
    draw.line([(360, 130), (320, 155)], fill=(40, 75, 130), width=2)
    draw.line([(240, 175), (220, 130)], fill=(40, 75, 130), width=2)

    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _append_textbox_paragraph(doc: docx.Document, title: str, body: str, shape_id: int = 101) -> None:
    """Append a paragraph containing an `mc:AlternateContent` text box with `w:txbxContent`."""
    p = doc.add_paragraph()
    alt_xml = f"""
    <w:r
        xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
        xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"
        xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
        xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
        xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape"
        xmlns:v="urn:schemas-microsoft-com:vml">
      <mc:AlternateContent>
        <mc:Choice Requires="wps">
          <w:drawing>
            <wp:inline distT="0" distB="0" distL="0" distR="0">
              <wp:extent cx="4572000" cy="1143000"/>
              <wp:docPr id="{shape_id}" name="ExamNoteBox{shape_id}"/>
              <a:graphic>
                <a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
                  <wps:wsp>
                    <wps:cNvSpPr txBox="1"/>
                    <wps:spPr>
                      <a:xfrm>
                        <a:off x="0" y="0"/>
                        <a:ext cx="4572000" cy="1143000"/>
                      </a:xfrm>
                      <a:prstGeom prst="rect"><a:avLst/></a:prstGeom>
                      <a:solidFill><a:srgbClr val="F2F6FC"/></a:solidFill>
                      <a:ln w="12700"><a:solidFill><a:srgbClr val="2B579A"/></a:solidFill></a:ln>
                    </wps:spPr>
                    <wps:txbx>
                      <w:txbxContent>
                        <w:p>
                          <w:r>
                            <w:rPr><w:b/><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/></w:rPr>
                            <w:t>{title}</w:t>
                          </w:r>
                        </w:p>
                        <w:p>
                          <w:r>
                            <w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/></w:rPr>
                            <w:t>{body}</w:t>
                          </w:r>
                        </w:p>
                      </w:txbxContent>
                    </wps:txbx>
                    <wps:bodyPr lIns="91440" tIns="45720" rIns="91440" bIns="45720" wrap="square"/>
                  </wps:wsp>
                </a:graphicData>
              </a:graphic>
            </wp:inline>
          </w:drawing>
        </mc:Choice>
        <mc:Fallback>
          <w:pict>
            <v:rect id="FallbackBox{shape_id}" style="width:360pt;height:90pt" fillcolor="#F2F6FC" strokecolor="#2B579A">
              <v:textbox>
                <w:txbxContent>
                  <w:p>
                    <w:r>
                      <w:rPr><w:b/><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/></w:rPr>
                      <w:t>{title}</w:t>
                    </w:r>
                  </w:p>
                  <w:p>
                    <w:r>
                      <w:rPr><w:rFonts w:ascii="Calibri" w:hAnsi="Calibri"/></w:rPr>
                      <w:t>{body}</w:t>
                    </w:r>
                  </w:p>
                </w:txbxContent>
              </v:textbox>
            </v:rect>
          </w:pict>
        </mc:Fallback>
      </mc:AlternateContent>
    </w:r>
    """
    p._p.append(parse_xml(alt_xml))


def _append_omml_equation(doc: docx.Document, omath_inner_xml: str) -> None:
    """Append a display OMML equation (`m:oMathPara` / `m:oMath`) to the document."""
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    omml = f"""
    <m:oMathPara
        xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"
        xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">
      <m:oMath>
        {omath_inner_xml}
      </m:oMath>
    </m:oMathPara>
    """
    p._p.append(parse_xml(omml))


def _omml_run(text: str) -> str:
    return (
        "<m:r>"
        '<w:rPr><w:rFonts w:ascii="Cambria Math" w:hAnsi="Cambria Math"/></w:rPr>'
        f"<m:t>{text}</m:t>"
        "</m:r>"
    )


# ---------------------------------------------------------------------------
# Individual corpus document builders
# ---------------------------------------------------------------------------


def build_01_basic_exam_calibri(path: Path) -> None:
    """01: Standard OS document in Calibri with questions, numbers, and CS terms."""
    doc = docx.Document()
    _set_default_font(doc, "Calibri", 11)

    h = doc.add_heading("CS301 Operating Systems — Midterm Examination", level=1)
    for run in h.runs:
        _set_run_font(run, "Calibri", 16, bold=True)

    meta = doc.add_paragraph("Duration: 90 minutes | Total Marks: 100 | Closed Book Examination")
    meta.runs[0].italic = True

    questions = [
        (
            "Question 1 (20 marks): CPU Scheduling Policies",
            "Compare preemptive Shortest Job First (SJF) scheduling with non-preemptive First-Come First-Served (FCFS) scheduling. "
            "Given 4 processes with burst times 8 ms, 4 ms, 9 ms, and 5 ms arriving at times 0, 1, 2, and 3 respectively, "
            "calculate the average waiting time and average turnaround time under both algorithms.",
        ),
        (
            "Question 2 (20 marks): Deadlock Avoidance and Banker's Algorithm",
            "Explain the four necessary conditions for deadlock to occur in a multiprogramming system. "
            "Using Banker's algorithm with 3 resource types (A=10, B=5, C=7), determine whether the current allocation state is safe or unsafe. "
            "If safe, write out a valid safe sequence of all 5 processes.",
        ),
        (
            "Question 3 (20 marks): Virtual Memory and Page Replacement",
            "A system uses 32-bit virtual addresses with a 4 KB page size and 16 MB of physical memory. "
            "Compute the number of entries in a single-level page table. Compare FIFO, LRU, and Optimal page replacement "
            "on the reference string 7, 0, 1, 2, 0, 3, 0, 4, 2, 3 with 3 page frames.",
        ),
        (
            "Question 4 (20 marks): Synchronization and Concurrency",
            "Distinguish between mutex locks, counting semaphores, and condition variables. "
            "Explain how priority inversion can occur in a preemptive kernel and how priority inheritance prevents starvation and deadlock.",
        ),
        (
            "Question 5 (20 marks): File Systems and Disk Scheduling",
            "An inode contains 12 direct pointers, 1 single-indirect pointer, and 1 double-indirect pointer. "
            "Assuming 4 KB disk blocks and 4-byte block addresses, calculate the maximum file size supported by this filesystem.",
        ),
    ]

    for title, body in questions:
        p_q = doc.add_paragraph()
        r_t = p_q.add_run(title)
        _set_run_font(r_t, "Calibri", 12, bold=True)
        p_b = doc.add_paragraph(body)
        for run in p_b.runs:
            _set_run_font(run, "Calibri", 11)

    doc.save(str(path))


def build_02_tables_and_lists(path: Path) -> None:
    """02: Complex tables (merged cells, shading) and numbered/bulleted lists."""
    doc = docx.Document()
    _set_default_font(doc, "Calibri", 11)

    doc.add_heading("CS301 — Process Scheduling Tables & Checklist", level=1)
    doc.add_paragraph(
        "Use the process table below to construct the Gantt chart for both FCFS and preemptive SJF scheduling."
    )

    # Complex table with merged header row and shaded cells
    table = doc.add_table(rows=6, cols=5)
    table.style = "Table Grid"
    table.alignment = WD_TABLE_ALIGNMENT.CENTER

    # Merge top title row across all 5 columns
    merged_header = table.cell(0, 0).merge(table.cell(0, 4))
    merged_header.text = "Process Workload Specification (Time Quantum q = 4 ms)"
    _shade_cell(merged_header, "1F4E79")
    for p in merged_header.paragraphs:
        for r in p.runs:
            r.bold = True
            r.font.color.rgb = RGBColor(255, 255, 255)

    headers = ["Process ID", "Arrival Time (ms)", "Burst Time (ms)", "Priority", "Expected Queue"]
    for col_idx, text in enumerate(headers):
        cell = table.cell(1, col_idx)
        cell.text = text
        _shade_cell(cell, "D9E2F3")
        for r in cell.paragraphs[0].runs:
            r.bold = True

    rows_data = [
        ("P1", "0", "10", "3", "Ready -> Running"),
        ("P2", "2", "4", "1", "Ready -> Preempt"),
        ("P3", "4", "6", "2", "Ready -> Running"),
        ("P4", "5", "2", "4", "Ready -> Waiting"),
    ]
    for r_idx, row_vals in enumerate(rows_data, start=2):
        for c_idx, val in enumerate(row_vals):
            cell = table.cell(r_idx, c_idx)
            cell.text = val
            if r_idx % 2 == 1:
                _shade_cell(cell, "F5F7FA")

    doc.add_paragraph("")
    doc.add_heading("Part A: Required Deliverables (Numbered List)", level=2)
    numbered_items = [
        "Draw the complete Gantt chart for FCFS, SJF, and Round Robin (quantum = 4 ms).",
        "Compute the completion time, turnaround time, and waiting time for each process.",
        "Identify whether any process experiences starvation under priority scheduling.",
        "Justify which policy minimizes average response time for interactive workloads.",
    ]
    for item in numbered_items:
        doc.add_paragraph(item, style="List Number")

    doc.add_heading("Part B: Grading Rubric Notes (Bulleted List)", level=2)
    bullet_items = [
        "Full credit requires showing intermediate calculations for every waiting time.",
        "Clearly indicate context-switch timestamps on every Gantt chart segment.",
        "State all assumptions regarding tie-breaking when arrival times are equal.",
    ]
    for item in bullet_items:
        doc.add_paragraph(item, style="List Bullet")

    doc.save(str(path))


def build_03_headers_footers_footnotes(path: Path) -> None:
    """03: Headers, footers, PAGE/NUMPAGES field codes, and OOXML footnotes."""
    doc = docx.Document()
    _set_default_font(doc, "Calibri", 11)

    section = doc.sections[0]
    hdr_p = section.header.paragraphs[0]
    hdr_p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    r_hdr = hdr_p.add_run("Department of Computer Science — CS301 Final Document (Confidential)")
    _set_run_font(r_hdr, "Calibri", 9, italic=True)

    ftr_p = section.footer.paragraphs[0]
    ftr_p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    r_f1 = ftr_p.add_run("Page ")
    _set_run_font(r_f1, "Calibri", 9)
    _add_field(ftr_p, "PAGE", "Calibri", 9)
    r_f2 = ftr_p.add_run(" of ")
    _set_run_font(r_f2, "Calibri", 9)
    _add_field(ftr_p, "NUMPAGES", "Calibri", 9)

    doc.add_heading("Operating Systems — Memory Management & Kernel Architecture", level=1)

    p1 = doc.add_paragraph(
        "Modern virtual memory systems rely on hardware Translation Lookaside Buffers (TLBs) to accelerate "
        "address translation from virtual pages to physical frames."
    )
    _add_footnote_reference(p1, 1)

    p2 = doc.add_paragraph(
        "When a TLB miss occurs, the hardware page table walker traverses a multi-level radix tree in main memory. "
        "If the page is not resident, the kernel raises a page fault exception and schedules an asynchronous disk read."
    )
    _add_footnote_reference(p2, 2)

    doc.add_page_break()
    doc.add_heading("Page 2 — Distributed Consensus & Fault Tolerance", level=1)
    p3 = doc.add_paragraph(
        "In asynchronous networks, the FLP impossibility result proves that no deterministic consensus protocol "
        "can guarantee both safety and liveness in the presence of even a single unannounced crash failure."
    )
    _add_footnote_reference(p3, 3)

    doc.save(str(path))

    _inject_footnotes_part(
        path,
        [
            (1, "Typical L1 data TLBs hold between 64 and 128 entries with 1-cycle hit latency."),
            (2, "On x86-64 architectures, 4-level paging uses 48-bit canonical virtual addresses."),
            (3, "Fischer, Lynch, and Paterson (1985), Journal of the ACM, Vol. 32, No. 2."),
        ],
    )


def build_04_multicol_justified(path: Path) -> None:
    """04: Two-column layout with justified text, hyphenation, widow/orphan, keep-with-next."""
    doc = docx.Document()
    _set_default_font(doc, "Calibri", 10.5)

    # Configure two-column layout on the section
    sectPr = doc.sections[0]._sectPr
    cols = sectPr.find(qn("w:cols"))
    if cols is None:
        cols = OxmlElement("w:cols")
        sectPr.append(cols)
    cols.set(qn("w:num"), "2")
    cols.set(qn("w:space"), "720")

    # Enable automatic hyphenation in word/settings.xml
    settings_el = doc.settings.element
    if settings_el.find(qn("w:autoHyphenation")) is None:
        settings_el.append(OxmlElement("w:autoHyphenation"))

    sections_data = [
        (
            "1. Preemptive Multitasking Fundamentals",
            "Preemptive multitasking allows the operating system scheduler to interrupt a currently executing "
            "process and reassign the processor to another runnable task whenever a timer interrupt expires or a "
            "higher-priority thread becomes ready. This architectural guarantee prevents monopolization of shared "
            "computational resources and ensures responsive interactive performance across heterogeneous workloads.",
        ),
        (
            "2. Virtualization and Hardware Isolation",
            "Hardware-assisted virtualization introduces distinct privilege rings and extended page tables so that "
            "guest operating systems can execute sensitive instructions safely without compromising host integrity. "
            "Hypervisors mediate device access through paravirtualized queues and interrupt remapping tables.",
        ),
        (
            "3. Deadlock Detection Versus Prevention",
            "While deadlock prevention eliminates at least one of the four Coffman conditions structurally, "
            "deadlock detection permits unrestricted resource allocation and periodically inspects the wait-for "
            "graph for directed cycles. Recovery strategies include process termination and resource preemption.",
        ),
        (
            "4. Journaling File System Consistency",
            "Journaling file systems record metadata updates sequentially into a write-ahead log before committing "
            "modifications to their final on-disk locations. Following an unexpected power failure, replaying "
            "committed transactions restores structural consistency in seconds rather than scanning every block.",
        ),
    ]

    for heading_text, body_text in sections_data:
        p_h = doc.add_paragraph()
        p_h.paragraph_format.keep_with_next = True
        p_h.paragraph_format.widow_control = True
        r_h = p_h.add_run(heading_text)
        _set_run_font(r_h, "Calibri", 11.5, bold=True)

        for _ in range(2):
            p_b = doc.add_paragraph(body_text)
            p_b.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            p_b.paragraph_format.widow_control = True

    doc.save(str(path))


def build_05_textboxes_and_images(path: Path) -> None:
    """05: Text boxes (`w:txbxContent` inside `mc:AlternateContent`) + PNG figure + alt-text."""
    doc = docx.Document()
    _set_default_font(doc, "Calibri", 11)

    doc.add_heading("CS301 — Process Lifecycle & Document Callout Boxes", level=1)
    doc.add_paragraph(
        "Examine the process state transition diagram below and answer the questions contained in the callout box."
    )

    # Embedded PNG figure via Pillow
    png_bytes = _generate_diagram_png()
    pic_para = doc.add_paragraph()
    pic_para.alignment = WD_ALIGN_PARAGRAPH.CENTER
    run_pic = pic_para.add_run()
    run_pic.add_picture(io.BytesIO(png_bytes), width=Inches(5.2))

    # Set alt-text (`descr` and `title`) on wp:docPr
    for doc_pr in pic_para._p.iter(qn("wp:docPr")):
        doc_pr.set("descr", "Process state transition diagram showing New, Ready, Running, Waiting, and Exit states.")
        doc_pr.set("title", "OS Process State Diagram")

    doc.add_paragraph("Figure 1: Five-state operating system process transition model.").alignment = (
        WD_ALIGN_PARAGRAPH.CENTER
    )

    # Text box inside mc:AlternateContent
    _append_textbox_paragraph(
        doc,
        title="Important Document Instruction (Callout Box):",
        body=(
            "Explain the exact kernel events that trigger transitions from RUNNING to WAITING, "
            "and from RUNNING back to READY in a preemptive round-robin scheduler."
        ),
        shape_id=101,
    )

    doc.add_paragraph(
        "Clearly distinguish between voluntary context switches (blocking I/O) and involuntary preemption."
    )

    doc.save(str(path))


def build_06_omml_equations(path: Path) -> None:
    """06: Native Word OMML math equations (`m:oMath` / `m:t`) in Cambria / Cambria Math."""
    doc = docx.Document()
    _set_default_font(doc, "Cambria", 11)

    doc.add_heading("CS301 — Quantitative Systems Formulas (OMML Equations)", level=1)

    doc.add_paragraph("1. Amdahl's Law for parallel speedup with serial fraction s and N processors:")
    amdahl = (
        _omml_run("S(N) = ")
        + "<m:f>"
        + f"<m:num>{_omml_run('1')}</m:num>"
        + f"<m:den>{_omml_run('s + ')}"
        + "<m:f>"
        + f"<m:num>{_omml_run('1 - s')}</m:num>"
        + f"<m:den>{_omml_run('N')}</m:den>"
        + "</m:f>"
        + "</m:den>"
        + "</m:f>"
    )
    _append_omml_equation(doc, amdahl)

    doc.add_paragraph("2. Effective Access Time (EAT) with TLB hit ratio alpha:")
    eat = (
        _omml_run("EAT = ")
        + _omml_run("alpha * (t_TLB + t_mem) + (1 - alpha) * (t_TLB + 2 * t_mem)")
    )
    _append_omml_equation(doc, eat)

    doc.add_paragraph("3. Address space size for k-bit virtual addresses:")
    addr = (
        _omml_run("V = ")
        + "<m:sSup>"
        + f"<m:e>{_omml_run('2')}</m:e>"
        + f"<m:sup>{_omml_run('k')}</m:sup>"
        + "</m:sSup>"
    )
    _append_omml_equation(doc, addr)

    doc.add_paragraph(
        "Compute the effective access time when alpha = 0.92, t_TLB = 10 ns, and t_mem = 100 ns."
    )

    doc.save(str(path))


def build_07_code_block_consolas(path: Path) -> None:
    """07: OS lab sheet with shell commands & C code in Consolas and Code style."""
    doc = docx.Document()
    _set_default_font(doc, "Calibri", 11)

    # Create a dedicated 'Code' paragraph style using Consolas
    code_style = doc.styles.add_style("Code", WD_STYLE_TYPE.PARAGRAPH)
    code_style.font.name = "Consolas"
    code_style.font.size = Pt(9.5)
    rpr = code_style.element.get_or_add_rPr()
    rfonts = OxmlElement("w:rFonts")
    rfonts.set(qn("w:ascii"), "Consolas")
    rfonts.set(qn("w:hAnsi"), "Consolas")
    rfonts.set(qn("w:cs"), "Consolas")
    rpr.insert(0, rfonts)

    doc.add_heading("CS301 Lab Document — POSIX Threads & Shell Debugging", level=1)
    doc.add_paragraph(
        "Analyze the C program below and explain why a race condition occurs when incrementing the shared counter. "
        "Note: code blocks must remain exact and copyable for students."
    )

    c_lines = [
        "#include <pthread.h>",
        "#include <stdio.h>",
        "static volatile int counter = 0;",
        "void *worker(void *arg) {",
        "    for (int i = 0; i < 100000; i++) {",
        "        counter++;  /* unprotected critical section */",
        "    }",
        "    return NULL;",
        "}",
    ]
    for line in c_lines:
        p = doc.add_paragraph(style="Code")
        r = p.add_run(line)
        _set_run_font(r, "Consolas", 9.5)

    doc.add_paragraph("Compile and inspect thread execution using the following shell commands:")
    shell_cmds = [
        "gcc -O2 -pthread race_demo.c -o race_demo",
        "./race_demo && strace -f ./race_demo | head -n 20",
    ]
    for cmd in shell_cmds:
        p = doc.add_paragraph()
        r = p.add_run(cmd)
        _set_run_font(r, "Consolas", 9.5)

    doc.add_paragraph(
        "Rewrite the worker function using pthread_mutex_lock so the final counter value is deterministically 200000."
    )

    doc.save(str(path))


def build_08_mixed_arabic_english(path: Path) -> None:
    """08: Bilingual document mixing English (LTR) and Arabic (RTL) paragraphs and runs."""
    doc = docx.Document()
    _set_default_font(doc, "Arial", 11)

    doc.add_heading("CS301 Bilingual Document / امتحان نظم التشغيل", level=1)

    doc.add_paragraph(
        "Section 1 (English): Explain the difference between preemptive scheduling and non-preemptive scheduling "
        "in real-time operating systems."
    )

    # Arabic RTL paragraph (`w:bidi` on w:pPr and `w:rtl` on w:rPr)
    ar_paragraphs = [
        "السؤال الأول: اشرح الفرق بين الجدولة الاستباقية والجدولة غير الاستباقية في أنظمة التشغيل الحديثة.",
        "السؤال الثاني: ما هي الشروط الأربعة اللازمة لحدوث الجمود (Deadlock) في النظام متعدد المهام؟",
        "ملاحظة: يجب كتابة الإجابة بوضوح مع ذكر مثال عملي على خوارزمية المصرفي (Banker's Algorithm).",
    ]
    for text in ar_paragraphs:
        p = doc.add_paragraph()
        p.alignment = WD_ALIGN_PARAGRAPH.RIGHT
        ppr = p._p.get_or_add_pPr()
        ppr.append(OxmlElement("w:bidi"))
        run = p.add_run(text)
        _set_run_font(run, "Arial", 12)
        rpr = run._r.get_or_add_rPr()
        rpr.append(OxmlElement("w:rtl"))

    # Mixed inline paragraph with English and Arabic runs
    p_mix = doc.add_paragraph()
    r_en1 = p_mix.add_run("Question 3: Define ")
    _set_run_font(r_en1, "Arial", 11)
    r_ar = p_mix.add_run("الذاكرة الافتراضية")
    _set_run_font(r_ar, "Arial", 11)
    r_ar._r.get_or_add_rPr().append(OxmlElement("w:rtl"))
    r_en2 = p_mix.add_run(" (Virtual Memory) and explain how paging eliminates external fragmentation.")
    _set_run_font(r_en2, "Arial", 11)

    doc.save(str(path))


def build_09_fonts_and_formatting(path: Path) -> None:
    """09: Multi-font, small caps, all caps, super/sub, highlight, split runs, ligatures, kerning."""
    doc = docx.Document()
    _set_default_font(doc, "Times New Roman", 11)

    doc.add_heading("Typography, Fonts & Formatting Regression Suite", level=1)

    # Multiple font families
    fonts = [
        ("Times New Roman", "Times New Roman: Evaluate deadlock freedom in a preemptive kernel."),
        ("Arial", "Arial: Compare FCFS and SJF scheduling algorithms across 5 workloads."),
        ("Cambria", "Cambria: Compute the maximum throughput of a multi-core scheduler."),
        ("Carlito", "Carlito: Verify that safe sequences prevent starvation under load."),
        ("Liberation Serif", "Liberation Serif: Analyze virtual page replacement efficiency."),
    ]
    for fname, sample in fonts:
        p = doc.add_paragraph()
        r = p.add_run(sample)
        _set_run_font(r, fname, 11)

    # Small caps & All caps
    p_caps = doc.add_paragraph()
    r_sc = p_caps.add_run("Small Caps Heading: Operating Systems Kernel ")
    _set_run_font(r_sc, "Times New Roman", 11)
    r_sc.font.small_caps = True
    r_ac = p_caps.add_run("ALL CAPS WARNING: DO NOT MODIFY PAGE TABLES")
    _set_run_font(r_ac, "Times New Roman", 11)
    r_ac.font.all_caps = True

    # Superscript & subscript
    p_ss = doc.add_paragraph("Memory capacity is 2")
    r_sup = p_ss.add_run("32")
    r_sup.font.superscript = True
    p_ss.add_run(" bytes, while process P")
    r_sub = p_ss.add_run("0")
    r_sub.font.subscript = True
    p_ss.add_run(" executes before P")
    r_sub2 = p_ss.add_run("1")
    r_sub2.font.subscript = True
    p_ss.add_run(".")

    # Highlighted text
    p_hl = doc.add_paragraph("Critical requirement: ")
    r_hl = p_hl.add_run("Every highlighted clause must preserve exact background color.")
    r_hl.font.highlight_color = WD_COLOR_INDEX.YELLOW

    # Mid-word split runs (as Word frequently creates during editing/spellcheck)
    p_split = doc.add_paragraph()
    for chunk in ["The ", "sche", "duler ", "exec", "utes ", "an ", "algo", "rithm ", "for ", "dead", "lock ", "detection."]:
        r = p_split.add_run(chunk)
        _set_run_font(r, "Times New Roman", 11)

    # Ligatures (fi, fl, ffi) and kerning pairs (AV, To, Wa)
    p_lig = doc.add_paragraph(
        "Ligatures & kerning test: efficient offline workflow conflict resolution — "
        "AVA, Total Wait Time, Wavefront, To-Do, Difficult, Fluffy, Affine."
    )
    for r in p_lig.runs:
        _set_run_font(r, "Times New Roman", 11)

    doc.save(str(path))


def build_10_long_20plus_pages(path: Path) -> None:
    """10: 22-page university document for performance (<10s) and multi-page visual fidelity."""
    doc = docx.Document()
    _set_default_font(doc, "Calibri", 11)

    topics = [
        "CPU Scheduling and Dispatch Latency",
        "Deadlock Prevention, Avoidance, and Recovery",
        "Virtual Memory and Multi-Level Page Tables",
        "POSIX Thread Synchronization and Monitors",
        "File System Allocation and Journaling",
        "Disk I/O Scheduling and RAID Reliability",
        "Inter-Process Communication and Pipes",
        "Real-Time Scheduling (EDF and Rate Monotonic)",
        "Kernel Traps, Interrupts, and System Calls",
        "Memory Allocators (Buddy System and Slab)",
        "Distributed Mutual Exclusion and Logical Clocks",
    ]

    total_pages = 22
    for page_num in range(1, total_pages + 1):
        topic = topics[(page_num - 1) % len(topics)]
        h = doc.add_heading(f"Section {page_num} of {total_pages}: {topic}", level=1)
        for r in h.runs:
            _set_run_font(r, "Calibri", 14, bold=True)

        for q_idx in range(1, 5):
            q_num = (page_num - 1) * 4 + q_idx
            p_q = doc.add_paragraph()
            r_title = p_q.add_run(f"Question {q_num} ({5} marks): ")
            _set_run_font(r_title, "Calibri", 11, bold=True)
            r_body = p_q.add_run(
                f"In the context of {topic.lower()}, analyze a system with {4 + (q_num % 5)} concurrent processes "
                f"and {16 * (1 + (q_num % 4))} MB of physical RAM. Determine whether a preemptive SJF or FCFS "
                f"scheduler yields a safe state without deadlock or starvation, and compute the turnaround time "
                f"for burst lengths {3 + q_idx} ms, {6 + q_idx} ms, and {9 + q_idx} ms."
            )
            _set_run_font(r_body, "Calibri", 11)

        if page_num < total_pages:
            doc.add_page_break()

    doc.save(str(path))


def build_11_open_font_layer_e(path: Path) -> None:
    """11: Carlito / Liberation Sans document tailored for Layer E1 (numbers) & E2 (word swaps) + PDF export."""
    doc = docx.Document()
    _set_default_font(doc, "Carlito", 11)

    h = doc.add_heading("CS301 — Scheduling & Concurrency Assessment (Open Font Edition)", level=1)
    for r in h.runs:
        _set_run_font(r, "Carlito", 15, bold=True)

    doc.add_paragraph(
        "Instructions: Answer all questions quantitatively. Every numeric parameter and scheduling keyword "
        "in this document is essential for full credit."
    )

    # E1 numeric scheduling table
    table = doc.add_table(rows=5, cols=4)
    table.style = "Table Grid"
    headers = ["Process", "Arrival Time (ms)", "Burst Time (ms)", "Memory (MB)"]
    for i, text in enumerate(headers):
        cell = table.cell(0, i)
        cell.text = text
        _shade_cell(cell, "E2EFDA")
        for r in cell.paragraphs[0].runs:
            _set_run_font(r, "Carlito", 10.5, bold=True)

    rows = [
        ("P1", "0", "14", "128"),
        ("P2", "3", "7", "256"),
        ("P3", "5", "19", "64"),
        ("P4", "8", "11", "512"),
    ]
    for r_idx, vals in enumerate(rows, start=1):
        for c_idx, val in enumerate(vals):
            cell = table.cell(r_idx, c_idx)
            cell.text = val
            for r in cell.paragraphs[0].runs:
                _set_run_font(r, "Carlito", 10.5)

    doc.add_paragraph("")

    # E2 CS terminology & E1 numbers in Carlito and Liberation Sans
    e_questions = [
        (
            "Carlito",
            "Question 1: Using preemptive SJF scheduling with a context-switch overhead of 2 ms, "
            "compute the minimum average waiting time and maximum turnaround time for the 4 processes above.",
        ),
        (
            "Carlito",
            "Question 2: Compare FCFS with SJF on this workload. State whether it is true or false that "
            "increasing the time quantum from 4 ms to 12 ms will decrease context-switch overhead.",
        ),
        (
            "Liberation Sans",
            "Question 3: In a Banker's algorithm snapshot with 24 total units of Resource A and 18 units of Resource B, "
            "prove whether the allocation matrix is safe or unsafe, and explain how deadlock differs from starvation.",
        ),
        (
            "Liberation Sans",
            "Question 4: A virtual memory system with 64 KB pages and 2048 physical frames experiences a 95% TLB hit rate. "
            "Calculate the effective access time with and without a secondary L2 TLB cache.",
        ),
    ]

    for font_name, text in e_questions:
        p = doc.add_paragraph()
        r = p.add_run(text)
        _set_run_font(r, font_name, 11)

    doc.save(str(path))


# ---------------------------------------------------------------------------
# Public corpus registry & generator API
# ---------------------------------------------------------------------------


CORPUS_BUILDERS: List[Tuple[str, str, Callable[[Path], None]]] = [
    (
        "01_basic_exam_calibri.docx",
        "Standard OS document in Calibri with questions, numbers, and CS terms",
        build_01_basic_exam_calibri,
    ),
    (
        "02_tables_and_lists.docx",
        "Complex tables (merged cells, shading) and numbered/bulleted lists",
        build_02_tables_and_lists,
    ),
    (
        "03_headers_footers_footnotes.docx",
        "Headers, footers, PAGE/NUMPAGES field codes, and OOXML footnotes",
        build_03_headers_footers_footnotes,
    ),
    (
        "04_multicol_justified.docx",
        "Two-column justified layout with hyphenation, widow/orphan, keep-with-next",
        build_04_multicol_justified,
    ),
    (
        "05_textboxes_and_images.docx",
        "Text boxes (mc:AlternateContent + w:txbxContent), embedded PNG, and alt-text",
        build_05_textboxes_and_images,
    ),
    (
        "06_omml_equations.docx",
        "Native Word OMML math equations (m:oMath / m:t) in Cambria / Cambria Math",
        build_06_omml_equations,
    ),
    (
        "07_code_block_consolas.docx",
        "OS lab sheet with shell commands & C code in Consolas and Code style",
        build_07_code_block_consolas,
    ),
    (
        "08_mixed_arabic_english.docx",
        "Bilingual document mixing English (LTR) and Arabic (RTL) paragraphs and runs",
        build_08_mixed_arabic_english,
    ),
    (
        "09_fonts_and_formatting.docx",
        "Multi-font, small caps, all caps, super/sub, highlight, split runs, ligatures, kerning",
        build_09_fonts_and_formatting,
    ),
    (
        "10_long_20plus_pages.docx",
        "22-page university document for performance and multi-page visual fidelity",
        build_10_long_20plus_pages,
    ),
    (
        "11_open_font_layer_e.docx",
        "Carlito/Liberation Sans document tailored for Layer E1/E2 + PDF export",
        build_11_open_font_layer_e,
    ),
]


def generate_corpus(out_dir: str, overwrite: bool = True) -> List[Path]:
    """Generate all 11 regression corpus `.docx` files inside `out_dir`.

    Returns:
        Sorted list of generated `.docx` file paths.
    """
    target = Path(out_dir)
    target.mkdir(parents=True, exist_ok=True)
    generated: List[Path] = []

    for filename, _desc, builder in CORPUS_BUILDERS:
        out_path = target / filename
        if overwrite or not out_path.exists():
            builder(out_path)
        generated.append(out_path)

    return generated


def get_corpus_manifest() -> List[Dict[str, str]]:
    """Return metadata for all 11 regression corpus documents."""
    return [
        {"filename": filename, "description": desc}
        for filename, desc, _builder in CORPUS_BUILDERS
    ]


if __name__ == "__main__":
    import sys

    dest = sys.argv[1] if len(sys.argv) > 1 else str(Path(__file__).parent / "corpus_files")
    files = generate_corpus(dest)
    print(f"Generated {len(files)} regression corpus documents in {dest}:")
    for f in files:
        print(f"  - {f.name} ({f.stat().st_size:,} bytes)")
