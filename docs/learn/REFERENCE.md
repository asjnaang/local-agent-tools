# Local LLM stack reference

Generated from `docs/learn/data/` by `scripts/learn-reference.py`; edit the data, not this file.
People read [index.html](index.html) and test themselves with [quiz.html](quiz.html). Facts checked 2026-12-18.

## Layers, top to bottom

8. **Agents and clients**: The program you talk to. It builds the prompt (system text, tool definitions, history), sends it to a server, runs the tools the model asks for and loops. Ask: Who decides what to send, and what happens with the answer?
7. **Apps and model managers**: Desktop and web front ends. Most bundle a server and one or more engines, so one app name can cover three layers. Ask: How do I find, download, switch and chat with models?
6. **Server and API**: Puts an engine behind HTTP in an API dialect (OpenAI Chat Completions, OpenAI Responses, Anthropic Messages or its own). It applies the chat template and turns raw output back into text, thinking and tool calls. Ask: Which URL and which request format does the agent use?
5. **Inference engine**: Runs the model: prefill, decode, KV cache, batching, sampling. This is where llama.cpp, mlx-lm, vLLM and SGLang compete. Ask: What loads the weights and generates tokens, how fast, for how many users?
4. **Model files and quantization**: The model itself: weights in a format an engine can read, usually quantized to fewer bits, plus the tokenizer and chat template. Ask: Which file format, how many bits, which chat template?
3. **Tensor library**: The math library under the engine: ggml under llama.cpp, MLX under mlx-lm, PyTorch under vLLM and SGLang. Ask: Which library does the matrix math?
2. **Compute backend**: Vendor APIs and kernels: Metal on Apple, CUDA on NVIDIA, ROCm/HIP on AMD, Vulkan across vendors, SIMD and BLAS on CPUs. Ask: Which low-level API talks to the chip?
1. **Hardware and OS**: The machine. Fast memory size decides which models fit; memory bandwidth mostly decides how fast tokens come out. Ask: Where does the math run, and how much fast memory is there?

## 8. Agents and clients

- **Agent loop**: Prompt, model reply with tool calls, the client runs the tools, results go back in, repeat until done. Every turn resends the system prompt, tool list and history, so agents are prefill-heavy and need a large context window. Not to confuse: The model never runs tools itself; the client does. Sources: https://modelcontextprotocol.io
- **Tool calling**: The model answers with a structured request to call a named function with arguments. Needs a model trained for it, the right chat template, and a server that parses it. Small or heavily quantized models fail here first. Also in: Server and API. Not to confuse: Supports tools in an API doc does not mean every model on that server does it well. Sources: https://github.com/vllm-project/vllm/blob/main/docs/features/tool_calling.md
- **MCP (Model Context Protocol)**: An open protocol for connecting tools and data sources to agent clients. MCP sits between the agent and its tools. An inference server does not need MCP: usually the agent runs the MCP servers and sends the model plain tool definitions. A few servers, such as LM Studio's API, can call MCP tools themselves. Not to confuse: MCP is not a model API; it does not replace the OpenAI or Anthropic endpoint. Sources: https://modelcontextprotocol.io https://www.lmstudio.ai/llms-full.txt
- **Coding agents (Claude Code, Codex, OpenCode)**: Terminal agents that read and edit code; several can point at a local server instead of a cloud model. LM Studio documents Claude Code and Codex setups against its server; OptiQ's run command starts Claude Code, Codex, OpenCode and others on a local model. Not to confuse: The agent's quality depends on the model and context you give it, not on the agent alone. Sources: https://www.lmstudio.ai/llms-full.txt https://pypi.org/project/mlx-optiq/
- **LiteLLM**: A library and proxy to call many LLM providers through one interface. Useful to translate between API dialects or route one client to several local and cloud servers. Also in: Server and API. Not to confuse: A router adds a hop; it does not make the model faster. Sources: https://pypi.org/project/litellm/

## 7. Apps and model managers

- **LM Studio**: A desktop app to find, download, chat with and serve local models. Runs GGUF models with llama.cpp on Mac, Windows and Linux, and MLX models on Apple Silicon. Supports Apple Silicon Macs, x64 and ARM64 Windows PCs, and x64 and ARM64 Linux. Also in: Server and API, Inference engine. Not to confuse: LM Studio is an app over engines; GGUF versus MLX inside it is still an engine choice. Sources: https://www.lmstudio.ai/llms-full.txt https://lmstudio.ai/docs/app/basics/lmstudio-vs-llmster-vs-lms
- **Open WebUI**: A self-hosted web chat interface that talks to Ollama or OpenAI-compatible servers. Hostinger's Ollama VPS template ships it on port 8080 of the server. Not to confuse: A chat UI is not a server; it needs one behind it. Sources: https://github.com/open-webui/open-webui https://www.hostinger.com/support/9310983-how-to-use-the-ollama-vps-template/
- **Jan**: An open-source (Apache 2.0) desktop chat app that runs models offline. Runs on Windows, macOS and Linux with a bundled llama.cpp engine, serves an OpenAI-compatible API at localhost:1337 for other programs, and connects MCP tools. Also in: Server and API. Not to confuse: Like LM Studio it is an app with a server inside; the engine underneath is llama.cpp. Sources: https://github.com/janhq/jan
- **KoboldCpp**: One executable, built on llama.cpp, that runs GGUF models with a web UI and many APIs. Ready-made downloads for Windows, Linux and macOS; serves KoboldAI, OpenAI, Anthropic and Ollama-style APIs at localhost:5001. CUDA on NVIDIA and Vulkan on AMD, NVIDIA and Intel GPUs. Also in: Server and API, Inference engine. Not to confuse: Its engine is llama.cpp, so the same GGUF files and memory rules apply. Sources: https://github.com/LostRuins/koboldcpp
- **llamafile**: A model and llama.cpp packed into one file that runs on most systems without installing. Combines llama.cpp with Cosmopolitan Libc so one executable runs on most operating systems and CPU architectures. Now maintained by Mozilla.ai. Windows only runs executables under 4 GB, so bigger models load their weights from a separate file. Also in: Inference engine. Not to confuse: It is a way to package and run llama.cpp, not a different engine. Sources: https://github.com/mozilla-ai/llamafile
- **Hugging Face Hub**: Where open weights are published, in many formats and quantizations of the same model. The mlx-community organisation hosts MLX quants; many accounts publish GGUF files. Read the model card for license, chat template and recommended settings. Also in: Model files and quantization. Not to confuse: A repo name is not a quality guarantee; check who converted it and with which method. Sources: https://github.com/ml-explore/mlx-lm

## 6. Server and API

- **llama-server**: llama.cpp's HTTP server: OpenAI Chat Completions and Anthropic Messages compatible, with a built-in web chat. Key flags: -m or -hf (model), -c (context; 0 means from the model, though --fit may lower it to fit memory), --n-gpu-layers, --jinja (on by default) and --chat-template-file for tool calls, --grammar and json_schema for structured output. Also in: Inference engine. Not to confuse: Defaults change between releases (the port among them); read --help of the build you run. Sources: https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md
- **Ollama**: A model manager and local server with its own API, plus subsets of the OpenAI and Anthropic APIs, on port 11434. Runs on macOS, Windows and Linux. GGUF models run on its llama.cpp-based engine (Metal on a Mac, CUDA, ROCm or CPU elsewhere); since 0.19 (March 2026) it also runs selected models on an MLX engine on Apple Silicon, first as a preview. Default context is 4096 tokens: raise OLLAMA_CONTEXT_LENGTH for agents. Also in: Apps and model managers, Inference engine. Not to confuse: Ollama is not llama.cpp; it has its own model names, storage and defaults. Sources: https://github.com/ollama/ollama https://github.com/ollama/ollama/blob/main/docs/faq.mdx https://github.com/ollama/ollama/blob/main/docs/api/anthropic-compatibility.mdx https://ollama.com/blog/mlx
- **LM Studio server and llmster**: LM Studio's local server (default port 1234): its own REST API plus OpenAI- and Anthropic-compatible endpoints. llmster is LM Studio's headless daemon for machines without a screen; lms is its command line for both. Also in: Apps and model managers. Not to confuse: The server uses whichever engine the loaded model needs: llama.cpp for GGUF, MLX for its MLX models on Apple Silicon. Sources: https://lmstudio.ai/docs/developer/core/server https://lmstudio.ai/docs/app/basics/lmstudio-vs-llmster-vs-lms
- **optiq serve**: OptiQ's server: OpenAI and Anthropic APIs from one process on an MLX model. Point Claude Code or either SDK at the same local URL. Flags include --mtp for bundled multi-token-prediction heads. Also in: Inference engine. Not to confuse: Serving an OptiQ model with mlx-lm works but skips OptiQ's MTP and KV features. Sources: https://pypi.org/project/mlx-optiq/
- **OpenAI Chat Completions API**: POST /v1/chat/completions: the request shape almost every local server copies. Messages in, messages out, with tools, tool_calls, streaming and response_format. Compatible usually means a subset: check tool calls and streaming for your server and model. Not to confuse: OpenAI-compatible describes the request shape, not the model or the quality. Sources: https://github.com/ollama/ollama/blob/main/docs/api/openai-compatibility.mdx https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md
- **OpenAI Responses API**: POST /v1/responses: OpenAI's newer request shape, used by Codex. Items in, items out, with tools and reasoning. Codex talks to a local model through it; LM Studio serves it alongside Chat Completions. Not to confuse: Not the same as /v1/chat/completions: a server that speaks one may not speak the other. Sources: https://www.lmstudio.ai/llms-full.txt
- **Anthropic Messages API**: POST /v1/messages: the request shape Claude Code speaks. llama-server, vLLM, Ollama, LM Studio and optiq serve each document Anthropic-compatible endpoints, which lets Claude Code talk to a local model. Not to confuse: A local model behind this API is still the local model; only the request format matches. Sources: https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md https://github.com/vllm-project/vllm https://github.com/ollama/ollama/blob/main/docs/api/anthropic-compatibility.mdx https://lmstudio.ai/docs/developer/core/server https://pypi.org/project/mlx-optiq/
- **Embeddings**: Numbers that stand for a text's meaning, used to search documents for an agent (RAG). An embedding model, not a chat model, turns text into a vector; similar texts get nearby vectors. llama-server serves one with --embeddings, which limits that server to embedding models, through OpenAI-compatible embedding routes. Agents use them to find the passages worth putting in the prompt. Also in: Agents and clients. Not to confuse: Embeddings are not the chat model's answer, and a chat model is not an embedding model; run a dedicated one. Sources: https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md
- **Docker Model Runner**: Docker's way to pull and serve models, with OpenAI- and Ollama-compatible APIs. Uses llama.cpp by default on every platform, vLLM on NVIDIA GPUs (Linux x86_64, or Windows with WSL2) and Diffusers for images. It packages GGUF and safetensors files as OCI artifacts, so models move through registries like container images. Also in: Inference engine. Not to confuse: It is a model store and server around existing engines (llama.cpp, vLLM), not an engine of its own. Sources: https://docs.docker.com/ai/model-runner/
- **Tool-call parsing**: The server turns the model's tool-call text into structured tool_calls the agent can run. Each model family writes tool calls differently. vLLM needs --enable-auto-tool-choice and the right --tool-call-parser; llama-server relies on the model's Jinja template. A mismatch shows up as tool calls printed as plain text. Also in: Model files and quantization. Not to confuse: If tools fail, suspect the template or parser before the model. Sources: https://github.com/vllm-project/vllm/blob/main/docs/features/tool_calling.md https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md
- **Structured output**: Constraining generation to a grammar or JSON schema so the output always parses. llama-server takes GBNF grammars and json_schema; vLLM uses xgrammar or guidance. Also in: Inference engine. Not to confuse: Valid JSON is not correct JSON: the schema guarantees shape, not truth. Sources: https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md https://github.com/vllm-project/vllm

## 5. Inference engine

- **llama.cpp**: The C/C++ engine on ggml that runs GGUF models on almost any hardware, with its own server. Backends: CPU, Metal, CUDA, HIP, Vulkan, SYCL and more. llama-server (also llama serve) speaks the OpenAI Chat Completions and Anthropic Messages APIs, supports tool calls through Jinja templates, grammars and JSON schema output. Best for single users and mixed hardware. Also in: Tensor library, Server and API. Not to confuse: llama.cpp is not Ollama or LM Studio, though both build on its code for GGUF models. Sources: https://github.com/ggml-org/llama.cpp https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md
- **mlx-lm**: The MLX package to run, convert, quantize and fine-tune LLMs on Apple Silicon. Command-line tools include mlx_lm.generate, mlx_lm.chat, mlx_lm.convert and mlx_lm.server. Loads Hugging Face models and mlx-community quants. Also in: Server and API. Not to confuse: mlx-lm is the engine; MLX is the framework below it; mlx-vlm is the sibling for vision models. Sources: https://github.com/ml-explore/mlx-lm https://pypi.org/project/mlx-lm/
- **vLLM**: A high-throughput serving engine built for many concurrent requests. PagedAttention for KV memory, continuous batching, structured output (xgrammar, guidance), an OpenAI-compatible server plus Anthropic Messages API. Runs on NVIDIA, AMD and Intel GPUs and CPUs, with plugins for TPUs and Apple Silicon (vllm-metal). No native Windows: use WSL. Also in: Server and API. Not to confuse: vLLM shines with many users; for one person on a laptop it is rarely faster than llama.cpp or MLX. Sources: https://github.com/vllm-project/vllm https://github.com/vllm-project/vllm-metal
- **SGLang**: A fast serving framework known for RadixAttention, which reuses shared prompt prefixes across requests. Strong for agents and multi-turn traffic that resend the same long prefix. Supports NVIDIA, AMD, TPUs, Intel, Ascend and Apple Silicon (Metal/MLX). Also in: Server and API. Not to confuse: SGLang and vLLM sit in the same layer; pick by your model, hardware and traffic, not by name. Sources: https://github.com/sgl-project/sglang https://arxiv.org/abs/2312.07104
- **TensorRT-LLM**: NVIDIA's optimized LLM inference library, NVIDIA GPUs only. Its README calls it PyTorch-native, with NVIDIA's own kernels; the older path compiles TensorRT engines. Top throughput on supported NVIDIA hardware in exchange for more setup work. Not to confuse: Not usable on Mac, AMD or CPU-only machines. Sources: https://github.com/NVIDIA/TensorRT-LLM https://pypi.org/project/tensorrt-llm/
- **ExLlamaV3**: An inference library for running local LLMs on consumer GPUs: NVIDIA with CUDA (Linux, Windows), AMD Radeon (RDNA) with ROCm on Linux. Popular with single-GPU users who want large models in limited VRAM, using its own EXL3 quantization. Not to confuse: It needs its own EXL3 files, not GGUF or MLX. Sources: https://pypi.org/project/exllamav3/
- **mistral.rs**: A Rust inference engine with its own server. An alternative to llama.cpp for people who want a Rust codebase. Also in: Server and API. Not to confuse: Despite the name it runs many model families, not only Mistral. Sources: https://github.com/EricLBuehler/mistral.rs https://pypi.org/project/mistralrs/
- **Hugging Face transformers**: The reference Python library for running and fine-tuning models. Often the first place a new architecture works. Serving engines (vLLM, SGLang, TGI before it) exist because plain transformers is not built for fast multi-user serving. TGI itself is now in maintenance mode. Not to confuse: Runs a model does not mean serves it efficiently. Sources: https://github.com/huggingface/transformers https://github.com/huggingface/text-generation-inference
- **OptiQ (mlx-optiq)**: A local-LLM stack for Apple Silicon: a quantizer, an MLX runtime and server, a web workbench and an agent launcher in one package. optiq convert (mixed-precision quant), optiq serve (OpenAI and Anthropic APIs from one process, mixed-precision KV cache, --mtp or --drafter speculative decoding, SSD expert streaming for large MoE), optiq lab (web UI), optiq run claude (starts a coding agent on the local model). Quantizing and inference need Apple Silicon. Also in: Model files and quantization, Server and API, Apps and model managers, Agents and clients. Not to confuse: Not a separate tensor library: it runs on MLX. Sources: https://pypi.org/project/mlx-optiq/
- **KV cache**: Stored attention keys and values for every token already seen, so the model does not recompute them. It grows linearly with context length and with concurrent requests, and can rival the weights in size at long context. Some engines quantize it (OptiQ's mixed-precision KV) or page it (vLLM). Not to confuse: A model that loads may still run out of memory once the conversation gets long: the KV cache grew. Sources: https://github.com/vllm-project/vllm https://pypi.org/project/mlx-optiq/
- **Prefill and decode**: Prefill reads the whole prompt at once (compute-bound, sets time to first token); decode writes one token at a time (memory-bandwidth-bound, sets tokens per second). Agents send long prompts, so prefill speed and prefix caching matter as much as decode speed. Not to confuse: A single tokens-per-second number hides which of the two was measured. Sources: https://arxiv.org/abs/2312.07104
- **Continuous batching**: Adding and removing requests from the running batch at every step, so a GPU serves many users at once. The core of vLLM and SGLang throughput. Single-user engines gain little from it. Not to confuse: Throughput (all users together) and latency (one user) are different goals. Sources: https://github.com/vllm-project/vllm
- **PagedAttention**: vLLM's method of storing the KV cache in fixed-size blocks, like virtual memory pages, to avoid waste. Lets more requests share GPU memory. vllm-metal brought a paged kernel to Apple Silicon. Not to confuse: It manages KV memory; it does not compress weights. Sources: https://github.com/vllm-project/vllm https://github.com/vllm-project/vllm-metal
- **Prefix caching (RadixAttention)**: Reusing the KV cache of a prompt start that an earlier request already processed. Agents resend the same system prompt and tool list every turn, so prefix reuse cuts prefill time sharply. SGLang's RadixAttention is the best-known design; other engines have their own versions. Not to confuse: A changed character early in the prompt breaks reuse from that point on. Sources: https://arxiv.org/abs/2312.07104 https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md
- **Speculative decoding (draft, MTP)**: A cheap guesser proposes several tokens and the main model checks them in one pass, keeping the same output. The guesser can be a small draft model or multi-token-prediction (MTP) heads shipped with the model. OptiQ exposes --mtp and --drafter; llama.cpp has draft-model flags. Not to confuse: It changes speed, not answers; gains depend on how often guesses are accepted. Sources: https://pypi.org/project/mlx-optiq/ https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md
- **Context window**: How many tokens the server will hold for one request: prompt plus answer. The model's trained maximum and the server's configured value differ. Ollama defaults to 4096 tokens unless OLLAMA_CONTEXT_LENGTH says otherwise. llama-server's default -c 0 asks for the model's maximum, but --fit (on by default) can lower an unset context to fit memory, down to --fit-ctx (4096). Also in: Server and API, Agents and clients. Not to confuse: An agent prompt with tool definitions can outgrow a small default. Ollama then drops the oldest non-system messages without an error, so earlier steps and tool results vanish; llama-server instead refuses the request with an error and leaves trimming to the client. Set the context explicitly for agents. Sources: https://github.com/ollama/ollama/blob/main/docs/faq.mdx https://github.com/ollama/ollama/blob/main/server/prompt.go https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md https://github.com/ggml-org/llama.cpp/issues/17284
- **GPU layer offload**: Putting some model layers on the GPU and the rest on the CPU when VRAM is too small. llama.cpp's --n-gpu-layers controls it (a number, auto or all). Each layer left on the CPU slows every token. Not to confuse: Fits is not fast: a model split across GPU and CPU runs near CPU speed for its CPU part. Sources: https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md
- **Sampling settings**: temperature, top_p, top_k and penalties decide how the next token is picked. Model cards recommend values, and a value sent in the request replaces the server default. Benchmarks are only comparable at the same settings. Also in: Server and API. Not to confuse: A sampling flag on the server does nothing if the client sends its own value. Sources: https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md
- **Foundry Local**: Microsoft's local model runner on ONNX Runtime, with an OpenAI-compatible API. Detects the machine's hardware and picks an execution provider and device (NPU, GPU or CPU). Runs on Windows, macOS on Apple Silicon and Linux. Apps usually call it in-process through its SDK; an optional server shares a model with other programs. It is built for one user on one device, without continuous batching. Also in: Server and API. Not to confuse: It runs ONNX models through ONNX Runtime, not GGUF through llama.cpp, and it is not meant to serve many users; use vLLM or SGLang for that. Sources: https://github.com/microsoft/Foundry-Local

## 4. Model files and quantization

- **safetensors (Hugging Face weights)**: The safe tensor file format most models are first released in on Hugging Face. Read by transformers, vLLM and SGLang. mlx-lm converts and quantizes such a model into an MLX model (mlx_lm.convert); llama.cpp needs a GGUF conversion. Not to confuse: The same model name on the Hub exists in several formats; download the one your engine loads. Sources: https://github.com/huggingface/safetensors https://github.com/ml-explore/mlx-lm
- **GGUF**: llama.cpp's single-file model format: weights plus tokenizer and chat template metadata. Loaded by llama.cpp and everything built on it (LM Studio's GGUF engine, many wrappers). llama-server takes the chat template from the GGUF metadata unless you override it. Not to confuse: GGUF is a container; Q4_K_M or Q8_0 inside the file name is the quantization. Sources: https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md https://github.com/ggml-org/ggml
- **MLX model (mlx-community)**: A model converted, and usually quantized, for MLX; many are published under mlx-community on Hugging Face. Names like Llama-3.2-3B-Instruct-4bit tell you the bit width. mlx-lm, OptiQ and LM Studio's MLX engine load them. Not to confuse: An MLX model does not load in llama.cpp, and a GGUF does not load in mlx-lm. Sources: https://github.com/ml-explore/mlx-lm
- **Quantization**: Storing weights in fewer bits so the model is smaller and faster to read. Size scales with bits: 4-bit weights take about a quarter of 16-bit. Quality drops slowly from 8 to 4 bits and faster below that; how much depends on the model and the method. Not to confuse: Quantizing weights does not shrink the KV cache; that is a separate setting. Sources: https://github.com/ml-explore/mlx-lm https://arxiv.org/abs/2210.17323
- **GGUF quant names (Q4_K_M, Q8_0)**: llama.cpp's quantization labels: the number is roughly the bit width, K marks the k-quant family, S/M/L the size variant. Q8_0 is close to the original; Q4_K_M is a common size and quality balance. Compare quants of the same model on your own task before choosing. Not to confuse: Q4 in a GGUF and 4bit in an MLX name are different methods; equal bits do not mean equal quality. Sources: https://github.com/ggml-org/llama.cpp
- **AWQ and GPTQ**: 4-bit weight quantization methods common on GPU serving engines such as vLLM. Both calibrate on sample data to keep the most important weights accurate. Pick the variant your engine documents as supported. Not to confuse: They are methods, not file formats; the files are usually safetensors. Sources: https://arxiv.org/abs/2306.00978 https://arxiv.org/abs/2210.17323
- **FP8**: 8-bit floating point weights (and sometimes activations) for GPUs with FP8 support. Halves memory against 16-bit with small quality loss; speed gains need hardware FP8 support in the GPU. Not to confuse: FP8 is not the same as 8-bit integer quants like Q8_0. Sources: https://github.com/vllm-project/vllm
- **OptiQ mixed precision**: mlx-optiq measures each layer's sensitivity and gives different layers different bit widths, instead of 4 bits everywhere. Its OptiQ-4bit models on mlx-community load in mlx-lm. The same package also serves models (optiq serve, OpenAI and Anthropic APIs, --mtp speculative decoding) and launches coding agents (optiq run claude). One name, four layers. Also in: Inference engine, Server and API, Agents and clients. Not to confuse: OptiQ is a quantizer plus a server plus a launcher; ask which part someone means. Sources: https://pypi.org/project/mlx-optiq/
- **Chat template**: The Jinja template that turns a list of messages and tools into the exact text the model was trained on. Ships with the model (in GGUF metadata or the tokenizer config). A wrong template gives worse answers and broken tool calls; llama-server uses Jinja templates and accepts an override file. Also in: Server and API. Not to confuse: Two servers running the same weights can answer differently because they apply different templates. Sources: https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md
- **Tokenizer**: Splits text into the token ids the model reads and writes. Context length, speed (tokens per second) and prices are all counted in tokens of this model's tokenizer, so token counts differ across models. Not to confuse: A token is not a word; counts from one model do not transfer to another. Sources: https://github.com/ml-explore/mlx-lm
- **Transformer and attention**: The network design behind nearly every LLM: stacked layers built on attention. Each layer lets every token look at the tokens before it (attention) and then transforms the result. The weights file holds these layers; the engine runs them once per token. Attention's keys and values for past tokens are what the KV cache stores, which is why memory grows with context. Also in: Inference engine. Not to confuse: Transformer is the architecture; the transformers library from Hugging Face is one engine that runs it. Sources: https://arxiv.org/abs/1706.03762
- **LoRA adapter**: A small add-on file that fine-tunes a base model without changing its weights. LoRA freezes the base weights and trains small low-rank matrices for each layer, so an adapter is a fraction of the model's size. llama-server loads adapters with --lora or --lora-scaled, and can switch them at run time through POST /lora-adapters. Also in: Inference engine. Not to confuse: An adapter only works with the exact base model it was trained on; it is not a model by itself. Sources: https://arxiv.org/abs/2106.09685 https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md
- **Mixture of Experts (MoE)**: A model with many expert blocks where each token uses only a few, written like 35B-A3B (35B total, about 3B active). Memory must hold all experts (unless the runtime streams them, as OptiQ does from SSD), but decode speed follows the active parameters. That is why a 35B-A3B model can decode faster than a dense 27B. Also in: Inference engine. Not to confuse: Active parameters set speed; total parameters set memory. Sources: https://pypi.org/project/mlx-optiq/

## 3. Tensor library

- **ggml**: The C tensor library under llama.cpp, with backends for CPU, Metal, CUDA, HIP, Vulkan and more. GGUF is ggml's model file format. Tools built on llama.cpp (LM Studio's GGUF engine, many wrappers) inherit ggml's backends. Not to confuse: ggml is the library; llama.cpp is the engine built on it. Sources: https://github.com/ggml-org/ggml https://github.com/ggml-org/llama.cpp
- **MLX**: Apple's array framework for Apple Silicon, built around unified memory. mlx-lm, mlx-vlm, OptiQ, vllm-metal and LM Studio's MLX engine all run on it. Built for Apple Silicon; it also has a CUDA backend on Linux (pip install mlx[cuda]) and a CPU build, but the MLX model ecosystem is used almost entirely on Macs. Not to confuse: MLX is the framework; mlx-lm is the LLM package on top of it. Sources: https://github.com/ml-explore/mlx https://pypi.org/project/mlx/
- **OpenVINO**: Intel's runtime for running models on Intel CPUs, GPUs and NPUs. OpenVINO GenAI adds LLM pipelines on top of the OpenVINO Runtime, with C++, Python and Node.js APIs. Models are exported from Hugging Face to OpenVINO IR with optimum-cli export openvino; OpenVINO Model Server serves them with continuous batching. Also in: Compute backend, Inference engine. Not to confuse: It needs its own OpenVINO IR files, not GGUF or MLX, and it targets Intel hardware. Sources: https://github.com/openvinotoolkit/openvino.genai
- **PyTorch**: The general deep-learning framework under Hugging Face transformers, vLLM and SGLang. Data-center engines build on PyTorch and add their own CUDA kernels. vllm-metal joins MLX and PyTorch to run vLLM on a Mac. Not to confuse: Having PyTorch installed does not make a model fast; the serving engine on top does. Sources: https://github.com/vllm-project/vllm https://github.com/vllm-project/vllm-metal
- **TensorRT**: NVIDIA's inference compiler; TensorRT-LLM's older engine path builds on it. Compiles and tunes models for specific NVIDIA GPUs. Highest effort, NVIDIA only. Not to confuse: TensorRT is the compiler; TensorRT-LLM is the LLM engine, and its current default runs on PyTorch rather than compiled TensorRT engines. Sources: https://github.com/NVIDIA/TensorRT-LLM

## 2. Compute backend

- **Metal**: Apple's GPU API; MLX and llama.cpp's Metal build run on it. On a Mac every GPU-accelerated engine ends up on Metal, whether through MLX (mlx-lm, OptiQ, vllm-metal, LM Studio's MLX engine) or ggml (llama.cpp, LM Studio's GGUF engine). Not to confuse: Metal is the GPU API; MLX is the library on top of it. They are different layers. Sources: https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md https://github.com/ml-explore/mlx
- **CUDA**: NVIDIA's GPU platform; the default target of vLLM, SGLang and TensorRT-LLM. llama.cpp has a CUDA build; vLLM, SGLang and TensorRT-LLM are CUDA-first. Driver, CUDA and engine versions must match, which is the most common install failure. Not to confuse: CUDA is not a model format or an engine; it is how the engine talks to an NVIDIA GPU. Sources: https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md https://github.com/NVIDIA/TensorRT-LLM
- **ROCm / HIP**: AMD's GPU platform; HIP is its CUDA-like programming layer. llama.cpp builds with HIP for AMD GPUs; vLLM and SGLang support AMD Instinct GPUs. Not to confuse: ROCm support differs by GPU model and OS; check the card is listed before buying. Sources: https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md
- **Vulkan**: A cross-vendor GPU API; llama.cpp's Vulkan build runs on NVIDIA, AMD and Intel GPUs. Useful on Windows or Linux machines where CUDA or ROCm is unavailable or painful to install. Not to confuse: Portable is not always fastest: on NVIDIA, the CUDA build is the usual first choice. Sources: https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md
- **SYCL**: The backend llama.cpp uses for Intel GPUs. One of llama.cpp's documented build targets, next to Metal, CUDA, HIP, Vulkan, MUSA and CPU. Not to confuse: Intel GPU support also exists in vLLM and SGLang through their own paths. Sources: https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md
- **CPU SIMD and BLAS**: Vector instructions plus BLAS libraries (Accelerate, OpenBLAS, oneMKL) for CPU math. llama.cpp's CPU build uses SIMD directly and can link a BLAS library, which mainly speeds up prompt processing. Not to confuse: BLAS helps prefill; it does not lift the RAM-bandwidth limit on decode. Sources: https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md
- **FlashAttention**: An attention kernel that avoids building the full attention matrix, so long prompts use less memory and run faster. A kernel technique, not a product: many engines ship their own implementation and turn it on by default or with a flag. Not to confuse: It speeds attention; it does not shrink the weights. Sources: https://arxiv.org/abs/2205.14135

## 1. Hardware and OS

- **Apple Silicon Mac**: CPU and GPU share one pool of unified memory, so the GPU can use most of the RAM for weights. No separate VRAM: a 64 GB Mac can hold models a 24 GB graphics card cannot. macOS caps how much memory the GPU may wire; mlx-lm documents raising it with sudo sysctl iogpu.wired_limit_mb=N for large models. Runs Metal, MLX and llama.cpp; CUDA does not exist on a Mac. Not to confuse: Unified memory is not unlimited VRAM: the OS, apps and the KV cache share the same pool. Sources: https://github.com/ml-explore/mlx-lm https://github.com/ml-explore/mlx
- **NVIDIA GPU**: A graphics card with its own VRAM, driven by CUDA; the widest-supported hardware for LLM engines. For full speed the weights and KV cache must fit in VRAM. llama.cpp can keep only some layers on the GPU (--n-gpu-layers) and run the rest on the CPU, which works but is much slower. Not to confuse: System RAM is not VRAM: a 24 GB card with 128 GB of RAM still fits about 24 GB at GPU speed. Sources: https://github.com/ggml-org/llama.cpp/blob/master/tools/server/README.md https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md
- **AMD GPU**: Runs LLMs through ROCm/HIP or Vulkan; data-center Instinct cards are supported by vLLM and SGLang. llama.cpp builds for HIP (ROCm) and for Vulkan. SGLang lists Instinct MI300X and newer; vLLM lists AMD GPUs among its supported hardware. Not to confuse: CUDA-only tools (TensorRT-LLM) do not run on AMD. Sources: https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md https://github.com/sgl-project/sglang https://github.com/vllm-project/vllm
- **CPU only**: Runs anywhere, slowly; fine for small quantized models and tests. llama.cpp runs on plain CPUs (x86 and ARM) using SIMD and optional BLAS. Each generated token reads every active weight from RAM, so memory bandwidth, not core count alone, sets the speed. Not to confuse: More cores help prefill more than decode; decode is mostly limited by RAM bandwidth. Sources: https://github.com/ggml-org/llama.cpp/blob/master/docs/build.md
- **NVIDIA AI box (DGX Spark and similar)**: A small NVIDIA machine that runs the full CUDA stack on a desk. DGX Spark has 128 GB of unified memory shared by CPU and GPU (like a Mac), 273 GB/s of memory bandwidth and a 20-core Arm CPU. Large models fit; decode is slower than on a desktop GPU with faster memory. Treat it as Arm64 Linux with CUDA: vLLM, SGLang, TensorRT-LLM and llama.cpp apply, and SGLang lists DGX Spark as supported. Not to confuse: Arm64, not x86: a wheel or container built only for x86 will not install. Metal does not exist here. Sources: https://docs.nvidia.com/dgx/dgx-spark/hardware.html https://github.com/sgl-project/sglang
- **Cloud VPS (CPU)**: A rented virtual server without a GPU, for example a Hostinger KVM VPS with its Ollama template. Hostinger's Ollama VPS template comes with Ollama, a Llama 3 model and Open WebUI; its guide ties speed to the number of CPU cores. Good for small models, private demos and always-on endpoints, not for large models. Not to confuse: A VPS plan is not a GPU plan; GPU hosting is a separate product billed by the hour. Sources: https://www.hostinger.com/support/9310983-how-to-use-the-ollama-vps-template/
- **Cloud GPU**: GPUs rented by the hour; the usual home for vLLM or SGLang serving many users. Hostinger, among many providers, rents NVIDIA GPUs by the hour and offers Ollama with Open WebUI on them, or your own vLLM. Run a Linux CUDA stack, keep the server port private or behind authentication, and delete the instance when you finish: Hostinger bills every hour it exists, idle or not. Not to confuse: An open model server on a public IP is an open door: local servers usually ship without auth. Sources: https://www.hostinger.com/gpu-hosting https://github.com/vllm-project/vllm
- **WSL2 (Windows Subsystem for Linux)**: How Linux-only engines run on Windows. vLLM's docs say it does not support Windows natively and point to WSL. llama.cpp, Ollama and LM Studio run natively on Windows. Not to confuse: Native Windows apps and WSL see different file systems and ports; point the agent at the one that runs the server. Sources: https://github.com/vllm-project/vllm/blob/main/docs/getting_started/installation/gpu.md

## One request, end to end

1. **The agent builds the prompt** (Agents and clients): System prompt, tool definitions, history and your message become one request. Agent prompts are often tens of thousands of tokens.
2. **It sends one HTTP request** (Agents and clients): To a URL such as localhost, in one API dialect: OpenAI /v1/chat/completions, OpenAI /v1/responses or Anthropic /v1/messages.
3. **The server applies the chat template** (Server and API): Messages and tools become the exact text the model was trained on, then token ids. The wrong template quietly breaks tool calls.
4. **The engine schedules it** (Inference engine): It joins a batch, and any prompt prefix already in the cache is reused instead of recomputed.
5. **Prefill** (Inference engine): The rest of the prompt is processed in parallel and fills the KV cache. Compute-bound. Sets the time to first token.
6. **Decode** (Inference engine): One token at a time, each reading every active weight from memory. Bound by the hardware's memory bandwidth. Sets tokens per second.
7. **Sampling** (Inference engine): temperature, top_p and any grammar or JSON schema pick the next token.
8. **The server parses and streams** (Server and API): Output is split into text, thinking and tool calls, then streamed back in the same API dialect.
9. **The agent acts and loops** (Agents and clients): It runs the requested tool, appends the result and sends the next request, with the whole history again.

## Setups

### Mac (Apple Silicon)

One person, private, offline. Unified memory lets large models fit.

Typical stack: Hardware and OS: Apple Silicon Mac; Compute backend: Metal; Tensor library: MLX, ggml; Model files and quantization: MLX model (mlx-community), GGUF, OptiQ mixed precision; Inference engine: mlx-lm, llama.cpp, OptiQ (mlx-optiq); Server and API: optiq serve, llama-server, Ollama, LM Studio server and llmster; Apps and model managers: LM Studio, Jan; Agents and clients: Coding agents (Claude Code, Codex, OpenCode), MCP (Model Context Protocol).

- Start: New to it: LM Studio, pick an MLX model, chat.
- Start: For an agent: a server with an Anthropic or OpenAI endpoint (optiq serve, llama-server, Ollama or LM Studio) and a context window that fits the agent's prompt.
- Start: For scripts: mlx-lm in Python.
- Watch out: Memory is shared with apps, browsers and emulators: leave headroom.
- Watch out: macOS limits GPU-wired memory; mlx-lm documents raising iogpu.wired_limit_mb for big models.
- Watch out: Download MLX models for MLX engines and GGUF for llama.cpp.
- Watch out: CUDA tools and TensorRT-LLM do not exist here; vLLM and SGLang need their Apple Silicon paths.

### Windows with an NVIDIA GPU

Gaming or workstation PCs. Fast while the model fits in VRAM.

Typical stack: Hardware and OS: NVIDIA GPU, WSL2 (Windows Subsystem for Linux); Compute backend: CUDA, Vulkan; Tensor library: ggml, PyTorch; Model files and quantization: GGUF, GGUF quant names (Q4_K_M, Q8_0), AWQ and GPTQ; Inference engine: llama.cpp, ExLlamaV3, vLLM; Server and API: llama-server, Ollama, LM Studio server and llmster; Apps and model managers: LM Studio, Jan, KoboldCpp; Agents and clients: Coding agents (Claude Code, Codex, OpenCode).

- Start: LM Studio or Ollama natively for a quick start.
- Start: llama.cpp's CUDA build for control over flags.
- Start: vLLM or SGLang only inside WSL2: vLLM does not support Windows natively.
- Watch out: Pick a quant that fits in VRAM with room for the KV cache; spilling layers to the CPU is slow.
- Watch out: Keep the NVIDIA driver and CUDA versions in line with the engine build.
- Watch out: A server inside WSL2 and an agent on Windows may not see each other's localhost the way you expect.

### Windows without NVIDIA (AMD, Intel or CPU)

Laptops and AMD or Intel desktops.

Typical stack: Hardware and OS: AMD GPU, CPU only; Compute backend: Vulkan, CPU SIMD and BLAS, SYCL; Tensor library: ggml, OpenVINO; Model files and quantization: GGUF, GGUF quant names (Q4_K_M, Q8_0); Inference engine: llama.cpp, Foundry Local; Server and API: llama-server, Ollama, LM Studio server and llmster; Apps and model managers: LM Studio, Jan, KoboldCpp; Agents and clients: Coding agents (Claude Code, Codex, OpenCode).

- Start: LM Studio or Ollama to start.
- Start: llama.cpp's Vulkan build for AMD and Intel GPUs; SYCL for Intel GPUs.
- Start: Small models (a few billion parameters, 4-bit) on CPU only.
- Watch out: CUDA-only engines will not run.
- Watch out: Expect CPU-only decode to be limited by RAM bandwidth.

### Linux with NVIDIA GPUs

Workstations and servers; the best-supported platform for every engine.

Typical stack: Hardware and OS: NVIDIA GPU; Compute backend: CUDA, FlashAttention; Tensor library: PyTorch, ggml, TensorRT; Model files and quantization: safetensors (Hugging Face weights), FP8, AWQ and GPTQ, GGUF; Inference engine: vLLM, SGLang, TensorRT-LLM, llama.cpp; Server and API: OpenAI Chat Completions API, Anthropic Messages API, llama-server, Docker Model Runner; Apps and model managers: Open WebUI; Agents and clients: Coding agents (Claude Code, Codex, OpenCode), LiteLLM.

- Start: One user: llama.cpp (CUDA) or Ollama.
- Start: Many users or an agent fleet: vLLM or SGLang.
- Start: Maximum NVIDIA throughput with more setup: TensorRT-LLM.
- Watch out: Driver, CUDA and engine versions must match.
- Watch out: Set the tool-call parser (vLLM) or chat template (llama.cpp) for the model family.
- Watch out: Bind servers to localhost or put authentication in front.

### Linux with AMD GPUs

Radeon workstations and Instinct servers.

Typical stack: Hardware and OS: AMD GPU; Compute backend: ROCm / HIP, Vulkan; Tensor library: PyTorch, ggml; Model files and quantization: safetensors (Hugging Face weights), GGUF; Inference engine: vLLM, SGLang, llama.cpp, ExLlamaV3; Server and API: OpenAI Chat Completions API, llama-server; Apps and model managers: Open WebUI; Agents and clients: Coding agents (Claude Code, Codex, OpenCode).

- Start: llama.cpp with HIP (ROCm), or Vulkan when ROCm does not support the card.
- Start: vLLM or SGLang on supported Instinct GPUs.
- Watch out: Check that ROCm supports your exact GPU before planning around it.
- Watch out: TensorRT-LLM is NVIDIA only.

### NVIDIA AI box (DGX Spark and similar)

A desk-side CUDA machine for larger models than a gaming card holds.

Typical stack: Hardware and OS: NVIDIA AI box (DGX Spark and similar); Compute backend: CUDA; Tensor library: PyTorch, ggml, TensorRT; Model files and quantization: safetensors (Hugging Face weights), FP8, GGUF; Inference engine: vLLM, SGLang, TensorRT-LLM, llama.cpp; Server and API: OpenAI Chat Completions API, Anthropic Messages API; Apps and model managers: Open WebUI; Agents and clients: Coding agents (Claude Code, Codex, OpenCode).

- Start: Treat it as Linux with NVIDIA: the same engines and the same version rules apply.
- Start: Use the vendor's or the engine's recipe for that hardware before tuning by hand.
- Watch out: It is Arm64 Linux: x86-only wheels and containers will not install.
- Watch out: Metal tools such as OptiQ do not run here; MLX has a CUDA backend, but it is not the usual choice.
- Watch out: Check each engine lists your box before assuming support.

### Cloud VPS without GPU (for example Hostinger)

An always-on private endpoint for small models, demos and light tasks.

Typical stack: Hardware and OS: Cloud VPS (CPU), CPU only; Compute backend: CPU SIMD and BLAS; Tensor library: ggml; Model files and quantization: GGUF, GGUF quant names (Q4_K_M, Q8_0); Inference engine: llama.cpp; Server and API: Ollama, llama-server; Apps and model managers: Open WebUI; Agents and clients: LiteLLM.

- Start: Hostinger's Ollama VPS template installs Ollama, a Llama 3 model and Open WebUI.
- Start: Or llama.cpp's CPU build with a small 4-bit GGUF.
- Watch out: Speed depends on CPU cores and RAM bandwidth; large models are impractically slow.
- Watch out: Never expose the model port without authentication.
- Watch out: Raise Ollama's default 4096-token context before connecting an agent.

### Cloud GPU (rented by the hour)

Serving many users or models too large for your own machine.

Typical stack: Hardware and OS: Cloud GPU, NVIDIA GPU; Compute backend: CUDA; Tensor library: PyTorch; Model files and quantization: safetensors (Hugging Face weights), FP8, AWQ and GPTQ; Inference engine: vLLM, SGLang; Server and API: OpenAI Chat Completions API, Anthropic Messages API; Apps and model managers: Open WebUI; Agents and clients: Coding agents (Claude Code, Codex, OpenCode), LiteLLM.

- Start: Run vLLM or SGLang with the model's recommended flags.
- Start: Put authentication and TLS in front of the endpoint.
- Start: Delete the instance when you finish: an idle GPU instance is still billed by the hour.
- Watch out: Weights download on every fresh instance unless you keep a volume.
- Watch out: Measure throughput at your real concurrency, not with one request.

## Questions to ask before switching tools

- **Which layer does this tool replace?** Tools in the same layer compete; tools in different layers stack. Swapping LM Studio for llama.cpp changes the app, the server or nothing, depending on what you used.
- **Does it have a backend for my hardware?** CUDA-only engines do not run on a Mac, and Mac tools are built around Metal. Check the backend list before you plan around a tool.
- **Which weight format does it load?** GGUF, MLX and safetensors quants are separate downloads; same model name, different files.
- **Which API does my agent speak, and does the server support tools and streaming in it?** Compatible usually means a subset.
- **Does the server apply this model's chat template and tool-call format?** Most broken local agents are a template or parser problem.
- **What context length does it really serve?** Defaults can be far below the model's maximum and below an agent's prompt.
- **One user or many?** Batching engines win with many users; single-user engines often win on a laptop.
- **Will weights plus KV cache plus everything else fit?** Budget for the context you will use, not the empty model.
- **Am I comparing like with like?** Same model, quant, context, sampling and flags, measured more than once.

## Quiz

Questions per level: easy 10, medium 10, hard 10. Answers are in `data/quiz.js`; take the quiz in quiz.html before reading them.
