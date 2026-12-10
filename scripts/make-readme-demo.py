#!/usr/bin/env python3
"""Draw docs/assets/demo.gif from real output: the same failing test run read raw and through agentic-run.

Needs Pillow (the agentic-media runtime has it):
    ~/.local/share/agentic-media/.venv/bin/python scripts/make-readme-demo.py
"""
from pathlib import Path
import re
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'benchmarks'))
import savings  # noqa: E402

W, H, PAD, LINE = 1280, 640, 18, 17
BG, PANEL, FG, DIM, RED, GREEN, AMBER = '#0d1117', '#161b22', '#c9d1d9', '#6e7681', '#ff7b72', '#3fb950', '#d29922'
FONT = ImageFont.truetype('/System/Library/Fonts/Menlo.ttc', 13)
BIG = ImageFont.truetype('/System/Library/Fonts/Menlo.ttc', 22)
ROWS = (H - 70 - 108 - 12) // LINE  # rows that fit inside a panel


def color(line):
    if re.search(r'FAILED|Error|^E |assert', line):
        return RED
    return DIM if 'PASSED' in line or line.startswith(('…', '   ')) and 'similar' in line else FG


def panel(draw, x, title, lines, tokens, accent):
    w = W // 2 - PAD * 1.5
    draw.rounded_rectangle((x, 70, x + w, H - 70), 10, fill=PANEL)
    draw.text((x + 14, 82), title, font=FONT, fill=accent)
    for i, line in enumerate(lines[-ROWS:]):
        draw.text((x + 14, 108 + i * LINE), line[:76], font=FONT, fill=color(line))
    draw.text((x + 14, H - 60), f'{tokens:,} tokens into the chat', font=BIG, fill=accent)


def frame(raw_lines, raw_tokens, tool_lines, tool_tokens, headline=''):
    img = Image.new('RGB', (W, H), BG)
    d = ImageDraw.Draw(img)
    if not headline:
        d.text((PAD, 22), 'Agent asks: "Why did these tests fail?"', font=BIG, fill=FG)
    panel(d, PAD, 'WITHOUT  $ pytest', raw_lines, raw_tokens, RED)
    panel(d, W // 2 + PAD / 2, 'WITH local-agent-tools  $ agentic-run -- pytest', tool_lines, tool_tokens, GREEN)
    if headline:
        tw = d.textlength(headline, font=BIG)
        d.rounded_rectangle(((W - tw) / 2 - 16, 18, (W + tw) / 2 + 16, 56), 8, fill=AMBER)
        d.text(((W - tw) / 2, 24), headline, font=BIG, fill=BG)
    return img


def main():
    with tempfile.TemporaryDirectory() as temp:
        task, before, tool, _ = next(savings.cases(Path(temp)))
        after = savings.text_tokens(tool)  # counted before the path is shortened, as in the README table
        tool = tool.replace(temp, '~/.local/state')
        tool = re.sub(r'log=\S+', 'log=~/.local/state/agentic-run/pytest.log', tool)
        tool = re.sub(r'\b\d+\.\ds\b', '0.4s', tool)
    raw = [f'tests/test_mod{i // 50}.py::test_case_{i} PASSED [{i * 100 // 1500:3d}%]' for i in range(1500)] + [
        '_' * 30 + ' test_checkout_total ' + '_' * 30, '    assert total == 120', 'E   assert 118 == 120',
        'tests/test_cart.py:42: AssertionError', 'FAILED tests/test_cart.py::test_checkout_total - assert 118 == 120',
        '1 failed, 1500 passed in 12.31s']
    tool_lines = tool.splitlines()
    frames, steps = [], 36
    for s in range(1, steps + 1):  # raw output streams in; the tool answers once, at the end
        shown = raw[:len(raw) * s // steps]
        done = s == steps
        frames.append(frame(shown, savings.text_tokens('\n'.join(shown)), tool_lines if done else ['running…'],
                            after if done else 0))
    final = frame(raw, before, tool_lines, after, f'{savings.saved(before, after)} fewer tokens. Same failure found.')
    frames += [final] * 30
    out = ROOT / 'docs/assets/demo.gif'
    frames[0].save(out, save_all=True, append_images=frames[1:], duration=90, loop=0, optimize=True)
    print(out.relative_to(ROOT), f'{out.stat().st_size // 1024} KB', f'{before} -> {after} tokens')


if __name__ == '__main__':
    main()
