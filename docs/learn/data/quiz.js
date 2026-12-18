/* Quiz: 10 questions per level. Edit the JSON after "=".
   "answer" lists indexes into "options" (0-based); the quiz shuffles options on every run.
   easy and medium have exactly one answer, with options of similar length and kind.
   hard is select-all-that-apply with six options; vary the number of right answers (2 to 5)
   so counting is no hint. "terms" link to stack.js ids. */
window.LEARN_QUIZ = {
 "checked": "2026-12-18",
 "levels": [
  {
   "id": "easy",
   "name": "Easy",
   "blurb": "Ten basics: what each word is and where it sits.",
   "mode": "one"
  },
  {
   "id": "medium",
   "name": "Medium",
   "blurb": "Ten real situations with close options. Pick the best one.",
   "mode": "one"
  },
  {
   "id": "hard",
   "name": "Hard",
   "blurb": "Ten select-all questions. Only the exact set counts.",
   "mode": "many"
  }
 ],
 "questions": [
  {
   "id": "e1",
   "level": "easy",
   "layer": "backend",
   "terms": [
    "cuda"
   ],
   "q": "Which layer does CUDA belong to?",
   "options": [
    "Compute backend",
    "Inference engine",
    "Model file format",
    "Agent"
   ],
   "answer": [
    0
   ],
   "why": "CUDA is NVIDIA's platform for talking to the GPU. Engines such as vLLM or llama.cpp run on top of it."
  },
  {
   "id": "e2",
   "level": "easy",
   "layer": "weights",
   "terms": [
    "gguf"
   ],
   "q": "What is GGUF?",
   "options": [
    "A model file format for llama.cpp",
    "An API for programming the GPU directly",
    "A protocol for agent tools",
    "A web chat front end"
   ],
   "answer": [
    0
   ],
   "why": "GGUF is llama.cpp's single-file model format, holding weights plus tokenizer and chat template metadata."
  },
  {
   "id": "e3",
   "level": "easy",
   "layer": "framework",
   "terms": [
    "mlx"
   ],
   "q": "Which is Apple's array framework built around unified memory?",
   "options": [
    "MLX",
    "CUDA",
    "ROCm",
    "TensorRT"
   ],
   "answer": [
    0
   ],
   "why": "MLX is Apple's framework for Apple Silicon (it also has a CUDA backend on Linux). CUDA is NVIDIA's GPU platform, ROCm is AMD's, and TensorRT is NVIDIA's inference compiler."
  },
  {
   "id": "e4",
   "level": "easy",
   "layer": "weights",
   "terms": [
    "quantization"
   ],
   "q": "What does quantizing a model do?",
   "options": [
    "Stores weights in fewer bits",
    "Adds layers to the model",
    "Raises the model's context window",
    "Trains it on new data"
   ],
   "answer": [
    0
   ],
   "why": "Fewer bits per weight make the model smaller and faster to read, at some cost in quality."
  },
  {
   "id": "e5",
   "level": "easy",
   "layer": "engine",
   "terms": [
    "kv-cache"
   ],
   "q": "What is the KV cache?",
   "options": [
    "Saved attention keys and values",
    "A folder of downloaded model files",
    "A list of stored API keys",
    "The chat app's browser cache"
   ],
   "answer": [
    0
   ],
   "why": "The engine keeps keys and values for tokens already processed so it does not recompute them; it grows with context length."
  },
  {
   "id": "e6",
   "level": "easy",
   "layer": "app",
   "terms": [
    "lm-studio"
   ],
   "q": "Which of these is a desktop app that can also run a local model server?",
   "options": [
    "LM Studio",
    "ggml",
    "Metal",
    "safetensors"
   ],
   "answer": [
    0
   ],
   "why": "LM Studio is an app with a built-in server. ggml is a tensor library, Metal a GPU API, safetensors a file format."
  },
  {
   "id": "e7",
   "level": "easy",
   "layer": "server",
   "terms": [
    "anthropic-api",
    "coding-agents"
   ],
   "q": "Which request format does Claude Code speak?",
   "options": [
    "Anthropic Messages (/v1/messages)",
    "OpenAI Responses (/v1/responses)",
    "Ollama's native /api/generate",
    "OpenAI embeddings (/v1/embeddings)"
   ],
   "answer": [
    0
   ],
   "why": "Claude Code speaks the Anthropic Messages API, which is why local servers add Anthropic-compatible endpoints. Codex is the agent that uses /v1/responses."
  },
  {
   "id": "e8",
   "level": "easy",
   "layer": "agent",
   "terms": [
    "agent-loop",
    "tool-calling"
   ],
   "q": "In an agent loop, who actually runs a tool such as reading a file?",
   "options": [
    "The agent (client program)",
    "The model itself",
    "The GPU driver on the server",
    "The tokenizer"
   ],
   "answer": [
    0
   ],
   "why": "The model only asks for a tool call. The client runs it and sends the result back."
  },
  {
   "id": "e9",
   "level": "easy",
   "layer": "agent",
   "terms": [
    "mcp"
   ],
   "q": "What is MCP?",
   "options": [
    "A protocol linking tools to agents",
    "A 4-bit quantization method",
    "AMD's GPU compute backend",
    "A macOS setting for GPU memory size"
   ],
   "answer": [
    0
   ],
   "why": "The Model Context Protocol connects tools and data to agent clients. An inference server does not need it: the agent usually runs MCP and sends the model plain tool definitions."
  },
  {
   "id": "e10",
   "level": "easy",
   "layer": "hardware",
   "terms": [
    "apple-silicon",
    "nvidia-gpu"
   ],
   "q": "Which machine shares one memory pool between CPU and GPU?",
   "options": [
    "An Apple Silicon Mac",
    "A PC with a separate NVIDIA card",
    "A desktop with an AMD Radeon card",
    "A rented VPS with no GPU"
   ],
   "answer": [
    0
   ],
   "why": "Apple Silicon has unified memory. Separate graphics cards have their own VRAM; a CPU VPS has no GPU."
  },
  {
   "id": "m1",
   "level": "medium",
   "layer": "server",
   "terms": [
    "context-window",
    "ollama"
   ],
   "q": "Your coding agent on Ollama loses track of earlier steps and files once a session gets long. What do you check first?",
   "options": [
    "The context length Ollama serves",
    "The quantization level of the weights",
    "The precision of the KV cache",
    "The sampling temperature"
   ],
   "answer": [
    0
   ],
   "why": "Ollama sets its default context from GPU memory (4k tokens below 24 GiB) unless OLLAMA_CONTEXT_LENGTH says otherwise, and trims the oldest non-system messages to fit. Agent prompts with tool definitions often pass 4k tokens on their own; its docs suggest at least 64000 for agents."
  },
  {
   "id": "m2",
   "level": "medium",
   "layer": "engine",
   "terms": [
    "gguf",
    "llama-cpp",
    "mlx-lm"
   ],
   "q": "On a Mac you downloaded a .gguf file. Which engine loads it directly?",
   "options": [
    "llama.cpp",
    "mlx-lm",
    "TensorRT-LLM",
    "ExLlamaV3"
   ],
   "answer": [
    0
   ],
   "why": "GGUF is llama.cpp's format. mlx-lm loads MLX models, TensorRT-LLM runs on NVIDIA GPUs, and ExLlamaV3 loads its own EXL3 files."
  },
  {
   "id": "m3",
   "level": "medium",
   "layer": "hardware",
   "terms": [
    "prefill-decode",
    "cpu-only"
   ],
   "q": "For one user generating a long answer, what mostly limits tokens per second?",
   "options": [
    "Memory bandwidth",
    "GPU compute (FLOPS)",
    "Number of CPU cores",
    "Disk read speed"
   ],
   "answer": [
    0
   ],
   "why": "Decode reads every active weight for each token, so it is bound by how fast memory can be read. Compute matters more for prefill."
  },
  {
   "id": "m4",
   "level": "medium",
   "layer": "engine",
   "terms": [
    "gpu-offload",
    "nvidia-gpu"
   ],
   "q": "A 24 GB NVIDIA card, 128 GB of RAM, and a 40 GB quantized model in llama.cpp. What happens?",
   "options": [
    "It runs, partly on the CPU, much slower",
    "It runs at full GPU speed via shared RAM",
    "It refuses to load the model at all",
    "It re-quantizes the model to fit VRAM"
   ],
   "answer": [
    0
   ],
   "why": "llama.cpp offloads as many layers as fit (--n-gpu-layers); the rest run on the CPU and slow every token."
  },
  {
   "id": "m5",
   "level": "medium",
   "layer": "engine",
   "terms": [
    "vllm",
    "continuous-batching"
   ],
   "q": "You must serve 50 concurrent users from one Linux NVIDIA server. Which fits best?",
   "options": [
    "vLLM",
    "Ollama",
    "LM Studio",
    "Open WebUI"
   ],
   "answer": [
    0
   ],
   "why": "vLLM is built for many users, with continuous batching and paged KV-cache management. Ollama targets one machine, LM Studio is a desktop app, and Open WebUI is only a front end that needs a server."
  },
  {
   "id": "m6",
   "level": "medium",
   "layer": "server",
   "terms": [
    "tool-call-parsing",
    "vllm"
   ],
   "q": "On vLLM, tool calls come back as plain text inside the reply. What is the most likely cause?",
   "options": [
    "Tool-call parser flags not set",
    "Model too large for the GPU",
    "Streaming turned on in the client",
    "Sampling temperature set too high"
   ],
   "answer": [
    0
   ],
   "why": "vLLM needs --enable-auto-tool-choice and a --tool-call-parser that matches the model family to turn tool-call text into tool_calls."
  },
  {
   "id": "m7",
   "level": "medium",
   "layer": "weights",
   "terms": [
    "moe"
   ],
   "q": "A model is named 35B-A3B. What does that tell you?",
   "options": [
    "35B to hold in memory, 3B active per token",
    "3B to hold in memory, 35B kept on disk",
    "A 3-bit quantization of a 35B model",
    "35B parameters with 3 attention heads per layer"
   ],
   "answer": [
    0
   ],
   "why": "MoE: 35B total parameters must be held, about 3B are active per token, which sets speed."
  },
  {
   "id": "m8",
   "level": "medium",
   "layer": "engine",
   "terms": [
    "vllm",
    "sglang"
   ],
   "q": "Which of these sits in the same layer as vLLM, so you would choose between them rather than stack them?",
   "options": [
    "SGLang",
    "PyTorch",
    "CUDA",
    "Open WebUI"
   ],
   "answer": [
    0
   ],
   "why": "Both are serving engines. PyTorch and CUDA sit below them; Open WebUI sits above as a chat app."
  },
  {
   "id": "m9",
   "level": "medium",
   "layer": "hardware",
   "terms": [
    "wsl2",
    "vllm"
   ],
   "q": "You want vLLM on a Windows PC with an NVIDIA GPU. What is the documented path?",
   "options": [
    "Run it inside WSL2",
    "Use its native Windows build",
    "Use the vllm-metal plugin",
    "Run it inside LM Studio"
   ],
   "answer": [
    0
   ],
   "why": "vLLM's docs say Windows is not supported natively and point to WSL. vllm-metal is for Apple Silicon, and LM Studio does not run vLLM."
  },
  {
   "id": "m10",
   "level": "medium",
   "layer": "weights",
   "terms": [
    "chat-template",
    "tool-call-parsing"
   ],
   "q": "Same GGUF file, same sampling settings sent in every request, two different servers, and only one handles tool calls well. What do you check first?",
   "options": [
    "The chat template each applies",
    "How many layers each puts on the GPU",
    "The quantization inside the GGUF",
    "The GPU brand in each machine"
   ],
   "answer": [
    0
   ],
   "why": "The template turns messages and tools into the model's expected text, and servers can apply different ones to the same file. The quantization is the same because the file is the same, and GPU layers or brand change speed, not the text the model sees."
  },
  {
   "id": "h1",
   "level": "hard",
   "layer": "app",
   "terms": [
    "optiq",
    "lm-studio",
    "ollama",
    "paged-attention"
   ],
   "q": "Which names cover more than one layer of the stack? Select all.",
   "options": [
    "OptiQ (mlx-optiq)",
    "LM Studio",
    "Ollama",
    "PagedAttention",
    "Metal",
    "GGUF"
   ],
   "answer": [
    0,
    1,
    2
   ],
   "why": "OptiQ quantizes, serves and launches agents; LM Studio and Ollama are apps with a server and engines inside. PagedAttention is one engine technique, Metal only a backend and GGUF only a format."
  },
  {
   "id": "h2",
   "level": "hard",
   "layer": "server",
   "terms": [
    "anthropic-api",
    "llama-server",
    "lmstudio-server",
    "vllm",
    "ollama",
    "mcp"
   ],
   "q": "Which can give Claude Code an Anthropic-compatible endpoint on your own machine? Select all.",
   "options": [
    "llama-server",
    "LM Studio's server",
    "vLLM",
    "Ollama",
    "Open WebUI",
    "An MCP server"
   ],
   "answer": [
    0,
    1,
    2,
    3
   ],
   "why": "All four document Anthropic Messages endpoints. Open WebUI is a chat front end, and MCP connects tools to the agent rather than serving the model."
  },
  {
   "id": "h3",
   "level": "hard",
   "layer": "backend",
   "terms": [
    "apple-silicon",
    "metal",
    "mlx-lm",
    "llama-cpp",
    "ollama",
    "lm-studio",
    "tensorrt-llm",
    "exllama"
   ],
   "q": "Which can use the GPU of an Apple Silicon Mac? Select all.",
   "options": [
    "mlx-lm",
    "llama.cpp",
    "LM Studio",
    "Ollama",
    "TensorRT-LLM",
    "ExLlamaV3"
   ],
   "answer": [
    0,
    1,
    2,
    3
   ],
   "why": "mlx-lm runs on MLX, and llama.cpp, LM Studio and Ollama use Metal or MLX on a Mac. TensorRT-LLM needs an NVIDIA GPU, and ExLlamaV3 runs on NVIDIA with CUDA or AMD Radeon with ROCm, neither on a Mac."
  },
  {
   "id": "h4",
   "level": "hard",
   "layer": "engine",
   "terms": [
    "kv-cache",
    "context-window",
    "continuous-batching"
   ],
   "q": "Which raise the memory the KV cache needs? Select all.",
   "options": [
    "A longer context window",
    "More requests running at the same time",
    "Keeping the KV cache at 16-bit instead of 8-bit",
    "Choosing a model with more layers and KV heads",
    "Quantizing the weights from 8-bit to 4-bit",
    "Lowering the temperature"
   ],
   "answer": [
    0,
    1,
    2,
    3
   ],
   "why": "KV size is 2 × layers × KV heads × head size × tokens × requests × bytes, so all four raise it. Some engines reserve it at startup rather than growing it. Weight quantization and sampling do not change it."
  },
  {
   "id": "h5",
   "level": "hard",
   "layer": "agent",
   "terms": [
    "tool-calling",
    "chat-template",
    "context-window",
    "mcp"
   ],
   "q": "A local agent on llama-server never manages to call tools. Which are plausible causes? Select all.",
   "options": [
    "A wrong or missing chat template for the model",
    "A model not trained for tool calling",
    "A context too small, so the requests fail with an error",
    "The model being in GGUF instead of safetensors",
    "MCP not being installed on the model server",
    "Running on a Mac instead of Linux"
   ],
   "answer": [
    0,
    1,
    2
   ],
   "why": "Tool calls need a trained model, its template and a context that holds the prompt and tool definitions; llama-server answers an over-long request with an error. GGUF is fine, the model server does not need MCP, and the OS is not the cause."
  },
  {
   "id": "h6",
   "level": "hard",
   "layer": "engine",
   "terms": [
    "prefill-decode",
    "prefix-caching",
    "speculative-decoding",
    "agent-loop"
   ],
   "q": "Which statements about prefill and decode are true? Select all.",
   "options": [
    "Prefill is mostly compute-bound",
    "Decode is mostly limited by memory bandwidth",
    "Prefix caching cuts prefill time when the system prompt repeats",
    "Time to first token is set mainly by prefill",
    "Agents are prefill-heavy because each turn resends the history",
    "Speculative decoding changes what the model answers"
   ],
   "answer": [
    0,
    1,
    2,
    3,
    4
   ],
   "why": "Prefill processes the prompt in parallel and sets time to first token; decode is one token at a time. Speculative decoding keeps the same output and only changes speed."
  },
  {
   "id": "h7",
   "level": "hard",
   "layer": "weights",
   "terms": [
    "quantization",
    "k-quants",
    "fp8",
    "kv-cache"
   ],
   "q": "Which statements about quantization are true? Select all.",
   "options": [
    "4-bit weights take about a quarter of the space of 16-bit weights",
    "A Q4_K_M GGUF and an MLX 4-bit model can differ in quality",
    "A 4-bit model has to keep its KV cache at 4 bits as well",
    "FP8 and Q8_0 are two names for the same 8-bit format",
    "GGUF is a quantization method, like AWQ or GPTQ",
    "AWQ is a file format that replaces GGUF on NVIDIA GPUs"
   ],
   "answer": [
    0,
    1
   ],
   "why": "Size scales with bits, and methods differ even at equal bits. KV-cache precision is set separately from the weights. FP8 is a float format and Q8_0 an integer quant; GGUF is a container; AWQ is a method."
  },
  {
   "id": "h8",
   "level": "hard",
   "layer": "server",
   "terms": [
    "vllm",
    "sglang",
    "tool-call-parsing",
    "context-window",
    "cloud-gpu"
   ],
   "q": "Ten teammates will run coding agents against one shared Linux NVIDIA server. Which belong in the plan? Select all.",
   "options": [
    "vLLM or SGLang as the engine",
    "Authentication in front of the endpoint",
    "The tool-call parser set for the model family",
    "A context window larger than the agents' prompts",
    "An open port with no login, so setup is quick",
    "A 4096-token context window for each agent"
   ],
   "answer": [
    0,
    1,
    2,
    3
   ],
   "why": "Many users need a batching engine, a shared endpoint needs authentication, and agents need working tool calls and room for their prompts. An open port lets anyone on the network use the server, and 4096 tokens is too small for agent prompts with tool definitions."
  },
  {
   "id": "h9",
   "level": "hard",
   "layer": "framework",
   "terms": [
    "metal",
    "anthropic-api",
    "paged-attention",
    "ggml",
    "gguf",
    "chat-template"
   ],
   "q": "Which names sit in the layer shown? Select all.",
   "options": [
    "Metal: compute backend",
    "Anthropic Messages: server API dialect",
    "PagedAttention: inference engine",
    "ggml: inference engine",
    "GGUF: quantization method",
    "Chat template: agent"
   ],
   "answer": [
    0,
    1,
    2
   ],
   "why": "Metal is a backend, Anthropic Messages a server API dialect, and PagedAttention a technique inside engines, so it sits in the engine layer. ggml is the tensor library under llama.cpp (the framework layer), GGUF is a file format that holds many quantizations, and the chat template ships with the model files and the server applies it."
  },
  {
   "id": "h10",
   "level": "hard",
   "layer": "engine",
   "terms": [
    "sampling",
    "quantization",
    "chat-template"
   ],
   "q": "Which differences make two accuracy benchmark runs of 'the same model' not comparable? Select all.",
   "options": [
    "Different quantization of the weights",
    "Different sampling settings sent in the requests",
    "A different chat template applied by the server",
    "A larger context setting than any test needs",
    "The model file loaded from a faster disk",
    "Identical requests sent by curl in one run and Python in the other"
   ],
   "answer": [
    0,
    1,
    2
   ],
   "why": "Quantization, sampling and the chat template all change what the model sees or how it picks tokens. Extra unused context, a faster disk and a different client sending identical requests do not change the answers."
  }
 ]
};
