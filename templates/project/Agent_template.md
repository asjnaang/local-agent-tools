# Authoring project instructions

Use this guide when customizing project rules. Do not copy it into every project
or require agents to load it during ordinary coding.

Start from `AGENTS.md`. Keep its conditional pointer to `~/AGENTS.md`; add only
repository knowledge that changes decisions and cannot be cheaply discovered.
Use `CLAUDE.md` and `GEMINI.md` as thin native imports of the same project file.
For other harnesses, verify their documented discovery; Markdown links are not
universal executable imports. Never link a shared project file to your home.

Useful additions, only where applicable:

- **Commands:** working setup, focused test and integration commands that are
  non-obvious; derive versions from manifests and lockfiles instead of copying.
- **Boundaries:** public interfaces, generated files, ownership or invariants
  that matter to a change. Put component-only rules in a scoped `AGENTS.md`.
- **Pitfalls:** an observed failure, its trigger and the concrete corrective
  action. Remove the rule when automation or the code eliminates the failure.
- **References:** the authoritative file and exactly when to read it. Keep
  long procedures, rationale, dated evidence and handoffs off the startup path.

Keep each fact in one owner. Prefer hooks, tests and schemas for rules requiring
enforcement; prose cannot create a permission boundary. Review those mechanisms
for security before installation. Avoid arbitrary line targets, unsupported
token-saving percentages, generic role prompts and mandatory workflow ceremony
for every task. A short file still needs correct commands and enough context.

Validate with a representative task: did intended instructions load, did the
agent choose the correct commands, did it preserve existing work, and did
verification catch a failure? Measure outcomes and available usage telemetry
before making cost or quality claims. Update only rules that helped.
