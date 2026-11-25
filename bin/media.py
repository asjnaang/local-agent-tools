#!/usr/bin/env python3
"""Local media evidence for AI agents. JSON output; source files remain unchanged."""
import argparse
import json
import sys

from media_pdf import index_pdf, read_pages, search_pdf, render_page, ocr_pdf
from media_local import native_text, image_analyze, doctor
from media_images import image_info, crop_image, diff_images, sheet_images
from media_device import device_check


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('index'); p.add_argument('file'); p.add_argument('--force', action='store_true')
    p = sub.add_parser('search'); p.add_argument('query'); p.add_argument('--file'); p.add_argument('--limit', type=int, default=5); p.add_argument('--chars', type=int, default=600)
    p = sub.add_parser('pages'); p.add_argument('file'); p.add_argument('pages'); p.add_argument('--chars', type=int, default=12000); p.add_argument('--offset', type=int, default=0)
    p = sub.add_parser('render'); p.add_argument('file'); p.add_argument('page', type=int); p.add_argument('output'); p.add_argument('--dpi', type=int, default=144); p.add_argument('--width', type=int, default=0, help='scale down to this many pixels wide (200-2000) for a whole-page preview')
    p = sub.add_parser('ocr'); p.add_argument('file'); p.add_argument('--output')
    p = sub.add_parser('info'); p.add_argument('file')
    p = sub.add_parser('crop'); p.add_argument('file'); p.add_argument('output'); p.add_argument('--box', required=True)
    p = sub.add_parser('diff'); p.add_argument('first'); p.add_argument('second'); p.add_argument('--output'); p.add_argument('--tolerance', type=int, default=0)
    p = sub.add_parser('sheet'); p.add_argument('output'); p.add_argument('files', nargs='+'); p.add_argument('--width', type=int, default=240); p.add_argument('--columns', type=int, default=0, help='1-8; default min(images, 4)')
    p = sub.add_parser('device'); p.add_argument('outdir'); p.add_argument('--platform', choices=['android', 'ios'], default='android'); p.add_argument('--serial'); p.add_argument('--install'); p.add_argument('--launch'); p.add_argument('--settle', type=float, default=3.0, help='seconds after the app is up'); p.add_argument('--motion', type=float, default=0.0); p.add_argument('--width', type=int, default=360); p.add_argument('--wait', type=float, default=20.0, help='max seconds for --launch app to reach the screen past any splash'); p.add_argument('--min-change', type=float, default=0.005, help='changed fraction that counts as motion')
    p = sub.add_parser('text'); p.add_argument('file'); p.add_argument('--mode', choices=['text', 'document'], default='text'); p.add_argument('--page', type=int); p.add_argument('--chars', type=int, default=3000); p.add_argument('--offset', type=int, default=0)
    p = sub.add_parser('vision'); p.add_argument('file'); p.add_argument('question'); p.add_argument('--backend', choices=['apple', 'lmstudio'], default='apple'); p.add_argument('--model'); p.add_argument('--url', default='http://127.0.0.1:1234'); p.add_argument('--chars', type=int, default=1800)
    sub.add_parser('doctor')
    x = parser.parse_args()
    try:
        if x.command == 'doctor': out = doctor()
        elif x.command == 'text': out = native_text(x.file, x.mode, x.page, x.chars, x.offset)
        elif x.command == 'vision': out = image_analyze(x.file, x.question, x.backend, x.model, x.url, x.chars)
        elif x.command == 'index': out = index_pdf(x.file, x.force)
        elif x.command == 'search': out = search_pdf(x.query, x.file, x.limit, x.chars)
        elif x.command == 'render': out = render_page(x.file, x.page, x.output, x.dpi, x.width)
        elif x.command == 'ocr': out = ocr_pdf(x.file, x.output)
        elif x.command == 'info': out = image_info(x.file)
        elif x.command == 'crop': out = crop_image(x.file, x.output, [int(v) for v in x.box.split(',')])
        elif x.command == 'sheet': out = sheet_images(x.files, x.output, x.width, x.columns)
        elif x.command == 'device': out = device_check(x.outdir, x.platform, x.serial, x.install, x.launch, x.settle, x.motion, x.width, x.wait, min_change=x.min_change)
        elif x.command == 'diff': out = diff_images(x.first, x.second, x.output, x.tolerance)
        else: out = read_pages(x.file, [int(z) for z in x.pages.split(',')], x.chars, x.offset)
        print(json.dumps(out, ensure_ascii=False, separators=(',', ':')))
    except Exception as e:
        print(json.dumps({'error': str(e)}, ensure_ascii=False), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
