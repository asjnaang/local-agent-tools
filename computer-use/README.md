# computer-use

Lets any agent use native Mac apps: read a window, click its controls, check
the result, through **Cua Driver**. This package is the CLI, trials folder,
tests, and connect helper. It does not vendor a second MCP next to `cua-driver`.

| Piece | Path |
| --- | --- |
| CLI | `computer-use/cli.py` |
| Skill | `skills/computer-use/SKILL.md` |
| Recipe | `skills/local-agent-tools/references/computer-use.md` |
| Catalog | `desktop` profile, tool id `cua-driver` |
| Trials | `computer-use/trials/` |
| Tests | `tests/test_computer_use.py` |

```sh
python3 computer-use/cli.py doctor
python3 computer-use/cli.py status
python3 computer-use/cli.py connect            # plan only, for the agents found here
python3 computer-use/cli.py connect --apply --client NAME   # claude, codex or grok
python3 computer-use/cli.py call list_windows '{"app":"Code"}'
python3 computer-use/cli.py wait-unlock --timeout 120 --pid PID --window-id WID
python3 computer-use/cli.py trial-dir
```

If your agent's MCP client has no `start_session`, omit named `session` labels. `wait-unlock` polls until AX is not `screen_locked`; screenshots
still work while locked. Keep the display awake with `caffeinate -d` during a
playthrough. Do not type the lock-screen password.

`connect --apply` runs `cua-driver connect --client NAME` where the driver supports
the agent (Claude, Codex); for Grok it adds `[mcp_servers.cua-driver]` to
`~/.grok/config.toml` when that block is missing. Any other agent: register the stdio
server `cua-driver mcp` in its MCP settings.
