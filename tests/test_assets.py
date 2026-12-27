"""Source occurrence identity, no bitmap retention, and visual quarantine."""
from dataclasses import asdict
import hashlib
import io

import pytest
from mdaddict import AssetRecord, ExtractResult, ExtractOptions, SourceLocator, SourceBlock, extract


def test_asset_identity_validates_occurrence_and_geometry():
    source = SourceLocator('slide', 1, 'shape:3')
    digest = hashlib.sha256(b'image').hexdigest()
    a = AssetRecord.create(source, (0, 0, 1, 1), digest, 'A points to B', ['b'])
    assert AssetRecord(**asdict(a)) == a
    assert a.asset_id == AssetRecord.create(source, (0., 0., 1., 1.), digest, 'new alt', ['b']).asset_id
    assert a.asset_id != AssetRecord.create(source, (.1, 0, 1, 1), digest, 'alt', ['b']).asset_id
    with pytest.raises(ValueError):
        AssetRecord(**{**asdict(a), 'crop': [0, 0, 0, 1]})
    with pytest.raises(ValueError):
        AssetRecord(**{**asdict(a), 'crop': [0, 0, float('nan'), 1]})
    with pytest.raises(ValueError):
        AssetRecord(**{**asdict(a), 'asset_id': 'ast_forged'})
    with pytest.raises(ValueError, match='unknown'):
        ExtractResult('hash', 'text', 'source', 'test', assets=[a])


def test_asset_identity_is_per_occurrence_and_independent_of_description():
    source = SourceLocator('slide', 1, 'shape:2')
    asset = AssetRecord.create(source, (0, 0, 1, 1), 'a' * 64, 'Diagram', ['b'])
    renamed = AssetRecord.create(source, (0., 0., 1., 1.), 'a' * 64, 'Updated description', ['b'])
    other = AssetRecord.create(SourceLocator('slide', 2, 'shape:2'), (0, 0, 1, 1), 'a' * 64, 'Diagram', ['b'])
    assert asset.asset_id == renamed.asset_id != other.asset_id
    assert len(asset.asset_id) == 28
    assert AssetRecord(**asdict(asset)) == asset


@pytest.mark.parametrize('crop', [(0, 0, 0, 1), (-.1, 0, 1, 1), (0, 0, float('nan'), 1)])
def test_invalid_visible_bounds_are_rejected(crop):
    with pytest.raises(ValueError):
        AssetRecord.create(SourceLocator('page', 1), crop, 'a' * 64, 'Diagram', ['b'])


def test_extraction_rejects_asset_owned_by_unknown_block():
    source = SourceLocator('page', 1)
    asset = AssetRecord.create(source, (0, 0, 1, 1), 'a' * 64, 'Diagram', ['missing'])
    with pytest.raises(ValueError, match='unknown source blocks'):
        ExtractResult('a' * 64, 'Text', 'test.pdf', 'control',
            blocks=[SourceBlock('b', 'paragraph', source, 0, 4)], assets=[asset])


def test_pptx_picture_assets_survive_roundtrip_without_bitmap_sidecars(tmp_path):
    Presentation = pytest.importorskip("pptx").Presentation
    from pptx.util import Inches
    Image = pytest.importorskip("PIL.Image")
    image = io.BytesIO()
    Image.new('RGB', (50, 50), 'white').save(image, format='PNG')
    deck = Presentation()
    slide = deck.slides.add_slide(deck.slide_layouts[6])
    slide.shapes.add_picture(image, Inches(1), Inches(1))
    path = tmp_path / 'diagram.pptx'
    deck.save(path)
    output = tmp_path / 'out'
    result = extract(path, options=ExtractOptions(ocr='off'), out_dir=output)
    assert len(result.assets) == 1
    assert result.assets[0].visual_hash == hashlib.sha256(image.getvalue()).hexdigest()
    assert f'(asset:{result.assets[0].asset_id})' in result.markdown
    assert any(i.code == 'asset_context_unresolved' and i.block_ids == result.assets[0].block_ids for i in result.issues)
    assert result.review_status == 'needs_review'
    replay = extract(path, options=ExtractOptions(ocr='off'), out_dir=output)
    assert asdict(replay.assets[0]) == asdict(result.assets[0])
    assert replay.cache_hit
    assert not list(output.rglob('*.png'))
    for block in result.blocks:
        assert 0 <= block.start <= block.end <= len(result.markdown)


def test_pdf_vector_page_keeps_a_stable_text_first_reference(tmp_path):
    pypdf = pytest.importorskip('pypdf')
    pytest.importorskip('pypdfium2')
    pytest.importorskip('PIL.Image')
    from pypdf.generic import DecodedStreamObject, NameObject
    writer = pypdf.PdfWriter()
    page = writer.add_blank_page(200, 200)
    commands = DecodedStreamObject()
    commands.set_data(b'20 20 m 150 150 l S')
    page[NameObject('/Contents')] = writer._add_object(commands)
    source = tmp_path / 'vector.pdf'
    writer.write(source)
    writer.close()
    result = extract(source, options=ExtractOptions(pdf_backend='pdfium', ocr='off'), out_dir=tmp_path/'out')
    assert result.assets and result.assets[0].locator.index == 1
    assert result.assets[0].block_ids == ['page:1']
    assert f'(asset:{result.assets[0].asset_id})' in result.markdown
    assert result.status == 'partial'
    assert not list((tmp_path/'out').rglob('*.png'))


def test_export_assets_dir_rewrites_links_and_keeps_cache_pure(tmp_path):
    pypdf = pytest.importorskip('pypdf')
    pytest.importorskip('pypdfium2')
    pytest.importorskip('PIL.Image')
    from pathlib import Path
    from pypdf.generic import DecodedStreamObject, NameObject
    from mdaddict import clean_markdown, to_markdown

    writer = pypdf.PdfWriter()
    page = writer.add_blank_page(200, 200)
    commands = DecodedStreamObject()
    commands.set_data(b'20 20 m 150 150 l S')
    page[NameObject('/Contents')] = writer._add_object(commands)
    source = tmp_path / 'vector.pdf'
    writer.write(source)
    writer.close()

    cache_dir = tmp_path / 'cache'
    assets_dir = tmp_path / 'assets'
    md_path = tmp_path / 'doc.md'
    result = extract(
        source,
        options=ExtractOptions(pdf_backend='pdfium', ocr='off'),
        out_dir=cache_dir,
        export_assets_dir=assets_dir,
        asset_link_base=md_path.parent,
    )
    asset = result.assets[0]
    exported_path = Path(result.metadata['exported_assets'][asset.asset_id])
    assert exported_path.is_file() and exported_path.suffix == '.png'
    assert f'](assets/{exported_path.name})' in result.markdown
    assert 'asset:' not in result.markdown
    result.validate_contract()
    # Cache directory retains pure asset: references and zero bitmap sidecars.
    assert not list(cache_dir.rglob('*.png'))
    cached_md = next(cache_dir.rglob('*.md')).read_text(encoding='utf-8')
    assert f'(asset:{asset.asset_id})' in cached_md
    # clean_markdown and to_markdown(..., clean=True) drop provenance comments only.
    cleaned = to_markdown(source, options=ExtractOptions(pdf_backend='pdfium', ocr='off'),
                          export_assets_dir=assets_dir, asset_link_base=md_path.parent, clean=True)
    assert '<!-- page: 1 -->' not in cleaned
    assert '<!-- blank page' not in cleaned
    assert f'](assets/{exported_path.name})' in cleaned
    assert clean_markdown('<!-- page: 1 -->\n\nKeep <!-- custom -->\n') == 'Keep <!-- custom -->\n'

    # Spaces and parentheses in export path are percent-encoded for valid Markdown links.
    spaced_dir = tmp_path / 'my assets (1)'
    spaced = extract(
        source,
        options=ExtractOptions(pdf_backend='pdfium', ocr='off'),
        export_assets_dir=spaced_dir,
        asset_link_base=md_path.parent,
    )
    assert f'](my%20assets%20%281%29/{exported_path.name})' in spaced.markdown
    spaced.validate_contract()
