"""Build a review comparison from the retained upscale input and output."""
from __future__ import annotations

import io
from pathlib import Path

import execution_contract as c
import production_evidence as media


def comparison(root: Path, loaded, candidate: str, row: dict) -> dict | None:
    """Publish display-only files; preserve both exact retained originals."""
    if loaded.prepared['task']['route'] != 'upscale' or row['data']['media']['kind'] != 'image':
        return None
    if loaded.prepared['task'].get('execution') == 'external':
        binding = loaded.consumer.get('image_input') or {}
        references = binding.get('references') or []
        # An upscale has one selected input. Never guess which image to use if
        # an external binding contains several distinct reference selections.
        source = references[0] if len(references) == 1 else {}
    else:
        package = loaded.artifacts.get('package.json') or {}
        source = package.get('source') or {}
    files = row['data']['files']
    if not source.get('sha256') or len(files) != 1:
        return None
    original = loaded.evidence.read(source['sha256'])
    output = loaded.evidence.read(files[0]['sha256'])
    if c.digest(original) != source['sha256'] or c.digest(output) != files[0]['sha256']:
        raise ValueError('finishing comparison input differs from the retained evidence')
    initial = media.image_presentation(original)
    final = media.image_presentation(output)
    if initial['media']['format'] == 'SVG' or final['media']['format'] == 'SVG':
        return None
    from PIL import Image, ImageOps
    with Image.open(io.BytesIO(original)) as left, Image.open(io.BytesIO(output)) as right:
        # Each complete image occupies an equal-sized pane. Letterboxing keeps
        # the actual aspect ratio when the returned output differs from input.
        width, height = left.size
        factor = min(1.0, 1024 / max(width, height))
        pane = (max(1, round(width * factor)), max(1, round(height * factor)))
        sheet = Image.new('RGB', (pane[0] * 2, pane[1]), 'white')
        for index, image in enumerate((left, right)):
            shown = ImageOps.contain(image.convert('RGB'), pane, Image.Resampling.LANCZOS)
            sheet.paste(shown, (index * pane[0] + (pane[0] - shown.width) // 2,
                                (pane[1] - shown.height) // 2))
        encoded = io.BytesIO()
        sheet.save(encoded, format='PNG')
    from artifact_review import publish
    names = {'source' + initial['suffix']: original, 'result' + final['suffix']: output,
             'comparison.png': encoded.getvalue()}
    run = loaded.prepared['run']
    directory = publish(root, f'reviews/finishing-comparisons/{run}/{candidate}', names, reuse_identical=True)
    return {'source': {'path': str(directory / ('source' + initial['suffix'])),
                       'sha256': source['sha256'], 'media': initial['media']},
            'result': {'path': str(directory / ('result' + final['suffix'])),
                       'sha256': files[0]['sha256'], 'media': final['media']},
            'path': str(directory / 'comparison.png'), 'display_pane': {'width': pane[0], 'height': pane[1]},
            'layout': 'source-left-result-right',
            'note': 'Display panes are the same size; originals and output pixels are preserved separately.'}
