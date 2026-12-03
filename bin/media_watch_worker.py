"""Run independent video requests in one short-lived, offline MLX process."""
import json
import os
import signal
import sys

from llm_common import no_gpu


def timed_out(_signal, _frame):
    raise TimeoutError('video model timed out')


def answers(request):
    from mlx_vlm import generate, load
    from mlx_vlm.prompt_utils import apply_chat_template

    signal.signal(signal.SIGALRM, timed_out)
    signal.alarm(900)
    model, processor = load(request['model'])
    replies = []
    for path, question in request['jobs']:
        signal.alarm(900)
        try:
            videos = [path]
            prompt = apply_chat_template(processor, model.config, question, num_images=0,
                                         video=videos, fps=request['fps'], enable_thinking=False)
            reply = generate(model, processor, prompt, video=videos, fps=request['fps'],
                             max_tokens=request['max_tokens'], temperature=0, enable_thinking=False)
            replies.append({'answer': reply.text.strip()})
        except Exception as exc:
            if no_gpu(str(exc)):
                raise
            replies.append({'error': str(exc)[:400] or type(exc).__name__})
    signal.alarm(0)
    return replies


if __name__ == '__main__':
    # Keep a private handle to the result pipe. MLX and video decoders can write directly to fd 1.
    with os.fdopen(os.dup(sys.stdout.fileno()), 'w', encoding='utf-8') as result:
        os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
        json.dump(answers(json.load(sys.stdin)), result)
