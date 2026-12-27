"""Job-local image inventory and OCR reuse; image bytes are never persisted here."""
from __future__ import annotations

from bisect import bisect_right
from dataclasses import asdict, dataclass
import hashlib
import io
import math
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import quote

from mdaddict.strategy import AssetRecord, SourceLocator, filesystem_path


def _asset_suffix(data: bytes) -> str:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data.startswith((b"II*\x00", b"MM\x00*")):
        return ".tiff"
    if data.startswith(b"BM"):
        return ".bmp"
    head = data[:128].lstrip()
    if head.lower().startswith(b"<svg"):
        return ".svg"
    if head.startswith((b"<?xml", b"<")):
        return ".xml"
    return ".bin"


def _atomic_write_bytes(path: Path, data: bytes) -> None:
    target = filesystem_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".mdaddict-asset-", dir=target.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
        os.replace(name, target)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def rewrite_asset_links(result, exported: dict[str, str], *, relative_to: Path | None = None) -> None:
    """Rewrite asset:<id> links to exported file paths and rebase block spans."""
    if not exported:
        return
    base = Path(relative_to).resolve() if relative_to is not None else Path.cwd().resolve()
    replacements: dict[str, str] = {}
    for asset_id, raw_path in exported.items():
        path = Path(raw_path).resolve()
        try:
            link = Path(os.path.relpath(path, base)).as_posix()
        except ValueError:
            link = path.as_posix()
        replacements[asset_id] = quote(link, safe="/:._-")
    pattern = re.compile(r"\]\(asset:(ast_[0-9a-f]{24})\)")
    edits: list[tuple[int, int, str]] = []
    for match in pattern.finditer(result.markdown):
        link = replacements.get(match.group(1))
        if link is not None:
            edits.append((match.start(1) - len("asset:"), match.end(1), link))
    result.metadata["exported_assets"] = dict(exported)
    if not edits:
        return
    pieces: list[str] = []
    cursor = 0
    ends: list[int] = []
    cumulative: list[int] = []
    total = 0
    for start, end, new in edits:
        pieces.append(result.markdown[cursor:start])
        pieces.append(new)
        cursor = end
        total += len(new) - (end - start)
        ends.append(end)
        cumulative.append(total)
    pieces.append(result.markdown[cursor:])
    result.markdown = "".join(pieces)

    def shift(offset: int) -> int:
        idx = bisect_right(ends, offset)
        return offset + (cumulative[idx - 1] if idx else 0)

    for block in result.blocks:
        block.start = shift(block.start)
        block.end = shift(block.end)
    result.validate_contract()


@dataclass
class ImagePassage:
    text: str
    method: str
    code: str
    messages: list[str]


class ImageEvidence:
    def __init__(self, export_dir: Path | None = None):
        self.records: dict[str, dict] = {}
        self.assets: list[AssetRecord] = []
        self.ocr_text: dict[str, str] = {}
        self.ocr_runs = 0
        self.ocr_reuses = 0
        self.export_dir = Path(export_dir).resolve() if export_dir is not None else None
        self.exported: dict[str, str] = {}

    def register(self, data: bytes, source: SourceLocator, block_id: str, description: str, crop=(0., 0., 1., 1.)) -> AssetRecord:
        asset = AssetRecord.create(source, crop, hashlib.sha256(data).hexdigest(), description, [block_id])
        if self.export_dir is not None and asset.asset_id not in self.exported:
            dest = self.export_dir / f"{asset.asset_id}{_asset_suffix(data)}"
            _atomic_write_bytes(dest, data)
            self.exported[asset.asset_id] = str(dest)
        for idx, existing in enumerate(self.assets):
            if existing.asset_id == asset.asset_id:
                if block_id not in existing.block_ids:
                    merged = list(dict.fromkeys(existing.block_ids + [block_id]))
                    self.assets[idx] = AssetRecord.create(existing.locator, existing.crop, existing.visual_hash, existing.description, merged)
                return self.assets[idx]
        self.assets.append(asset)
        return asset

    @staticmethod
    def view(data: bytes, crop: tuple[float, float, float, float]) -> bytes:
        if not all(math.isfinite(v) for v in crop) or crop[0] + crop[2] >= 1 or crop[1] + crop[3] >= 1:
            raise ValueError("Invalid embedded image crop")
        if not any(crop):
            return data
        from PIL import Image
        with Image.open(io.BytesIO(data)) as image:
            if image.width * image.height > 40_000_000:
                raise ValueError("Image exceeds 40 megapixels")
            # Negative margins extend the canvas; they reveal no additional
            # source pixels. Positive margins exclude hidden source content.
            left, top, right, bottom = (max(0, value) for value in crop)
            bounds = (round(image.width * left), round(image.height * top),
                      round(image.width * (1 - right)), round(image.height * (1 - bottom)))
            if bounds[2] <= bounds[0] or bounds[3] <= bounds[1]:
                raise ValueError("Embedded image crop has no visible pixels")
            stream = io.BytesIO()
            image.crop(bounds).save(stream, format="PNG")
            return stream.getvalue()

    def describe(self, engine, data: bytes | None, alt: str, location: str,
                 source: SourceLocator, block_id: str | None, *, crop=(0., 0., 0., 0.), context="") -> ImagePassage:
        image_hash = hashlib.sha256(data).hexdigest() if data else None
        method = "ai" if data and getattr(engine, "provider", None) is not None else "ocr" if data and engine.options.ocr == "force" else "native"
        # Reference-only extraction must still handle raster formats Pillow
        # cannot decode (e.g. Office metafiles). No visible view is processed.
        view = self.view(data, crop) if data and method != "native" else data
        view_hash = hashlib.sha256(view).hexdigest() if view and (method != "native" or not any(crop)) else None
        before = len(engine.warnings)
        reused = False
        code = None
        if method == "ai":
            from mdaddict.office_image_repair import repair_image
            text, method, code, reused = repair_image(engine,self,view,alt,location,source,block_id,context,view_hash)
        elif method == "ocr" and view_hash in self.ocr_text:
            text = self.ocr_text[view_hash]
            reused = True
            self.ocr_reuses += 1
            engine.warn(f"{location}: reused OCR transcription; equations, table structure and diagrams require review")
        else:
            text = engine.describe_image(view, alt, location)
            # Cache OCR only: it is context-free. Vision prompts include source
            # context, so identical image bytes alone cannot reuse AI responses.
            if method == "ocr":
                self.ocr_text[view_hash] = text if not text.startswith("<!-- fig:") else ""
                self.ocr_runs += 1
        text = text.replace("\r\n", "\n").replace("\r", "\n")
        if method == "ocr" and code is None:
            from mdaddict.strategy import figure
            # Retain the visual reference even when OCR recovers words: diagrams
            # and mathematical relationships are not established by word OCR.
            text = figure(alt or location) + ("\n\n### Unverified image text\n\n" + text if text and not text.startswith("<!-- fig:") else "")
        messages = engine.warnings[before:] or [f"{location}: {method} image content requires source review"]
        if code is None and method in {"native","ocr"}:
            from mdaddict.office_image_repair import mathematical
            pictured_math = mathematical(alt) or (method=="ocr" and mathematical(text)) or (
                bool(re.search(r"\b(?:figure|image|pictured)\b",context,re.I)) and mathematical(context))
            if pictured_math:
                code = "equation_unresolved"
                messages.append(f"{location}: pictured mathematics remains unverified")
        asset_id = f"ast_{(view_hash or image_hash or hashlib.sha256(f'{source.unit}:{source.index}:{source.element}:{crop}'.encode()).hexdigest())[:16]}"
        record = self.records.setdefault(image_hash or f"missing:{source.unit}:{source.index}:{source.element}",
                                         {"image_sha256": image_hash, "occurrences": []})
        record["occurrences"].append({"source": asdict(source), "block_id": block_id,
                                      "alt": alt, "crop": list(crop), "view_sha256": view_hash,
                                      "method": method, "ocr_reused": reused,
                                      "asset_id": asset_id,
                                      "semantic_status": "untranscribed" if method == "native" else "needs_review",
                                      "representation": "source_reference" if method == "native" else "unverified_text",
                                      "retention": "source_reference_only"})
        if data and block_id:
            bounds = (max(0., crop[0]), max(0., crop[1]), min(1., 1-crop[2]), min(1., 1-crop[3]))
            asset = self.register(data, source, block_id, alt or location, bounds)
            reference = f"![{asset.description.replace(']', r'\]')}](asset:{asset.asset_id})"
            # Compose before source offsets are computed by the adapter.
            text = re.sub(r"<!-- fig:.*?-->", lambda _: reference, text, flags=re.S) if "<!-- fig:" in text else reference + "\n\n" + text
        return ImagePassage(text, method, code or ("figure_unresolved" if method == "native" else "figure_transcription_review"), messages)

    def metadata(self) -> dict:
        return {"images": list(self.records.values()),
                "assets": [{**asdict(a), "crop": list(a.crop)} for a in self.assets],
                "image_processing": {"unique_images": len(self.records),
                                     "occurrences": sum(len(row["occurrences"]) for row in self.records.values()),
                                     "ocr_runs": self.ocr_runs, "ocr_reuses": self.ocr_reuses}}
