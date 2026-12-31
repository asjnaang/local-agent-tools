"""Will a context fit? Memory estimate for one local model at N tokens, before a long run starts.

Extends the learn page's calculator (docs/learn/learn.js): KV cache only in full-attention layers, sliding-window
layers capped at their window, the fixed state of linear-attention layers, quantized KV with its group scales and
biases, mlx-lm's quantized-KV start, and the attention scores of one prefill chunk (chunk x context x query heads
x 2 bytes, one layer at a time). On the default model with mlx-lm 0.32 and FP16 KV this matched measured peak
memory within 1% at 32k and 64k context (24.80 and 27.49 GiB). Other activations, about 1.5 GiB there, are not
counted. Stdlib only.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

QUANTIZED_KV_START = 5000  # mlx-lm's DEFAULT_QUANTIZED_KV_START: the cache is quantized once it passes this
PREFILL_STEP = 2048  # mlx-lm's default prefill chunk
GIB = 1024 ** 3
FULL, SLIDING, LINEAR = 'full', 'sliding', 'linear'


def text_config(config: dict) -> dict:
    """Vision-language configs keep the language model's fields under text_config."""
    inner = config.get('text_config') if isinstance(config.get('text_config'), dict) else {}
    return {**config, **inner}


def layer_kinds(cfg: dict) -> list:
    count = int(cfg.get('num_hidden_layers') or 0)
    names = cfg.get('layer_types')
    if isinstance(names, list) and names:
        kinds = []
        for name in names:
            name = str(name).lower()
            kinds.append(LINEAR if 'linear' in name else SLIDING if 'sliding' in name else FULL)
        return kinds
    interval = cfg.get('full_attention_interval')
    if isinstance(interval, int) and interval > 1:  # every interval-th layer is full attention, the rest linear
        return [FULL if (i + 1) % interval == 0 else LINEAR for i in range(count)]
    return [FULL] * count


def kv_bits_from(kv_config) -> tuple:
    """(bits, group size) from a kv_config.json: one setting, a list per layer or a dict per layer."""
    items = kv_config if isinstance(kv_config, list) else (
        [kv_config] if isinstance(kv_config, dict) and 'bits' in kv_config else
        list(kv_config.values()) if isinstance(kv_config, dict) else [])
    items = [i for i in items if isinstance(i, dict) and i.get('bits')]
    if not items:
        return None, None
    return (sum(float(i['bits']) for i in items) / len(items),
            int(sum(int(i.get('group_size') or 64) for i in items) / len(items)))


def bytes_per_element(bits, group: int) -> float:
    """16-bit KV is 2 bytes; quantized KV adds an fp16 scale and bias per group (about +0.5 bit at group 64)."""
    return 2.0 if not bits or bits >= 16 else bits / 8 + 4 / group


def linear_state(cfg: dict) -> int:
    """Fixed per-layer state of a linear-attention (gated delta) layer: conv state plus recurrent state."""
    hv, hk = cfg.get('linear_num_value_heads'), cfg.get('linear_num_key_heads')
    dk, dv, kernel = cfg.get('linear_key_head_dim'), cfg.get('linear_value_head_dim'), cfg.get('linear_conv_kernel_dim')
    if not all(isinstance(v, int) for v in (hv, hk, dk, dv, kernel)):
        return 0
    conv = (kernel - 1) * (2 * hk * dk + hv * dv) * 2
    recurrent = hv * dk * dv * 4  # float32 state: an upper bound
    return conv + recurrent


def estimate(config: dict, weights: int, context: int, kv_bits=None, kv_group: int = 64,
             quantized_start: int = QUANTIZED_KV_START, prefill_step: int = PREFILL_STEP) -> dict:
    cfg = text_config(config)
    kinds = layer_kinds(cfg)
    heads = cfg.get('num_key_value_heads') or cfg.get('num_attention_heads')
    head_dim = cfg.get('head_dim') or (cfg.get('hidden_size') // cfg['num_attention_heads']
                                       if cfg.get('hidden_size') and cfg.get('num_attention_heads') else None)
    if not kinds or not heads or not head_dim:
        raise ValueError('config.json has no layer count, KV heads or head size')
    quantized = bool(kv_bits) and kv_bits < 16 and context > quantized_start
    per = bytes_per_element(kv_bits if quantized else None, kv_group)
    window = cfg.get('sliding_window') or context
    tokens = {FULL: context, SLIDING: min(context, window), LINEAR: 0}
    kv = sum(2 * heads * head_dim * tokens[k] * per for k in kinds)
    state = linear_state(cfg) * kinds.count(LINEAR)
    attended = max(tokens[k] for k in kinds if k != LINEAR) if any(k != LINEAR for k in kinds) else 0
    query_heads = cfg.get('num_attention_heads') or heads
    prefill = min(prefill_step, context) * attended * query_heads * 2  # one chunk's scores, one layer at a time
    return {'context': context, 'weights_bytes': weights, 'kv_cache_bytes': int(kv), 'linear_state_bytes': state,
            'prefill_scores_bytes': int(prefill), 'total_bytes': int(weights + kv + state + prefill),
            'layers': {k: kinds.count(k) for k in (FULL, SLIDING, LINEAR) if kinds.count(k)},
            'kv_heads': heads, 'head_dim': head_dim,
            'kv_bits': kv_bits if quantized else 16, 'max_context': cfg.get('max_position_embeddings')}


def snapshot(model: str, cache: Path):
    path = Path(model).expanduser()
    if path.is_dir() and (path / 'config.json').is_file():
        return path
    from llm_roster import local_snapshot
    return local_snapshot(model, cache)


def weights_size(folder: Path) -> int:
    """Every safetensors file, an MTP head in a subfolder included; stat follows the hub's links to blobs."""
    return sum(p.stat().st_size for p in folder.rglob('*.safetensors') if p.is_file())


def gpu_budget(venv_python=None, ram_gb: int = 0) -> tuple:
    """(bytes, source): Metal's recommended working set from MLX when it runs here, else 75% of RAM as a guess."""
    python = Path(venv_python) if venv_python else None
    if python and python.is_file():
        code = ('import json, mlx.core as mx\n'
                'info = mx.device_info() if hasattr(mx, "device_info") else mx.metal.device_info()\n'
                'print(json.dumps({k: int(v) for k, v in info.items() if isinstance(v, (int, float))}))')
        try:
            out = subprocess.run([str(python), '-c', code], capture_output=True, text=True, timeout=30)
            value = json.loads(out.stdout or '{}').get('max_recommended_working_set_size')
            if value:
                return int(value), 'Metal recommended working set (MLX device_info)'
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
    return int(ram_gb * GIB * 0.75), f'guess: 75% of {ram_gb} GB RAM (MLX not available to ask Metal)'


def largest_fit(config: dict, weights: int, budget: int, kv_bits, kv_group: int, limit: int) -> int:
    low, high = 0, max(limit, 1)
    if estimate(config, weights, 1, kv_bits, kv_group)['total_bytes'] > budget:
        return 0
    while low < high:  # the estimate grows with context, so a binary search finds the edge
        mid = (low + high + 1) // 2
        if estimate(config, weights, mid, kv_bits, kv_group)['total_bytes'] <= budget:
            low = mid
        else:
            high = mid - 1
    return low


def context_fit(model: str, context: int, cache: Path, kv_bits=None, venv_python=None, ram_gb: int = 0,
                budget=None) -> dict:
    folder = snapshot(model, cache)
    if folder is None:
        raise FileNotFoundError(f'{model} is not downloaded under {cache} (pass --model with a folder that holds '
                                'config.json, or download it with `agentic-llm models --id ID --apply`)')
    config = json.loads((folder / 'config.json').read_text())
    group, source, shipped = 64, '16-bit (mlx-lm default)', None
    if (folder / 'kv_config.json').is_file():  # plain mlx-lm 0.32 does not apply it, so it is only reported
        try:
            shipped = kv_bits_from(json.loads((folder / 'kv_config.json').read_text()))[0]
        except ValueError:
            shipped = None
    if kv_bits:
        source = '--kv-bits'
    weights = weights_size(folder)
    index = folder / 'model.safetensors.index.json'
    named = set(json.loads(index.read_text()).get('weight_map', {}).values()) if index.is_file() else set()
    missing = sorted(name for name in named if not (folder / name).is_file())
    if missing or not weights:  # what is not there would count as 0 bytes, so any model would fit
        what = f'{len(missing)} of its {len(named)} weight files are missing' if missing else 'it has no .safetensors weights'
        raise FileNotFoundError(f'{model}: {what}, so its memory use is unknown; download the weights first')
    if budget is None:
        budget, budget_source = gpu_budget(venv_python, ram_gb)
    else:
        budget_source = 'given'
    result = estimate(config, weights, context, kv_bits, group)
    limit = int(result['max_context'] or max(context * 4, 262144))
    fits = result['total_bytes'] <= budget
    return {**result, 'model': model, 'snapshot': str(folder), 'kv_quantization': source,
            'kv_config_bits': shipped,
            'quantized_from_token': QUANTIZED_KV_START if kv_bits and kv_bits < 16 else None,
            'budget_bytes': budget, 'budget_source': budget_source, 'fits': fits,
            'largest_context_that_fits': largest_fit(config, weights, budget, kv_bits, group, limit),
            'not_counted': 'other activations (about 1.5 GiB on the default model), other processes'}


def fit_text(r: dict) -> str:
    gb = lambda b: f'{b / GIB:.2f} GiB'
    layers = ', '.join(f'{n} {k}' for k, n in r['layers'].items())
    lines = [f"{r['model']} at {r['context']:,} tokens: {gb(r['total_bytes'])} of {gb(r['budget_bytes'])} -> "
             f"{'fits' if r['fits'] else 'DOES NOT FIT'}",
             f"  weights {gb(r['weights_bytes'])}, KV cache {gb(r['kv_cache_bytes'])} ({layers} layers; "
             f"{r['kv_bits']}-bit KV), linear-attention state {gb(r['linear_state_bytes'])}, "
             f"prefill attention {gb(r['prefill_scores_bytes'])}",
             f"  largest context that fits: {r['largest_context_that_fits']:,} tokens"
             + (f" (model maximum {r['max_context']:,})" if r['max_context'] else ''),
             f"  budget: {r['budget_source']}; KV quantization: {r['kv_quantization']}"
             + (f", applied from token {r['quantized_from_token']:,}" if r['quantized_from_token'] else '')
             + (f"; the model ships kv_config.json ({r['kv_config_bits']:g}-bit): pass --kv-bits if your server "
                "applies it (plain mlx-lm does not)" if r.get('kv_config_bits') and r['kv_quantization'] != '--kv-bits' else ''),
             f"  not counted: {r['not_counted']}"]
    return '\n'.join(lines)
