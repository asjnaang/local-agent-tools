- **Changed: the tools need Python 3.13 or newer, and setup provides it.** `install.sh` uses one that uv finds or has uv
  fetch its own copy. The Python that came with macOS is no longer used, and an older `python3` restarts the tool on a
  newer one or says what to run. `--plan`, `--check` and `--uninstall` never download anything.
- **Changed: commands start faster.** Launchers are small shell scripts, so Python starts once instead of twice, and the
  read guard skips package folders it never uses: 50 ms to 32 ms per read (median of 60 runs, Linux).
- **Fixed: moving to another Python version keeps the web and office tools,** and builds the new environment beside the
  old one, so a failed download leaves the old one working.
- **Fixed: `savings.py` and the trap checks no longer take a missing package for a present one on Python 3.13.**
- **Fixed: uninstall also removes the bytecode folder it used to leave in the runtime.**
