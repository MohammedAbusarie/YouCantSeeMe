"""OOXML (.docx) processing, inspection, and deterministic keyfile encode/decode."""

from examshield.ooxml.keyfile import (
    EmbeddedFontRecord,
    KeyFile,
    LayerEMetadata,
    RprRecord,
    TextNodeRecord,
    load_keyfile,
    save_keyfile,
)
from examshield.ooxml.processor import (
    DecodeResult,
    DocxFormatError,
    EncodeResult,
    ResolvedRunProps,
    StyleResolver,
    decode_docx,
    encode_docx,
    extract_paragraphs_with_machine_view,
    extract_plain_text,
    inspect_docx,
    validate_docx,
)

__all__ = [
    "DecodeResult",
    "DocxFormatError",
    "EmbeddedFontRecord",
    "EncodeResult",
    "KeyFile",
    "LayerEMetadata",
    "ResolvedRunProps",
    "RprRecord",
    "StyleResolver",
    "TextNodeRecord",
    "decode_docx",
    "encode_docx",
    "extract_paragraphs_with_machine_view",
    "extract_plain_text",
    "inspect_docx",
    "load_keyfile",
    "save_keyfile",
    "validate_docx",
]
