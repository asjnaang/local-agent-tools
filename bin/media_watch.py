"""Watch a video with an on-device video-language model and answer a question, clip by clip.

Frame differences say what changed, not what the user did or what went wrong. Here a local
video model (MLX, default Qwen3.6-35B-A3B) watches clips cut around the moments the screen
changes or something moves and answers one focused question per clip: a clip starts about two seconds
before the first moving frame and runs three seconds past the last one, so a slow drag is seen
from where it started; a movement longer than one clip continues in the next one. Static
stretches are skipped. Only the short answers come back, so the cloud agent reads a few lines
instead of the video.

The model runs in the agentic-llm runtime (or `AGENTIC_VLM_PYTHON`) with downloads disabled:
weights must already be on this Mac (`agentic-llm models --recommended --apply`). The default
model is the roster's video model for this Mac's memory. Nothing leaves the machine.
"""
import json
import os
from pathlib import Path
import subprocess
import tempfile
import time

import eyes_client
from media_common import bounded, source
from llm_common import hub_cache, memory_guard, model_need_gb
from llm_roster import local_snapshot
from media_video import SIGNATURE_WIDTH, _tool, probe, seconds, select_screens, stamp

DEFAULT_MODEL = 'mlx-community/Qwen3.6-35B-A3B-4bit'
REUSABLE_MODELS = {DEFAULT_MODEL, 'mlx-community/Qwen3-VL-8B-Instruct-4bit'}
NOTHING = 'nothing'
LEAD_IN = 2  # seconds: a slow movement starts before enough of the screen has changed to be noticed
FRAME_WIDTH = 640  # frames sent to the running server; measured on scored clips
NO_GPU_HINT = ('MLX cannot see the GPU: this shell is sandboxed (Codex and Claude Code sandboxes block Metal and loopback). Re-run this command outside the sandbox (approve the escalation prompt), not a reinstall.')  # same text as llm_common.NO_GPU_HINT (separate runtime)


def llm_home():
    return Path(os.environ.get('AGENTIC_LLM_HOME') or Path.home() / '.local/share/agentic-llm').expanduser()


def vlm_python():
    found = os.environ.get('AGENTIC_VLM_PYTHON') or str(llm_home() / '.venv/bin/python')
    if not Path(found).is_file():
        raise RuntimeError('No on-device model runtime: install it with ./install.sh --llm '
                           '(or set AGENTIC_VLM_PYTHON to a Python with mlx-vlm).')
    return found


def video_model():
    """The roster's video model when this Mac has the memory for it."""
    roster = next((p for p in (llm_home() / 'bin/llm-roster.json',
                               Path(__file__).resolve().parents[1] / 'skills/local-agent-tools/references/llm-roster.json')
                   if p.is_file()), None)
    if roster is None:
        return DEFAULT_MODEL
    pick = next((m for m in json.loads(roster.read_text())['models'] if m.get('role') == 'video'), None)
    try:
        ram = round(int(subprocess.run(['sysctl', '-n', 'hw.memsize'], capture_output=True, text=True,
                                       timeout=5).stdout) / 1024 ** 3)
    except (OSError, ValueError, subprocess.SubprocessError):
        ram = 0
    if pick and ram and ram < pick['min_ram_gb']:
        raise RuntimeError(f"watching video needs {pick['min_ram_gb']} GB of memory; this Mac has {ram} GB")
    return pick['hf_id'] if pick else DEFAULT_MODEL


def clips(events, begin, stop, length):
    """Group change times into clips of at most `length` seconds, 2 s of lead-in, 3 s after the last change."""
    lead_in = min(LEAD_IN, length - 4)  # the shortest clips keep room for the change itself
    spans = []
    for t in sorted(events):
        if spans and t + 3 <= spans[-1][0] + length:
            spans[-1][1] = min(stop, max(spans[-1][1], t + 3))
        else:
            first = max(begin, t - lead_in, spans[-1][1] if spans else begin)  # clips never overlap
            spans.append([first, min(stop, t + 3, first + length)])
    # A span shorter than a second is only kept when it is the last one: it carries the final
    # event's movement up to the end of the video, and dropping it would lose that movement.
    return [(round(a, 2), round(b, 2)) for i, (a, b) in enumerate(spans) if b - a >= 1 or i == len(spans) - 1]


def clip_prompt(question, start, end):
    # Question first: with the escape hatch first the model answers "nothing" too readily (measured).
    return (f'{question} Times you give are seconds from the start of this {end - start:.0f}-second clip. '
            f'Answer in one or two sentences; if the clip shows nothing relevant, reply only: {NOTHING}')


def model_output(command, payload=None, timeout=900):
    env = {**os.environ, 'HF_HUB_OFFLINE': '1', 'TRANSFORMERS_OFFLINE': '1'}
    run = subprocess.run(command, input=payload, capture_output=True, text=True, timeout=timeout, env=env)
    if run.returncode:
        if 'No Metal device available' in run.stderr or 'MTLCompilerService' in run.stderr:
            raise RuntimeError(NO_GPU_HINT)
        raise RuntimeError('video model failed: ' + run.stderr.strip()[-400:])
    return run.stdout.strip()


def frame_server():
    """The running local server that can watch a clip as timed frames: Qwen4 serving images. None when there is none."""
    try:
        base = eyes_client.eyes_url()
        return base if eyes_client.reads_images(base) and 'qwen4' in eyes_client.model(base).lower() else None
    except (OSError, ValueError, RuntimeError):
        return None


def ask_frames(base, clip, prompt, fps, max_tokens):
    """Send a cut clip as frames, each after its time: the text form Qwen's own video processor writes."""
    with tempfile.TemporaryDirectory(prefix='agentic-frames-') as folder:
        cut = subprocess.run([_tool('ffmpeg'), '-nostdin', '-v', 'error', '-i', str(clip), f'{folder}/%04d.png'],
                             capture_output=True, text=True, timeout=300)
        frames = sorted(Path(folder).glob('*.png'))
        if cut.returncode or not frames:
            raise RuntimeError('ffmpeg could not read the clip: ' + cut.stderr.strip()[-300:])
        parts = [{'type': 'text', 'text': 'These are frames of one screen recording, in order, each with its time.'}]
        for i, frame in enumerate(frames):
            parts += [{'type': 'text', 'text': f'<{i / fps:.1f} seconds>'}, eyes_client.image_part(frame.read_bytes())]
    return eyes_client.chat(base, [*parts, {'type': 'text', 'text': prompt}], max_tokens)[1]


def watch(filename, question, start=None, end=None, length=20.0, fps=2.0, width=None, model=None,
          max_tokens=200, min_change=0.003):
    """Answer `question` for each clip of the video where something happens."""
    bounded(length, minimum=5, maximum=60)
    bounded(fps, minimum=0.5, maximum=4)
    if width is not None:
        bounded(width, minimum=448, maximum=1920)
    bounded(max_tokens, minimum=32, maximum=800)
    if not 3 <= len(question.strip()) <= 1000:
        raise ValueError('Ask one focused question (3 to 1000 characters)')
    src = source(filename)
    model = model or os.environ.get('AGENTIC_VLM_MODEL')
    base = None if model else frame_server()
    if base:  # already running: no second model to load
        model, snap, warning = eyes_client.model(base), None, None
    else:
        python = vlm_python()
        model = model or video_model()
        snap = local_snapshot(model, hub_cache())
        warning = memory_guard(model_need_gb(snap), 'the video model')
    width = width or (FRAME_WIDTH if base else 1280)
    info = probe(src)
    begin = seconds(start) if start is not None else 0.0
    stop = seconds(end) if end is not None else info['duration']
    if stop <= begin:
        raise ValueError('--end must be after --start')
    began = time.monotonic()
    window = (['-ss', f'{begin:.3f}'] if begin else []) + ['-t', f'{stop - begin:.3f}']
    height = max(2, round(info['height'] * SIGNATURE_WIDTH / info['width'] / 2) * 2)
    found, repeats, _, _, motion = select_screens(src, 2.0, min_change, height, window, spans=True)
    # A clip covers a whole movement, not just the settled screen after it: every moving sample is
    # an event, so clips() stretches over the movement and continues it in the next clip when it
    # is longer than one clip. Instant changes are one sample long and keep their short clip.
    changes = [begin + n / 2.0 for a, b in motion for n in range(a, b + 1)]
    changes += [begin + n / 2.0 for n, _ in found[1:]] + [begin + n / 2.0 for n, _ in repeats]
    # A clip shorter than half a sampling step holds no frame, and ffmpeg refuses an empty one.
    spans = [(a, b) for a, b in clips(changes, begin, stop, length) if b - a >= 0.5 / fps] \
        or [(begin, min(stop, begin + length))]
    answers, failed, quiet = [], [], 0
    with tempfile.TemporaryDirectory(prefix='agentic-watch-') as temp:
        jobs = []
        replies = []
        reuse = len(spans) > 1 and snap is not None and model in REUSABLE_MODELS
        for i, (a, b) in enumerate(spans):
            clip = Path(temp) / f'clip{i}.mp4'
            cut = subprocess.run([_tool('ffmpeg'), '-nostdin', '-v', 'error', '-ss', f'{a:.3f}', '-to', f'{b:.3f}',
                                  '-i', str(src), '-an', '-vf', f'fps={fps},scale={width}:-2', '-c:v', 'libx264',
                                  '-crf', '18', str(clip)], capture_output=True, text=True, timeout=300)
            if cut.returncode:
                raise RuntimeError('ffmpeg could not cut a clip: ' + cut.stderr.strip()[-300:])
            prompt = clip_prompt(question, a, b)
            if reuse:
                jobs.append((str(clip), prompt))
            else:
                try:
                    reply = ask_frames(base, clip, prompt, fps, max_tokens) if base else model_output([python, '-m', 'mlx_vlm.generate', '--model', model,
                                          '--video', str(clip), '--fps', str(fps), '--max-tokens',
                                          str(max_tokens), '--temperature', '0', '--no-enable-thinking',
                                          '--prompt', prompt])
                    replies.append({'answer': reply})
                except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
                    if len(spans) == 1:
                        raise
                    detail = 'video model timed out' if isinstance(exc, subprocess.TimeoutExpired) else str(exc)
                    replies.append({'error': detail})
        if reuse:
            request = dict(model=str(snap), fps=fps, max_tokens=max_tokens, jobs=jobs)
            worker = Path(__file__).with_name('media_watch_worker.py')
            replies = json.loads(model_output([python, str(worker)], json.dumps(request), 900 * (len(jobs) + 1)))
            if len(replies) != len(spans):
                raise RuntimeError('video model returned an incomplete set of answers')
        for (a, b), reply in zip(spans, replies):
            span = {'start': a, 'end': b, 'at': f'{stamp(a)}-{stamp(b)}'}
            if 'error' in reply:
                failed.append({**span, 'error': reply['error']})
                continue
            if reply['answer'].strip().strip('.').lower() == NOTHING:
                quiet += 1
                continue
            answers.append({**span, 'answer': reply['answer'][:1200]})
    if len(failed) == len(spans):
        raise RuntimeError(f'All {len(failed)} clips failed: {failed[0]["error"]}')
    attempted = sum(b - a for a, b in spans)
    watched = attempted - sum(clip['end'] - clip['start'] for clip in failed)
    return {'source': str(src), 'model': model, 'question': question, 'window': [begin, stop],
            'clips_watched': len(spans) - len(failed), 'seconds_watched': round(watched, 1),
            'seconds_skipped_static': round(stop - begin - attempted, 1), 'clips_with_nothing': quiet,
            **({'failed_clips': failed} if failed else {}),
            'answers': answers, **({'warning': warning} if warning else {}), 'elapsed_s': round(time.monotonic() - began, 1),
            'note': ('Times inside an answer are seconds from that clip\'s start. Local models can misread or '
                     'miss things: confirm a finding with frames --at or by reading the screen.')}
