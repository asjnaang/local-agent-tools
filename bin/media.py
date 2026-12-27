#!/usr/bin/env python3
"""Local media evidence for AI agents (PDFs, web pages, Office files, images, videos). JSON output; source files remain unchanged."""
import argparse
import json
import sys

from media_pdf import index_pdf, read_pages, search_pdf, render_page, ocr_pdf, recognize_pdf
from media_local import native_text, image_analyze, doctor
from media_images import image_info, crop_image, diff_images, sheet_images
from media_device import device_check
from pathlib import Path

from media_video import VIDEO_SUFFIXES, frames, index_video, search_video
from media_watch import watch
from media_look import look
from media_web import index_web, is_web, quote_check, search_web, web_page, web_search
from media_office import index_office, is_office, search_office
from media_privacy import find_all, forget, redact


def is_video(name):
    return Path(name).suffix.lower() in VIDEO_SUFFIXES


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('index'); p.add_argument('file'); p.add_argument('--force', action='store_true')
    p = sub.add_parser('search'); p.add_argument('query'); p.add_argument('--file'); p.add_argument('--limit', type=int, default=5); p.add_argument('--chars', type=int, default=600)
    p = sub.add_parser('pages'); p.add_argument('file'); p.add_argument('pages'); p.add_argument('--chars', type=int, default=12000); p.add_argument('--offset', type=int, default=0)
    p = sub.add_parser('render'); p.add_argument('file'); p.add_argument('page', type=int); p.add_argument('output'); p.add_argument('--dpi', type=int, default=144); p.add_argument('--width', type=int, default=0, help='scale down to this many pixels wide (200-2000) for a whole-page preview')
    p = sub.add_parser('ocr'); p.add_argument('file'); p.add_argument('--output')
    p = sub.add_parser('recognize', help='OCR low-text pages into this PDF search index, keeping its page numbers')
    p.add_argument('file'); p.add_argument('--pages', help='only these low-text pages, e.g. 3,5,9')
    p.add_argument('--force', action='store_true', help='recognize again, replacing cached page text')
    p = sub.add_parser('info'); p.add_argument('file')
    p = sub.add_parser('crop'); p.add_argument('file'); p.add_argument('output'); p.add_argument('--box', required=True)
    p = sub.add_parser('diff'); p.add_argument('first'); p.add_argument('second'); p.add_argument('--output'); p.add_argument('--tolerance', type=int, default=0)
    p = sub.add_parser('sheet'); p.add_argument('output'); p.add_argument('files', nargs='+'); p.add_argument('--width', type=int, default=240); p.add_argument('--columns', type=int, default=0, help='1-8; default min(images, 4)')
    p = sub.add_parser('device'); p.add_argument('outdir'); p.add_argument('--platform', choices=['android', 'ios'], default='android'); p.add_argument('--serial'); p.add_argument('--install'); p.add_argument('--launch'); p.add_argument('--settle', type=float, default=3.0, help='seconds after the app is up'); p.add_argument('--motion', type=float, default=0.0); p.add_argument('--width', type=int, default=360); p.add_argument('--wait', type=float, default=20.0, help='max seconds for --launch app to reach the screen past any splash'); p.add_argument('--min-change', type=float, default=0.005, help='changed fraction that counts as motion')
    p = sub.add_parser('frames', help='distinct screens of a screen recording plus one contact sheet'); p.add_argument('file'); p.add_argument('outdir'); p.add_argument('--fps', type=float, default=3.0, help='samples examined per second'); p.add_argument('--width', type=int, default=0, help='scale saved screens to this width (default: source width)'); p.add_argument('--max-frames', type=int, default=24); p.add_argument('--min-change', type=float, default=0.003, help='changed-pixel fraction that makes a new screen'); p.add_argument('--start', help='scan from this time (150, 2:30, 1:02:30)'); p.add_argument('--end', help='scan up to this time'); p.add_argument('--at', help='comma-separated times to grab instead of scanning'); p.add_argument('--even', type=int, default=0, help='grab N evenly spaced frames, first to last, instead of scanning')
    p = sub.add_parser('watch', help='on-device video model answers a question for each clip where the screen changes'); p.add_argument('file'); p.add_argument('question'); p.add_argument('--start'); p.add_argument('--end'); p.add_argument('--clip', type=float, default=20.0, help='max clip seconds'); p.add_argument('--fps', type=float, default=2.0); p.add_argument('--width', type=int); p.add_argument('--model'); p.add_argument('--max-tokens', type=int, default=200)
    p = sub.add_parser('look', help='ask the on-device vision model about 1-4 screenshots, or --point to find a click target'); p.add_argument('files', nargs='+'); p.add_argument('--ask', dest='question'); p.add_argument('--point'); p.add_argument('--max-tokens', type=int, default=150)
    p = sub.add_parser('text'); p.add_argument('file'); p.add_argument('--mode', choices=['text', 'document']); p.add_argument('--page', type=int); p.add_argument('--chars', type=int, default=3000); p.add_argument('--offset', type=int, default=0)
    p.add_argument('--cell', type=int, nargs=3, metavar=('TABLE', 'ROW', 'COLUMN'),
                   help='return one recognized document cell (1-based, including headers)')
    p = sub.add_parser('vision'); p.add_argument('file'); p.add_argument('question'); p.add_argument('--backend', choices=['auto', 'apple', 'lmstudio'], default='auto', help='auto: --model means LM Studio, else the Apple on-device model when this machine has it ready'); p.add_argument('--model'); p.add_argument('--url', default='http://127.0.0.1:1234'); p.add_argument('--chars', type=int, default=1800)
    p = sub.add_parser('web', help='main text of a URL or saved .html page, cached, indexed for search'); p.add_argument('target'); p.add_argument('--chars', type=int, default=4000); p.add_argument('--offset', type=int, default=0); p.add_argument('--force', action='store_true')
    p = sub.add_parser('websearch', help='a local SearXNG\'s results, short and de-duplicated; then web URL reads one'); p.add_argument('query'); p.add_argument('--limit', type=int, default=8); p.add_argument('--chars', type=int, default=240, help='snippet length'); p.add_argument('--time-range', choices=['day', 'month', 'year']); p.add_argument('--language')
    p = sub.add_parser('quote-check', help='is this quote word for word in each source? copies of one text count once'); p.add_argument('quote'); p.add_argument('sources', nargs='+', help='URLs or saved .html files'); p.add_argument('--chars', type=int, default=300)
    private = argparse.ArgumentParser(add_help=False)
    private.add_argument('--terms-file', help='one `term` or `term => replacement` per line; keep it outside the repo')
    private.add_argument('--term', action='append', help='a term on the command line (it stays in shell history)')
    kept = argparse.ArgumentParser(add_help=False)
    kept.add_argument('--allow', action='append', metavar='PHRASE', help='reviewed wording that is not the private term; repeatable')
    p = sub.add_parser('find-all', parents=[private, kept], help='is a private term left anywhere in these files, scans, metadata or git history? exit 0 only when clean')
    p.add_argument('targets', nargs='+'); p.add_argument('--no-history', action='store_true'); p.add_argument('--limit', type=int, default=40)
    p = sub.add_parser('redact', parents=[private, kept], help='write a copy of a PDF, image or text file without the terms, then check it')
    p.add_argument('file'); p.add_argument('output'); p.add_argument('--box', action='append', metavar='PAGE:X,Y,W,H', help='also cover this area (fractions from the top left)')
    p.add_argument('--all-pages', action='store_true', help='turn every PDF page into an image'); p.add_argument('--dpi', type=int, default=200, choices=[150, 200, 300])
    p = sub.add_parser('forget', parents=[private], help="remove this tool's own cached text and renders that hold a term")
    p.add_argument('--apply', action='store_true')
    sub.add_parser('doctor')
    x = parser.parse_args()
    try:
        if x.command == 'doctor': out = doctor()
        elif x.command == 'find-all': out = find_all(x.targets, x.term, x.terms_file, x.allow, not x.no_history, x.limit)
        elif x.command == 'redact': out = redact(x.file, x.output, x.term, x.terms_file, x.allow, x.box, x.all_pages, x.dpi)
        elif x.command == 'forget': out = forget(x.term, x.terms_file, x.apply)
        elif x.command == 'text': out = native_text(x.file, x.mode, x.page, x.chars, x.offset, x.cell)
        elif x.command == 'vision': out = image_analyze(x.file, x.question, x.backend, x.model, x.url, x.chars)
        elif x.command == 'web': out = web_page(x.target, x.chars, x.offset, x.force)
        elif x.command == 'quote-check': out = quote_check(x.quote, x.sources, x.chars)
        elif x.command == 'websearch': out = web_search(x.query, x.limit, x.chars, x.time_range, x.language)
        elif x.command == 'index' and is_web(x.file): out = index_web(x.file, x.force)[0]
        elif x.command == 'search' and x.file and is_web(x.file): out = search_web(x.query, x.file, x.limit, x.chars)
        elif x.command == 'index' and is_office(x.file): out = index_office(x.file, x.force)[0]
        elif x.command == 'search' and x.file and is_office(x.file): out = search_office(x.query, x.file, x.limit, x.chars)
        elif x.command == 'index': out = index_video(x.file, x.force)[0] if is_video(x.file) else index_pdf(x.file, x.force)
        elif x.command == 'search' and x.file and is_video(x.file): out = search_video(x.query, x.file, x.limit, min(x.chars, 1000))
        elif x.command == 'search': out = search_pdf(x.query, x.file, x.limit, x.chars)
        elif x.command == 'render': out = render_page(x.file, x.page, x.output, x.dpi, x.width)
        elif x.command == 'ocr': out = ocr_pdf(x.file, x.output)
        elif x.command == 'recognize': out = recognize_pdf(x.file, [int(z) for z in x.pages.split(',')] if x.pages else None, x.force)
        elif x.command == 'info': out = image_info(x.file)
        elif x.command == 'crop': out = crop_image(x.file, x.output, [int(v) for v in x.box.split(',')])
        elif x.command == 'sheet': out = sheet_images(x.files, x.output, x.width, x.columns)
        elif x.command == 'device': out = device_check(x.outdir, x.platform, x.serial, x.install, x.launch, x.settle, x.motion, x.width, x.wait, min_change=x.min_change)
        elif x.command == 'frames': out = frames(x.file, x.outdir, x.fps, x.width, x.max_frames, x.min_change, start=x.start, end=x.end, at=x.at, even=x.even)
        elif x.command == 'watch': out = watch(x.file, x.question, x.start, x.end, x.clip, x.fps, x.width, x.model, x.max_tokens)
        elif x.command == 'look': out = look(x.files, x.question, x.point, x.max_tokens)
        elif x.command == 'diff': out = diff_images(x.first, x.second, x.output, x.tolerance)
        else: out = read_pages(x.file, [int(z) for z in x.pages.split(',')], x.chars, x.offset)
        print(json.dumps(out, ensure_ascii=False, separators=(',', ':')))
    except Exception as e:
        print(json.dumps({'error': str(e)}, ensure_ascii=False), file=sys.stderr)
        return 1
    status = out.get('verified') or out.get('status') if x.command in ('find-all', 'redact') else 'clean'
    return {'clean': 0, 'incomplete': 4}.get(status, 3)


if __name__ == '__main__':
    sys.exit(main())
