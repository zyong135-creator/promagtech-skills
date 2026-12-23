"""Basic PDF delivery checks only; not geometry, manufacturability or performance approval."""
import argparse
import json
from pathlib import Path

from pypdf import PdfReader

BRAND_TEXT = ('www.promagtech.com', 'PROMAGTECH')


def check(path, footer=None, forbid=()):
    reader = PdfReader(path)
    failures = []
    if len(reader.pages) != 1:
        failures.append(f'Expected 1 page, found {len(reader.pages)}')
    for index, page in enumerate(reader.pages, 1):
        box = page.mediabox
        size = (float(box.width) * 25.4 / 72, float(box.height) * 25.4 / 72)
        if abs(size[0] - 420) > 0.2 or abs(size[1] - 297) > 0.2:
            failures.append(f'Page {index}: media size {size}, expected 420 x 297 mm')
        crop = page.cropbox
        if abs(float(crop.width - box.width)) > 0.5 or abs(float(crop.height - box.height)) > 0.5:
            failures.append(f'Page {index}: crop box differs from media box; inspect clipping')
        if page.rotation % 360:
            failures.append(f'Page {index}: rotated page, normalize orientation before checking')
        text = page.extract_text() or ''
        required = list(BRAND_TEXT) + ([footer] if footer else [])
        for item in required:
            if item not in text:
                failures.append(f'Page {index}: missing required text: {item}')
        for phrase in forbid:
            if phrase and phrase in text:
                failures.append(f'Page {index}: forbidden phrase present: {phrase}')
        if '\ufffd' in text or '\u25a1' in text:
            failures.append(f'Page {index}: possible missing-glyph character')
        if len(page.images) == 0:
            failures.append(f'Page {index}: no embedded image; inspect company logo (vector logo may need manual review)')
    return failures


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('pdf', type=Path)
    parser.add_argument('--footer', default=None,
                        help='Expected footer text; omit to skip the footer check')
    parser.add_argument('--forbid', action='append', default=[],
                        help='Phrase that must NOT appear in the page text (repeatable)')
    args = parser.parse_args()
    failures = check(args.pdf, args.footer, args.forbid)
    print(json.dumps({'pdf': str(args.pdf.resolve()), 'basic_checks_passed': not failures,
                      'failures': failures,
                      'still_required': 'Visual inspection, cross-view geometry, dimension arithmetic, and engineering validation'}, ensure_ascii=False, indent=2))
    return 1 if failures else 0


if __name__ == '__main__':
    raise SystemExit(main())
