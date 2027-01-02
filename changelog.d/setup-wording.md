- **Changed: setup and uninstall say things in plain words.** The preview names all three folders (commands, skills and
  the Python environment), one line says which agents see the skills, and the memory line names the models this Mac
  would use, for example "64 GB of memory: text tasks use Qwen3-14B, the UI agents Qwen3.6-35B". Uninstall says in one
  sentence what it removed and how to install again, then names anything it kept. If a script reads uninstall's JSON,
  add `--json`: it is no longer printed by default.
