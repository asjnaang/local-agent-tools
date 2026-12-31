"""Distinct screens from a screen recording: a few stills and one contact sheet instead of every frame.

Decoding runs in the system ffmpeg (software decode; VideoToolbox measured slower for this
sample-and-scale work). Only small grayscale signatures pass through Python.
"""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import shutil
import subprocess
import time

from PIL import Image, ImageChops
from media_common import BASE, bounded, cache_json, digest, source
from media_images import sheet_images

SIGNATURE_WIDTH = 384  # wide enough that a changed line of text registers, small enough to compare fast
VIDEO_SUFFIXES = {'.mov', '.mp4', '.m4v', '.mkv', '.webm', '.avi'}
PIXEL_DELTA = 24       # gray-level change that counts, above video compression noise
MOTION_FLOOR = 0.0005  # below this the picture counts as unchanged between samples; a slow drag
                       # moves by less than min_change per sample but never by less than this
MOTION_PERIOD = 12     # samples back a picture turning in place (a spinner) repeats itself;
                       # 12 samples at 2 fps is 6 s, several turns of a fast spinner


def _tool(name):
    found = shutil.which(name)
    if not found:
        raise RuntimeError(f'{name} not found; install FFmpeg (for example `brew install ffmpeg`) and retry')
    return found


def probe(path):
    out = subprocess.run([_tool('ffprobe'), '-v', 'error', '-show_entries',
                          'stream=codec_type,codec_name,width,height:format=duration', '-of', 'json', str(path)],
                         capture_output=True, text=True, timeout=60)
    if out.returncode:
        raise RuntimeError('ffprobe failed: ' + out.stderr.strip()[-300:])
    data = json.loads(out.stdout or '{}')
    streams = data.get('streams') or []
    video = [x for x in streams if x.get('codec_type') == 'video']
    if not video:
        raise ValueError('No video stream in this file')
    s = video[0]
    return {'codec': s.get('codec_name'), 'width': int(s['width']), 'height': int(s['height']),
            'duration': round(float(data.get('format', {}).get('duration') or 0), 3),
            'audio': any(x.get('codec_type') == 'audio' for x in streams)}


CANDIDATE_LIMIT = 2000  # distinct screens held in memory before giving up on a very busy video


def changed_fraction(a, b):
    """Share of pixels whose gray level moved by more than PIXEL_DELTA (a moving cursor is ~0.05%)."""
    hist = ImageChops.difference(a, b).histogram()
    return sum(hist[PIXEL_DELTA + 1:]) / (a.width * a.height)


def select_screens(path, fps, min_change, height, window=(), spans=False):
    """Find distinct, settled screens in one streaming pass.

    Returns (screens, repeats, samples, overflow): screens are (sample index, change score) in
    order, repeats are (sample index, index into screens) for returns to an earlier screen.
    A changed frame only counts once the next sample matches it, so mid-transition frames,
    animations and half-drawn pages are skipped.

    With spans=True, also returns motion spans as (first sample, last sample) pairs of runs of
    consecutive samples that differ from each other; slow movement is one run from its first to
    its last moving frame, while instant changes stay a single sample and still stretches stay
    empty. The screens and repeats above are unaffected.
    """
    # Every frame is decoded: `-skip_frame noref` was ~25% faster, but most frames of a real recording
    # are B-frames, and a screen shown on one for a second was never seen.
    cmd = [_tool('ffmpeg'), '-nostdin', '-v', 'error', *window, '-i', str(path), '-an',
           '-vf', f'fps={fps},scale={SIGNATURE_WIDTH}:{height}:flags=area,format=gray',
           '-f', 'rawvideo', '-']
    size = SIGNATURE_WIDTH * height
    screens, repeats, signatures = [], [], []
    current = None   # index into screens of the screen on display now
    pending = None   # (sample, frame, score, earlier screen or None) waiting to prove it is settled
    n, overflow = 0, False
    # Movement is measured against the last still picture, not the sample just before, so a slow
    # drag's small steps add up instead of each reading as still. A span starts at the still
    # picture's sample: that is when the picture stopped being true, not when the accumulated sum
    # passed the threshold. The still picture follows the screen — once the picture stops changing
    # it becomes the new still picture, and the movement has ended. A picture turning in place,
    # like a spinner, never stops changing sample to sample, but it repeats a picture from a few
    # seconds back; that repeat is what ends the movement, dated to the last sample that went
    # somewhere new rather than to the sample that noticed.
    motion, still_at, anchor, previous = [], 0, None, None  # (first, last) sample of each movement
    recent = {}  # sample -> picture, for the last MOTION_PERIOD samples

    def confirm(candidate):
        nonlocal current
        sample, frame, score, earlier = candidate
        if earlier is None:
            screens.append((sample, score))
            signatures.append(frame)
            current = len(screens) - 1
        else:
            repeats.append((sample, earlier))
            current = earlier

    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        while True:
            raw = proc.stdout.read(size)
            if len(raw) < size:
                break
            frame = Image.frombytes('L', (SIGNATURE_WIDTH, height), raw)
            if spans:
                if previous is None:
                    anchor, previous = frame, frame
                else:
                    recent[n] = frame
                    for old in [s for s in recent if s < n - MOTION_PERIOD]:
                        del recent[old]
                    # A picture turning in place never stops changing sample to sample, but a few
                    # seconds later it shows a picture it has already shown: a drag is somewhere
                    # else by then, a spinner is not. The repeat ends the movement, dated back to
                    # the last sample that went somewhere new.
                    turning = any(changed_fraction(frame, old) <= MOTION_FLOOR
                                  for s, old in recent.items() if s < n)
                    if changed_fraction(frame, previous) <= MOTION_FLOOR or turning:
                        # The picture stopped going anywhere new: this is the new still picture,
                        # and any movement has ended.
                        anchor, still_at = frame, n
                    elif changed_fraction(frame, anchor) > min_change:
                        # The picture is changing and has moved away from the last still one: this is
                        # movement, and it began at still_at, when that picture stopped being true.
                        if motion and motion[-1][1] >= n - 3:
                            motion[-1][1] = n  # a short pause inside the movement keeps it one run
                        else:
                            motion.append([still_at, n])
                previous = frame
            if pending is not None:
                settled = changed_fraction(frame, pending[1]) <= min_change
                if settled:
                    confirm(pending)
                pending = None
                if settled:
                    n += 1
                    continue
            if current is None:
                pending = (n, frame, 1.0, None)
            else:
                score = changed_fraction(frame, signatures[current])
                if score > min_change:
                    earlier = next((i for i, sig in enumerate(signatures)
                                    if i != current and changed_fraction(frame, sig) <= min_change), None)
                    pending = (n, frame, score, earlier)
            if len(screens) >= CANDIDATE_LIMIT:
                overflow = True
                break
            n += 1
        if pending is not None and not overflow:
            confirm(pending)  # the last sample has no successor; keep the final screen
    finally:
        proc.stdout.close()
        if proc.poll() is None:
            proc.kill()
        err = proc.stderr.read().decode(errors='replace')
        proc.wait()
    if n == 0:
        raise RuntimeError('ffmpeg produced no frames: ' + err.strip()[-300:])
    return (screens, repeats, n, overflow, [tuple(m) for m in motion]) if spans \
        else (screens, repeats, n, overflow)


def budget(screens, repeats, max_frames):
    """Keep the first screen and the biggest changes, in time order; drop repeats of dropped screens."""
    if len(screens) <= max_frames:
        chosen = list(range(len(screens)))
    else:
        ranked = sorted(range(1, len(screens)), key=lambda i: screens[i][1], reverse=True)
        chosen = sorted([0] + ranked[:max_frames - 1])
    number = {i: k + 1 for k, i in enumerate(chosen)}
    return ([screens[i][0] for i in chosen],
            [(sample, number[i]) for sample, i in repeats if i in number])


def seconds(value):
    """Parse 150, 150.5, 2:30 or 1:02:30 into seconds."""
    text = str(value).strip()
    if not re.fullmatch(r'\d+(\.\d+)?|(\d+:)?\d{1,2}:\d{1,2}(\.\d+)?', text):
        raise ValueError(f'Time must look like 150, 2:30 or 1:02:30, not {value!r}')
    total = 0.0
    for part in text.split(':'):
        total = total * 60 + float(part)
    return total


def stamp(t):
    m, s = divmod(t, 60)
    h, m = divmod(int(m), 60)
    return (f'{h}:{m:02d}:{s:05.2f}' if h else f'{m}:{s:05.2f}')


def grab(src, t, target, width=0):
    """Write the frame at t seconds. Input seeking jumps to the nearest keyframe, so this costs
    a fraction of a second at any position in a long video."""
    scale = ['-vf', f'scale={width}:-2'] if width else []
    out = subprocess.run([_tool('ffmpeg'), '-nostdin', '-v', 'error', '-ss', f'{t:.3f}', '-i', str(src), '-an',
                          '-frames:v', '1', *scale, '-q:v', '3', str(target)], capture_output=True, text=True, timeout=120)
    if out.returncode or not Path(target).exists():
        raise RuntimeError(f'ffmpeg could not write the frame at {t:.2f} s: ' + out.stderr.strip()[-300:])


def grab_all(src, times, folder, width=0):
    folder.mkdir(parents=True, exist_ok=True)
    files = [folder / f'screen_{i + 1:03d}.jpg' for i in range(len(times))]
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda job: grab(src, job[0], job[1], width), zip(times, files)))
    return files


def new_folder(outdir):
    folder = Path(outdir).expanduser().absolute()
    if folder.exists():
        raise ValueError(f'Output folder already exists; choose a new path: {folder}')
    return folder


def with_sheet(result, files, folder, sheet_width):
    if len(files) >= 2:
        result['sheet'] = sheet_images([str(f) for f in files[:24]], str(folder / 'sheet.png'), sheet_width)['output']
        if len(files) > 24:
            result['sheet_note'] = 'Sheet shows screens 1-24.'
    return result


def frames(filename, outdir, fps=3.0, width=0, max_frames=24, min_change=0.003, sheet_width=240,
           start=None, end=None, at=None, even=0):
    """Distinct screens (or the frames at given times) as stills plus one numbered contact sheet."""
    bounded(fps, minimum=0.1, maximum=30)
    bounded(max_frames, minimum=1, maximum=200)
    if not 0 < min_change < 1:
        raise ValueError('--min-change must be between 0 and 1')
    if width:
        bounded(width, minimum=160, maximum=4096)
    src = source(filename)
    folder = new_folder(outdir)
    info = probe(src)
    duration = info['duration']
    began = time.monotonic()
    if at or even:
        # Fixed times: no scan at all, one seek per frame, so even an hour-long video costs seconds.
        if even:
            bounded(even, minimum=2, maximum=48)
            last = max(0.0, duration - 0.5)
            times = [round(last * i / (even - 1), 2) for i in range(even)]
        else:
            times = [seconds(v) for v in str(at).split(',') if v.strip()]
            if not times or len(times) > 48 or any(t < 0 or (duration and t > duration) for t in times):
                raise ValueError(f'--at takes 1 to 48 times within the video (0 to {duration:.0f} s)')
        files = grab_all(src, times, folder, width)
        result = {'source': str(src), 'folder': str(folder), **info,
                  'screens': [{'n': i + 1, 't': t, 'at': stamp(t), 'file': f.name}
                              for i, (t, f) in enumerate(zip(times, files))]}
    else:
        begin = seconds(start) if start is not None else 0.0
        stop = seconds(end) if end is not None else None
        if stop is not None and stop <= begin:
            raise ValueError('--end must be after --start')
        window = (['-ss', f'{begin:.3f}'] if begin else []) + (['-t', f'{stop - begin:.3f}'] if stop else [])
        height = max(2, round(info['height'] * SIGNATURE_WIDTH / info['width'] / 2) * 2)
        found, found_repeats, sampled, overflow = select_screens(src, fps, min_change, height, window)
        new, repeats = budget(found, found_repeats, max_frames)
        times = [round(begin + n / fps, 2) for n in new]
        files = grab_all(src, times, folder, width)
        result = {'source': str(src), 'folder': str(folder), **info, 'sampled_fps': fps, 'samples': sampled,
                  'distinct_found': len(found),
                  'screens': [{'n': i + 1, 't': t, 'at': stamp(t), 'file': f.name}
                              for i, (t, f) in enumerate(zip(times, files))],
                  'repeats': [{'t': round(begin + n / fps, 2), 'same_as': k} for n, k in repeats[:20]]}
        if len(repeats) > 20:
            result['repeats_total'] = len(repeats)
        if begin or stop:
            result['window'] = [begin, stop if stop is not None else duration]
        if len(found) > max_frames:
            result['warning'] = (f'{len(found)} distinct screens; kept the first and the {max_frames - 1} biggest '
                                 'changes. Zoom in with --start/--end, or raise --max-frames.')
        if overflow:
            result['warning'] = (f'Stopped after {CANDIDATE_LIMIT} distinct screens at '
                                 f'{round(begin + sampled / fps)} s; use --start/--end on a shorter part.')
    result['elapsed_s'] = round(time.monotonic() - began, 1)
    result['note'] = ('Read the sheet first; open or crop a screen file only for detail. '
                      'For words on screen use index + search; zoom into a time range with --start/--end.')
    return with_sheet(result, files, folder, sheet_width)


# Video as text: every distinct screen OCR'd and any speech transcribed, on device, in the same
# full-text index as PDFs. Screens are stored as positive page numbers, speech segments as negative.

VIDEO_INDEXER = 'video-v2'


def _screen_text(image):
    from media_local import native_text
    return native_text(str(image), chars=12000)


def _speech(src, folder):
    """Transcript segments from the audio track, or (None, reason) when it cannot run here."""
    from media_local import native_binary
    try:
        binary = native_binary()
    except RuntimeError as error:
        return None, str(error)
    audio = folder / 'audio.wav'
    out = subprocess.run([_tool('ffmpeg'), '-nostdin', '-v', 'error', '-y', '-i', str(src), '-vn', '-ac', '1',
                          '-ar', '16000', str(audio)], capture_output=True, text=True, timeout=1800)
    if out.returncode:
        return None, 'audio extraction failed: ' + out.stderr.strip()[-200:]
    try:
        run = subprocess.run([str(binary), str(audio), '--mode', 'speech'], capture_output=True, text=True, timeout=3600)
    finally:
        audio.unlink(missing_ok=True)
    if run.returncode:
        try:
            reason = json.loads(run.stderr)['error']
        except (ValueError, KeyError):
            reason = run.stderr.strip()[-300:] or 'speech adapter failed'
        return None, reason
    data = json.loads(run.stdout)
    return [{'start': round(x['start'], 2), 'end': round(x['end'], 2), 'text': x['text']}
            for x in data['segments']], data['locale']


def index_video(filename, force=False, fps=2.0, min_change=0.003):
    """Find every distinct screen, OCR each once and transcribe speech, then add both to the search index."""
    from media_pdf import connect
    src = source(filename)
    sha = digest(src)
    folder = BASE / 'video' / f'{sha}-{VIDEO_INDEXER}'
    manifest = folder / 'index.json'
    began = time.monotonic()
    cached = manifest.exists() and not force
    if cached:
        data = json.loads(manifest.read_text())
    else:
        info = probe(src)
        height = max(2, round(info['height'] * SIGNATURE_WIDTH / info['width'] / 2) * 2)
        found, repeats, sampled, overflow = select_screens(src, fps, min_change, height)
        times = [round(n / fps, 2) for n, _ in found]
        if folder.exists():
            shutil.rmtree(folder)
        files = grab_all(src, times, folder)
        with ThreadPoolExecutor(4) as pool:
            texts = list(pool.map(_screen_text, files))
        seen = {i: [] for i in range(len(found))}
        for n, i in repeats:
            seen[i].append(round(n / fps, 2))
        speech, speech_note = _speech(src, folder) if info['audio'] else (None, 'no audio track')
        data = {**info, 'sha256': sha, 'samples': sampled, 'overflow': overflow,
                'screens': [{'n': i + 1, 't': t, 'also_at': seen[i], 'file': str(f),
                             'text': x['text'], 'ocr_truncated': x['truncated']}
                            for i, (t, f, x) in enumerate(zip(times, files, texts))],
                'speech': speech or [], 'speech_note': speech_note}
        cache_json(manifest, data)
    with connect() as db:
        key = f'{sha}:{VIDEO_INDEXER}'
        existing = db.execute('SELECT sha FROM documents WHERE path=?', (str(src),)).fetchone()
        if force or not existing or existing[0] != key:
            db.execute('DELETE FROM page_search WHERE path=?', (str(src),))
            db.executemany('INSERT INTO page_search VALUES (?,?,?)',
                           [(str(src), s['n'], s['text']) for s in data['screens']]
                           + [(str(src), -(i + 1), x['text']) for i, x in enumerate(data['speech'])])
            db.execute('INSERT OR REPLACE INTO documents VALUES (?,?,?)', (str(src), key, len(data['screens'])))
    db.close()
    result = {'path': str(src), 'sha256': sha, 'duration': data['duration'], 'screens': len(data['screens']),
              'screen_text_chars': sum(len(s['text']) for s in data['screens']),
              'speech_segments': len(data['speech']), 'cached': cached, 'folder': str(folder),
              'elapsed_s': round(time.monotonic() - began, 1),
              'next': 'search "words" --file VIDEO, then Read the matching screen or frames --start/--end.'}
    if not data['speech']:
        result['speech_note'] = data['speech_note']
    if data.get('overflow'):
        result['warning'] = f'Indexing stopped after {CANDIDATE_LIMIT} distinct screens; later parts are not searchable.'
    return result, data


def search_video(query, filename, limit=5, chars=300):
    """Keyword search over on-screen text and speech; each hit is a time plus a short excerpt."""
    from media_pdf import connect
    bounded(limit, maximum=15)
    bounded(chars, minimum=80, maximum=1000)
    coverage, data = index_video(filename)
    words = re.findall(r'[^\W_]+', query, flags=re.UNICODE)
    if not words or len(words) > 12:
        raise ValueError('Use 1–12 keyword terms')
    fts = ' OR '.join('"' + w + '"' for w in words)
    with connect() as db:
        rows = db.execute('SELECT page, content FROM page_search WHERE page_search MATCH ? AND path = ? '
                          'ORDER BY bm25(page_search) LIMIT 300', (fts, coverage['path'])).fetchall()
    db.close()
    pattern = re.compile('|'.join(re.escape(w) for w in words), re.I)
    results, by_excerpt, extra = [], {}, 0
    for page, body in rows:
        page = int(page)
        match = pattern.search(body)
        line_start = body.rfind('\n', 0, match.start()) + 1 if match else 0
        excerpt = body[line_start:line_start + chars].strip()
        if page > 0:
            screen = data['screens'][page - 1]
            hit = {'t': screen['t'], 'at': stamp(screen['t']), 'source': 'screen', 'screen': page,
                   'image': Path(screen['file']).name, 'excerpt': excerpt, 'also_at': list(screen['also_at'])}
        else:
            seg = data['speech'][-page - 1]
            hit = {'t': seg['start'], 'at': stamp(seg['start']), 'end': seg['end'], 'source': 'speech',
                   'excerpt': excerpt, 'also_at': []}
        key = (hit['source'], excerpt)
        if key in by_excerpt:  # the same words on several screens: one hit, all its times
            by_excerpt[key]['also_at'].append(hit['t'])
            continue
        by_excerpt[key] = hit
        if len(results) >= limit:
            extra += 1
            continue
        results.append(hit)
    for hit in results:
        hit['also_at'] = sorted(set(hit['also_at']) - {hit['t']})[:10]
    covered = 'on-screen text' + (' and speech' if data['speech'] else '')
    return {'matches': results, 'folder': coverage['folder'], 'screens_indexed': coverage['screens'],
            'speech_segments': coverage['speech_segments'], 'query_mode': 'keyword_OR_bm25', 'more_matches': extra,
            'coverage_note': f'Searches {covered} (on-device OCR/speech can mishear or misread); pictures without text are not searched.',
            'next': 'Read the image of a hit, or frames VIDEO NEWDIR --start T-10 --end T+10 for what happened around it.'}
