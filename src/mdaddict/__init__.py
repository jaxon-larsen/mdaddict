"""Offline-first file conversion. AI requires an explicitly supplied adapter."""
from .extract import extract, to_markdown
from .intake import Detection, detect_input
from .ingestion import ingest
from .acquisition import download_url
from .capabilities import Capability, capabilities, capability_for
from .strategy import (
    AssetRecord, ExtractOptions, ExtractResult, ExtractionIssue, SourceBlock, SourceLocator,
    clean_markdown, load_extract, write_extract,
)
from .pdf_pdfium import render_page_png
from .dependencies import MissingDependencyError
from .ai import AIProvider, AIRequest, AIResponse, ProviderError, MediaAttachment, TranscriptSegment

__version__ = "0.1.0"
__all__ = [
    "AssetRecord", "extract", "to_markdown", "clean_markdown", "ExtractOptions", "ExtractResult", "ExtractionIssue",
    "SourceBlock", "SourceLocator", "load_extract", "write_extract", "render_page_png", "MissingDependencyError",
    "AIProvider", "AIRequest", "AIResponse", "ProviderError", "MediaAttachment", "TranscriptSegment",
    "Detection", "detect_input", "ingest", "download_url", "Capability", "capabilities", "capability_for",
]
