# computer-use

Visible local Codex Computer Use stand-in for this repo. Native GUI goes
through **Cua Driver**. This package is the CLI, trials folder, tests, and
connect helper. It does not vendor a second MCP next to `cua-driver`.

| Piece | Path |
| --- | --- |
| CLI | `computer-use/cli.py` |
| Skill | `skills/computer-use/SKILL.md` |
| Recipe | `skills/local-agentic-tools/references/computer-use.md` |
| Catalog | `desktop` profile, tool id `cua-driver` |
| Trials | `computer-use/trials/` |
| Tests | `tests/test_computer_use.py` |

```sh
python3 computer-use/cli.py doctor
python3 computer-use/cli.py status
python3 computer-use/cli.py connect            # plan only
python3 computer-use/cli.py connect --apply --client grok
python3 computer-use/cli.py call list_windows '{"app":"Code"}'
python3 computer-use/cli.py wait-unlock --timeout 120 --pid PID --window-id WID
python3 computer-use/cli.py trial-dir
```

Grok MCP: omit named `session` labels (`start_session` is unavailable on that
transport). `wait-unlock` polls until AX is not `screen_locked`; screenshots
still work while locked. Keep the display awake with `caffeinate -d` during a
playthrough. Do not type the lock-screen password.

`connect --apply --client grok` writes `[mcp_servers.cua-driver]` into
`~/.grok/config.toml` when that block is missing. Claude and Codex still use
`cua-driver connect --client …`.
