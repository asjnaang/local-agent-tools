User: The shared cache resolver ignores HF_HOME when HF_HUB_CACHE is unset.
Assistant: I reproduced that with an environment-only test, then changed the resolver to follow the documented precedence.
Goal: resolve the shared Hugging Face cache consistently.
Decision: Follow HF_HUB_CACHE before HF_HOME and XDG_CACHE_HOME.
Constraint: Do not create or delete model directories during doctor.
Touched src/cache.py and tests/test_cache.py.
Next: fix the remaining failing XDG case before release.
