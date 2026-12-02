"""Run independent Qwen3-VL video requests in one short-lived, offline MLX process."""
from contextlib import redirect_stdout
import json
import signal
import sys


def answers(request):
    from mlx_vlm import generate, load
    from mlx_vlm.prompt_utils import apply_chat_template

    signal.alarm(900)
    model, processor = load(request['model'])
    replies = []
    for index, (path, question) in enumerate(request['jobs'], 1):
        signal.alarm(900)
        try:
            videos = [path]
            prompt = apply_chat_template(processor, model.config, question, num_images=0,
                                         video=videos, fps=request['fps'], enable_thinking=False)
            reply = generate(model, processor, prompt, video=videos, fps=request['fps'],
                             max_tokens=request['max_tokens'], temperature=0, enable_thinking=False)
            replies.append(reply.text.strip())
        except Exception as exc:
            raise RuntimeError(f'Clip {index} failed: {exc}') from exc
    signal.alarm(0)
    return replies


if __name__ == '__main__':
    with redirect_stdout(sys.stderr):
        result = answers(json.load(sys.stdin))
    print(json.dumps(result))
