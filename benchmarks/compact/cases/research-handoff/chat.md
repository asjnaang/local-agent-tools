User: Compare two local inference choices for a 64 GB Mac used by coding agents.
Assistant: One option starts only when called; the other keeps a server available for repeated requests. I have not measured either on this Mac.
Goal: choose a local inference route for bounded agent handoffs.
Decision: Benchmark with the same handoff inputs before changing the default.
Constraint: Keep all model downloads explicit.
Question: Which runtime has lower elapsed time on this machine at equal fact recovery?
Next: run the local fixture suite and inspect missing facts.
