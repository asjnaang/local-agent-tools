- **Fixed: `ask-local` no longer sends files larger than the server's context.** When the server reports its context
  (Splash and llama.cpp do) and the files and answer would not fit, it says so and exits non-zero; before, the server
  answered with an error that read as "no local model server", or cut the input.
- **Changed: the ask check counts that refusal as "no guessing".** On a server whose context the oversized test file
  does not fit, the truncated-file case passes when `ask-local` refuses with a context message and prints no value.
