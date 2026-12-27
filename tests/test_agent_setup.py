"""Exercise filesystem safety and propagation in temporary directories."""
import importlib.util
import json
import contextlib
import io
import os
import subprocess
import sys
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("agent_setup", ROOT / "bin/agent_setup.py")


class SetupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.home = self.base / "home"
        self.home.mkdir()
        # Personal rules are never part of this pack; tests use a temporary source.
        self.source = self.base / "rules"
        (self.source / "notes").mkdir(parents=True)
        (self.source / "AGENTS.md").write_text("# Shared agent instructions\n")
        (self.source / "CLAUDE.md").write_text("@AGENTS.md\n")
        self.module = importlib.util.module_from_spec(SPEC)
        SPEC.loader.exec_module(self.module)
        output = contextlib.redirect_stdout(io.StringIO())
        output.__enter__()
        self.addCleanup(output.__exit__, None, None, None)

    def test_guard_is_added_once_with_a_backup_and_other_settings_kept(self):
        settings = self.home / ".claude/settings.json"
        settings.parent.mkdir()
        settings.write_text('{"model": "m", "hooks": {"Stop": [{"hooks": []}]}}')
        guard = self.home / ".local/bin/agentic-guard"
        self.assertEqual(self.module.guard_plan(self.home, guard)["action"], "add")
        result = self.module.apply_guard(self.home, guard, stamp="t")
        self.assertEqual(result["action"], "added")
        data = json.loads(settings.read_text())
        self.assertEqual((data["model"], len(data["hooks"]["Stop"])), ("m", 1))
        self.assertEqual(data["hooks"]["PreToolUse"][0]["hooks"][0]["command"], str(guard))
        self.assertTrue(Path(result["backup"]).is_file())
        self.assertEqual(self.module.apply_guard(self.home, guard)["action"], "unchanged")
        self.assertEqual(self.module.apply_guard(self.home, guard, remove=True, stamp="u")["action"], "removed")
        self.assertEqual(json.loads(settings.read_text()), {"model": "m", "hooks": {"Stop": [{"hooks": []}]}})

    def test_the_guard_command_ends_after_its_own_result(self):
        result = subprocess.run([sys.executable, str(ROOT / "bin/agent_setup.py"), "guard", "--json"], cwd=self.base,
                                capture_output=True, text=True, env={**os.environ, "HOME": str(self.home)})
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertIn("action", json.loads(result.stdout))

    def test_guard_leaves_linked_or_broken_settings_alone(self):
        (self.home / ".claude").mkdir()
        settings = self.home / ".claude/settings.json"
        settings.write_text("{not json")
        self.assertEqual(self.module.apply_guard(self.home, "g")["action"], "skip")
        self.assertEqual(settings.read_text(), "{not json")
        settings.unlink()
        settings.symlink_to(self.base / "elsewhere.json")
        self.assertEqual(self.module.guard_plan(self.home, "g")["action"], "skip")
        self.assertEqual(self.module.guard_plan(self.base / "no-claude", "g")["action"], "skip")

    def test_links_plan_names_missing_links_and_files_in_the_way(self):
        env = {}
        self.assertEqual(self.module.links_plan(self.home, environ=env)["source"], None)  # nothing configured
        self.module.record_source(self.home, self.source)
        (self.home / ".claude").mkdir()
        (self.home / ".claude/CLAUDE.md").write_text("my own rules\n")
        plan = self.module.links_plan(self.home, environ=env)
        self.assertEqual(plan["source"], str(self.source.resolve()))
        self.assertIn(str(self.home / ".claude/CLAUDE.md"), plan["conflicts"])
        self.assertIn(str(self.home / "AGENTS.md"), plan["missing"])

    def test_skip_conflicts_links_the_rest_and_keeps_the_users_file(self):
        (self.home / ".claude").mkdir()
        mine = self.home / ".claude/CLAUDE.md"
        mine.write_text("my own rules\n")
        with self.assertRaises(ValueError):
            self.module.install(self.source, self.home)  # the strict default still refuses
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.module.install(self.source, self.home, skip_conflicts=True)
        self.assertIn("kept", err.getvalue())
        self.assertEqual(mine.read_text(), "my own rules\n")
        self.assertFalse(mine.is_symlink())
        self.assertTrue((self.home / "AGENTS.md").is_symlink())
        self.assertTrue((self.home / ".codex/AGENTS.md").is_symlink())

    def test_install_is_repeatable_and_global_updates_propagate(self):
        core = self.source / "AGENTS.md"
        core.write_text("first")
        self.module.install(self.source, self.home)
        self.module.install(self.source, self.home)
        core.write_text("updated")
        # One Claude entry point: ~/CLAUDE.md would load the core twice under home.
        self.assertFalse((self.home / "CLAUDE.md").exists())
        for relative in ("AGENTS.md", ".codex/AGENTS.md",
                         ".claude/CLAUDE.md", ".gemini/GEMINI.md",
                         ".grok/rules/global-agents.md"):
            alias = self.home / relative
            self.assertTrue(alias.is_symlink(), relative)
            self.assertEqual(alias.read_text(), "updated")
            self.assertFalse(Path(alias.readlink()).is_absolute())

    def check_errors(self):
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            self.module.install(self.source, self.home)
            status = self.module.check(self.source, self.home)
        return status, errors.getvalue()

    def test_check_warns_on_duplicate_home_claude_file_without_failing(self):
        (self.home / "CLAUDE.md").write_text("@AGENTS.md\n")
        status, errors = self.check_errors()
        self.assertIn("warning:", errors)
        self.assertNotIn("CLAUDE.md:", errors.replace("warning:", ""))
        self.assertNotIn("not a readable text file", errors)
        self.assertEqual((self.home / "CLAUDE.md").read_text(), "@AGENTS.md\n")

    def test_check_fails_on_binary_home_claude_file(self):
        # A macOS Finder alias is binary bookmark data, not a link Claude can follow.
        (self.home / "CLAUDE.md").write_bytes(b"book\x00\x00\x00\x00mark\xff\xfe")
        status, errors = self.check_errors()
        self.assertEqual(status, 1)
        self.assertIn("not a readable text file", errors)

    def test_install_conflict_preserves_user_file_and_creates_no_other_links(self):
        conflict = self.home / ".codex/AGENTS.md"
        conflict.parent.mkdir()
        conflict.write_text("personal rules")
        with self.assertRaisesRegex(ValueError, "conflict"):
            self.module.install(self.source, self.home)
        self.assertEqual(conflict.read_text(), "personal rules")
        self.assertFalse((self.home / "AGENTS.md").exists())

    def test_install_preserves_broken_unknown_symlink(self):
        conflict = self.home / "AGENTS.md"
        conflict.symlink_to("missing-personal-file")
        with self.assertRaisesRegex(ValueError, "conflict"):
            self.module.install(self.source, self.home)
        self.assertEqual(str(conflict.readlink()), "missing-personal-file")

    def test_parent_path_conflict_aborts_before_any_links(self):
        (self.home / ".gemini").write_text("existing personal file")
        with self.assertRaisesRegex(ValueError, "conflict"):
            self.module.install(self.source, self.home)
        self.assertFalse((self.home / "AGENTS.md").exists())
        self.assertEqual((self.home / ".gemini").read_text(), "existing personal file")

    def test_init_copies_portable_files_without_a_personal_setup(self):
        project = self.base / "new project"
        project.mkdir()
        self.module.init_project(ROOT, project)
        self.module.init_project(ROOT, project)
        for name in ("AGENTS.md", "CLAUDE.md", "GEMINI.md"):
            self.assertFalse((project / name).is_symlink())
            self.assertEqual((project / name).read_bytes(),
                             (ROOT / "templates/project" / name).read_bytes())

    def test_init_preserves_existing_adapter_and_adds_only_missing_import(self):
        project = self.base / "existing"
        project.mkdir()
        (project / "GEMINI.md").write_text("team instructions")
        self.module.init_project(ROOT, project)
        first = (project / "GEMINI.md").read_bytes()
        self.assertIn(b"team instructions", first)
        self.assertEqual(first.count(b"@./AGENTS.md"), 1)
        self.module.init_project(ROOT, project)
        self.assertEqual((project / "GEMINI.md").read_bytes(), first)

    def test_init_connects_existing_rules_without_rewriting_them(self):
        project = self.base / "custom"
        project.mkdir()
        original = b"# Team rules\r\n\r\nKeep the engine product-neutral.\r\n"
        (project / "AGENTS.md").write_bytes(original)
        self.module.init_project(ROOT, project)
        first = (project / "AGENTS.md").read_bytes()
        self.assertIn(original, first)
        self.assertIn(b"~/AGENTS.md", first)
        self.module.init_project(ROOT, project)
        self.assertEqual((project / "AGENTS.md").read_bytes(), first)

    def test_init_preserves_existing_global_connection(self):
        project = self.base / "connected"
        project.mkdir()
        original = "# Rules\n\nRead `~/AGENTS.md` before work.\nKeep project rules.\n"
        (project / "AGENTS.md").write_text(original)
        self.module.init_project(ROOT, project)
        self.assertEqual((project / "AGENTS.md").read_text(), original)

    def test_init_explicit_global_prohibition_requires_review_before_writes(self):
        project = self.base / "policy-conflict"
        project.mkdir()
        original = "# Policy\n\nDo not read `~/AGENTS.md` in this repository.\n"
        (project / "AGENTS.md").write_text(original)
        with self.assertRaisesRegex(ValueError, "conflict"):
            self.module.init_project(ROOT, project)
        self.assertEqual((project / "AGENTS.md").read_text(), original)
        self.assertFalse((project / "CLAUDE.md").exists())

    def test_import_inside_code_fence_does_not_count_as_active(self):
        project = self.base / "example"
        project.mkdir()
        (project / "CLAUDE.md").write_text("# Example\n```text\n@AGENTS.md\n```\n")
        self.module.init_project(ROOT, project)
        content = (project / "CLAUDE.md").read_text()
        self.assertTrue(content.startswith("@AGENTS.md\n"))
        self.assertIn("```text\n@AGENTS.md\n```", content)

    def test_init_rejects_directory_before_editing_existing_rules(self):
        project = self.base / "directory-conflict"
        project.mkdir()
        (project / "AGENTS.md").write_text("# Keep me\n")
        (project / "GEMINI.md").mkdir()
        with self.assertRaisesRegex(ValueError, "conflict"):
            self.module.init_project(ROOT, project)
        self.assertEqual((project / "AGENTS.md").read_text(), "# Keep me\n")
        self.assertFalse((project / "CLAUDE.md").exists())

    def test_init_readonly_conflict_prevents_changes(self):
        project = self.base / "readonly"
        project.mkdir()
        (project / "AGENTS.md").write_text("# Rules\n")
        (project / "AGENTS.md").chmod(0o444)
        with self.assertRaisesRegex(ValueError, "conflict"):
            self.module.init_project(ROOT, project)
        self.assertEqual((project / "AGENTS.md").read_text(), "# Rules\n")
        self.assertFalse((project / "CLAUDE.md").exists())

    def test_init_failed_replacement_preserves_original_and_removes_temporary(self):
        project = self.base / "atomic"
        project.mkdir()
        original = b"# Team rules\n"
        (project / "AGENTS.md").write_bytes(original)
        with patch.object(Path, "replace", side_effect=PermissionError("blocked")):
            with self.assertRaises(PermissionError):
                self.module.init_project(ROOT, project)
        self.assertEqual((project / "AGENTS.md").read_bytes(), original)
        self.assertEqual([p.name for p in project.iterdir()], ["AGENTS.md"])

    def test_init_unclosed_fence_is_a_conflict_before_writes(self):
        project = self.base / "unclosed"
        project.mkdir()
        (project / "CLAUDE.md").write_text("```text\nexample\n")
        with self.assertRaisesRegex(ValueError, "conflict"):
            self.module.init_project(ROOT, project)
        self.assertFalse((project / "AGENTS.md").exists())

    def test_init_unclosed_comment_is_a_conflict_before_writes(self):
        project = self.base / "unclosed-comment"
        project.mkdir()
        original = "# Rules\n<!-- pending notes\n"
        (project / "AGENTS.md").write_text(original)
        with self.assertRaisesRegex(ValueError, "conflict"):
            self.module.init_project(ROOT, project)
        self.assertEqual((project / "AGENTS.md").read_text(), original)
        self.assertFalse((project / "CLAUDE.md").exists())

    def test_cli_init_defaults_to_current_directory(self):
        project = self.base / "current project"
        project.mkdir()
        result = subprocess.run([sys.executable, str(ROOT / "bin/agent_setup.py"),
                                 "init"], cwd=project, capture_output=True,
                                text=True, timeout=10)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((project / "AGENTS.md").is_file())

    def test_init_rejects_existing_symlink_even_if_content_matches(self):
        project = self.base / "linked"
        project.mkdir()
        (project / "AGENTS.md").symlink_to(ROOT / "templates/project/AGENTS.md")
        with self.assertRaisesRegex(ValueError, "conflict"):
            self.module.init_project(ROOT, project)

    def test_permission_failure_on_one_alias_still_installs_the_others(self):
        alias = self.home / ".claude/CLAUDE.md"
        alias.parent.mkdir()
        original = Path.symlink_to

        def restricted_link(path, target, *args, **kwargs):
            if path.parent == alias.parent:
                raise PermissionError("test permission boundary")
            return original(path, target, *args, **kwargs)

        with patch.object(Path, "symlink_to", restricted_link):
            with contextlib.redirect_stderr(io.StringIO()):
                failures = self.module.install(self.source, self.home)
        self.assertEqual(len(failures), 1)
        self.assertFalse(alias.exists() or alias.is_symlink())
        self.assertTrue((self.home / ".gemini/GEMINI.md").is_file())

    def test_check_reports_shadowing_override(self):
        self.module.install(self.source, self.home)
        (self.home / ".codex/AGENTS.override.md").write_text("local override")
        with contextlib.redirect_stderr(io.StringIO()) as output:
            result = self.module.check(self.source, self.home)
        self.assertEqual(result, 1)
        self.assertIn("override may shadow", output.getvalue())

    def test_cli_respects_custom_harness_homes(self):
        codex = self.home / "custom-codex"
        grok = self.home / "custom-grok"
        environment = dict(os.environ, HOME=str(self.home),
                           CODEX_HOME=str(codex), GROK_HOME=str(grok))
        result = self.cli(environment, "install", "--source", str(self.source))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((codex / "AGENTS.md").is_file())
        self.assertTrue((grok / "rules/global-agents.md").is_file())
        self.assertFalse((self.home / ".codex").exists())

    def cli(self, environment, *args):
        return subprocess.run([sys.executable, str(ROOT / "bin/agent_setup.py"), *args],
                              env=environment, capture_output=True, text=True, timeout=10)

    def test_install_records_source_and_later_commands_reuse_it(self):
        environment = {k: v for k, v in os.environ.items() if k != "AGENT_SETUP_SOURCE"}
        environment.update(HOME=str(self.home), CODEX_HOME=str(self.home / ".codex"),
                           GROK_HOME=str(self.home / ".grok"))
        result = self.cli(environment, "install", "--source", str(self.source), "--link-dir", "notes")
        self.assertEqual(result.returncode, 0, result.stderr)
        record = self.home / ".config/agent-setup/source"
        self.assertEqual(record.read_text().splitlines(), [str(self.source.resolve()), "notes"])
        self.assertEqual((self.home / "notes").resolve(), (self.source / "notes").resolve())
        result = self.cli(environment, "check")
        self.assertNotIn("missing source", result.stderr)
        self.assertNotIn("no rules source", result.stderr)
        self.assertNotIn("missing or conflicting link", result.stderr)

    def test_source_precedence_flag_then_environment_then_record(self):
        other = self.base / "other"
        other.mkdir()
        (other / "AGENTS.md").write_text("other\n")
        record = self.home / ".config/agent-setup/source"
        record.parent.mkdir(parents=True)
        record.write_text(f"{self.source}\n")
        resolve = self.module.resolve_source
        self.assertEqual(resolve(None, self.home, {}), self.source.resolve())
        self.assertEqual(resolve(None, self.home, {"AGENT_SETUP_SOURCE": str(other)}),
                         other.resolve())
        self.assertEqual(resolve(self.source, self.home, {"AGENT_SETUP_SOURCE": str(other)}),
                         self.source.resolve())

    def test_missing_source_is_actionable_and_changes_nothing(self):
        environment = {k: v for k, v in os.environ.items() if k != "AGENT_SETUP_SOURCE"}
        environment["HOME"] = str(self.home)
        for args in (("install",), ("check",)):
            result = self.cli(environment, *args)
            self.assertEqual(result.returncode, 1)
            self.assertIn("agent-setup install --source DIR", result.stderr)
        result = self.cli(environment, "install", "--source", str(self.base / "absent"))
        self.assertEqual(result.returncode, 1)
        self.assertIn("missing source", result.stderr)
        self.assertEqual(list(self.home.iterdir()), [])

    def test_extra_folders_link_only_when_requested_and_present(self):
        self.module.install(self.source, self.home)
        self.assertFalse((self.home / "notes").exists())
        self.module.install(self.source, self.home, link_dirs=("notes", "absent", "../escape"))
        self.assertTrue((self.home / "notes").is_symlink())
        self.assertFalse((self.home / "absent").exists())
        self.assertTrue((self.home / "AGENTS.md").is_symlink())

    def test_launchers_are_not_managed_here(self):
        self.module.install(self.source, self.home)
        self.assertFalse((self.home / ".local").exists())



class RulesTests(unittest.TestCase):
    """The rules block is additive, idempotent, reversible and never silently edits linked files."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name) / "home"
        for folder in (".codex", ".claude", ".gemini"):
            (self.home / folder).mkdir(parents=True)
        self.module = importlib.util.module_from_spec(SPEC)
        SPEC.loader.exec_module(self.module)
        # A harness home override (CODEX_HOME, GROK_HOME) in the shell would point the in-process calls at the
        # real rules files: clear every one the harness table names, here and for the subprocesses.
        sys.path.insert(0, str(ROOT / "bin"))
        import harnesses
        overrides = {entry["env"] for entry in harnesses.HARNESSES if entry.get("env")}
        environ = patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        for name in overrides:
            os.environ.pop(name, None)
        self.env = {k: v for k, v in os.environ.items() if k not in overrides}
        self.env["HOME"] = str(self.home)

    def backups(self):
        return self.home / ".local/state/local-agent-tools/rules-backups"

    def test_keeps_active_routing_and_ignores_fenced_examples(self):
        claude = self.home / ".claude/CLAUDE.md"
        codex = self.home / ".codex/AGENTS.md"
        rules = "Use `agentic-run` for logs and `agentic-media` for PDFs.\n"
        claude.write_text(rules)
        codex.write_text("```md\n" + rules + "```\n")
        result = self.rules("--apply")
        self.assertIn("already routes to local tools", result)
        self.assertEqual(claude.read_text(), rules)
        self.assertIn("local-agent-tools:begin", codex.read_text())

    def rules(self, *args):
        result = subprocess.run([sys.executable, str(ROOT / "bin/agent_setup.py"), "rules", *args],
                                env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 0, result.stderr)
        return result.stdout

    def test_preview_changes_nothing_then_apply_appends_with_backup_and_undo_restores(self):
        claude = self.home / ".claude/CLAUDE.md"
        claude.write_text("# My rules\nKeep me.\n")
        before = claude.read_bytes()
        self.assertIn("Preview only", self.rules())
        self.assertEqual(claude.read_bytes(), before)
        self.assertFalse((self.home / ".codex/AGENTS.md").exists())
        self.rules("--apply")
        text = claude.read_text()
        self.assertTrue(text.startswith("# My rules\nKeep me.\n\n<!-- local-agent-tools:begin v1"))
        self.assertIn("agentic-run", text)
        self.assertEqual(len(list(self.backups().rglob("CLAUDE.md"))), 1)
        self.assertEqual(list(claude.parent.glob("CLAUDE.md.bak*")), [])  # never beside the file
        self.assertTrue((self.home / ".codex/AGENTS.md").is_file())  # created: harness present, no file
        self.assertIn("unchanged", self.rules("--apply"))  # idempotent
        self.assertEqual(claude.read_text().count("local-agent-tools:begin"), 1)
        self.rules("--remove", "--apply")
        self.assertEqual(claude.read_bytes(), before)

    def test_edit_between_preview_and_apply_is_never_overwritten(self):
        claude = self.home / ".claude/CLAUDE.md"
        claude.write_text("# Rules v1\n")
        plans = self.module.plan_rules(self.home, ["claude"])
        claude.write_text("# Rules v2, saved by an editor meanwhile\n")
        with self.assertRaisesRegex(ValueError, "changed since it was previewed"):
            self.module.apply_rules(plans, home=self.home)
        self.assertEqual(claude.read_text(), "# Rules v2, saved by an editor meanwhile\n")
        self.assertFalse(self.backups().exists())
        absent = self.home / ".codex/AGENTS.md"
        plans = self.module.plan_rules(self.home, ["codex"])
        absent.write_text("created meanwhile\n")
        with self.assertRaises(ValueError):
            self.module.apply_rules(plans, home=self.home)
        self.assertEqual(absent.read_text(), "created meanwhile\n")

    def test_backup_of_private_rules_file_stays_private(self):
        claude = self.home / ".claude/CLAUDE.md"
        claude.write_text("# Private rules\n")
        claude.chmod(0o600)
        old = os.umask(0o022)
        try:
            self.module.apply_rules(self.module.plan_rules(self.home, ["claude"]), home=self.home)
        finally:
            os.umask(old)
        backup, = self.backups().rglob("CLAUDE.md")
        for folder in backup.relative_to(self.backups()).parents:
            self.assertEqual((self.backups() / folder).stat().st_mode & 0o777, 0o700)
        self.assertEqual(backup.stat().st_mode & 0o777, 0o600)
        self.assertEqual(backup.read_text(), "# Private rules\n")

    def test_apply_refuses_a_plan_that_changed_after_review(self):
        import json
        claude = self.home / ".claude/CLAUDE.md"
        claude.write_text("# Rules\n")
        reviewed = json.loads(self.rules("--json"))["plan_id"]
        (self.home / ".grok").mkdir()  # an agent installed while setup waited for an answer
        result = subprocess.run([sys.executable, str(ROOT / "bin/agent_setup.py"), "rules", "--apply",
                                 "--expect-plan", reviewed], env=self.env, capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 1)
        self.assertIn("changed after you reviewed them", result.stderr)
        self.assertEqual(claude.read_text(), "# Rules\n")
        self.assertFalse((self.home / ".codex/AGENTS.md").exists())
        current = json.loads(self.rules("--json"))["plan_id"]
        self.rules("--apply", "--expect-plan", current)
        self.assertIn("local-agent-tools:begin", claude.read_text())

    def test_opting_into_a_shared_file_keeps_the_reviewed_plan(self):
        import json
        shared = self.home / "shared.md"
        shared.write_text("# Shared\n")
        (self.home / ".claude/CLAUDE.md").symlink_to(shared)
        preview = json.loads(self.rules("--json"))
        self.assertIn("preview-append", [i["action"] for i in preview["files"]])
        self.rules("--apply", "--include-linked", "--expect-plan", preview["plan_id"])
        self.assertIn("local-agent-tools:begin", shared.read_text())

    def test_file_that_stops_being_shared_needs_a_new_review(self):
        import json
        claude = self.home / ".claude/CLAUDE.md"
        claude.write_text("# Rules kept in git\n")
        (self.home / ".claude/.git").mkdir()
        preview = json.loads(self.rules("--json", "--harness", "claude"))
        self.assertEqual(preview["files"][0]["action"], "preview-append")
        (self.home / ".claude/.git").rmdir()  # git detection now says "not shared"
        result = subprocess.run([sys.executable, str(ROOT / "bin/agent_setup.py"), "rules", "--apply", "--harness",
                                 "claude", "--expect-plan", preview["plan_id"]], env=self.env,
                                capture_output=True, text=True, timeout=30)
        self.assertEqual(result.returncode, 1, result.stdout)
        self.assertEqual(claude.read_text(), "# Rules kept in git\n")

    def test_git_error_or_timeout_cannot_unprotect_a_file(self):
        repo = self.home / "repo"
        (repo / ".git").mkdir(parents=True)
        failing = subprocess.CompletedProcess([], 128, "", "error")
        with patch.object(self.module.subprocess, "run", return_value=failing):
            self.assertTrue(self.module.in_git_checkout(repo / "AGENTS.md"))
        with patch.object(self.module.subprocess, "run", side_effect=subprocess.TimeoutExpired("git", 10)):
            self.assertTrue(self.module.in_git_checkout(self.home / "elsewhere/AGENTS.md"))

    def test_replacement_is_private_while_it_is_written(self):
        claude = self.home / ".claude/CLAUDE.md"
        claude.write_text("# Private rules\n")
        claude.chmod(0o600)
        real_open, modes = os.open, []

        def recording_open(path, flags, mode=0o777, *rest):
            if ".agent-setup-" in str(path):
                modes.append(mode)
            return real_open(path, flags, mode, *rest)

        with patch.object(self.module.os, "open", side_effect=recording_open):
            self.module.apply_rules(self.module.plan_rules(self.home, ["claude"]), home=self.home)
        self.assertEqual(modes, [0o600])
        self.assertEqual(claude.stat().st_mode & 0o777, 0o600)

    def test_rules_file_in_a_git_checkout_gets_no_untracked_backup(self):
        repo = self.home / "rules-repo"
        repo.mkdir()
        git = lambda *a: subprocess.run(["git", "-C", str(repo), *a], capture_output=True, text=True,
                                        env={**self.env, "GIT_CONFIG_GLOBAL": "/dev/null"}, check=True).stdout
        git("init", "-q")
        (repo / "AGENTS.md").write_text("# Shared rules\n")
        git("add", "AGENTS.md")
        git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "init")
        (self.home / ".claude/CLAUDE.md").symlink_to(repo / "AGENTS.md")
        self.rules("--apply", "--include-linked", "--harness", "claude")
        self.assertEqual(git("status", "--porcelain", "--untracked-files=all").strip(), "M AGENTS.md")
        self.assertEqual(len(list(self.backups().rglob("AGENTS.md"))), 1)

    def test_edited_block_is_left_alone(self):
        self.rules("--apply")
        codex = self.home / ".codex/AGENTS.md"
        codex.write_text(codex.read_text().replace("No raw dump", "My own wording"))
        edited = codex.read_text()
        self.assertIn("edited by hand", self.rules("--apply"))
        self.assertIn("edited by hand", self.rules("--remove", "--apply"))
        self.assertEqual(codex.read_text(), edited)

    def test_symlinked_file_is_preview_only_and_shared_file_gets_one_block(self):
        shared = self.home / "my-rules/AGENTS.md"
        shared.parent.mkdir()
        shared.write_text("# Shared\n")
        for path in (self.home / ".codex/AGENTS.md", self.home / ".claude/CLAUDE.md"):
            path.symlink_to(shared)
        out = self.rules("--apply")
        self.assertIn("preview-append", out)
        self.assertEqual(shared.read_text(), "# Shared\n")
        out = self.rules("--apply", "--include-linked")
        self.assertEqual(shared.read_text().count("local-agent-tools:begin"), 1)
        self.assertTrue((self.home / ".codex/AGENTS.md").is_symlink())

    def test_existing_router_pointer_is_respected(self):
        claude = self.home / ".claude/CLAUDE.md"
        claude.write_text("Read ~/.agents/skills/local-agent-tools/SKILL.md for local tools.\n")
        self.assertIn("already points", self.rules("--apply", "--harness", "claude"))
        self.assertNotIn("local-agent-tools:begin", claude.read_text())

    def test_crlf_and_bom_are_preserved(self):
        claude = self.home / ".claude/CLAUDE.md"
        claude.write_bytes(b"\xef\xbb\xbf# Rules\r\n")
        self.rules("--apply", "--harness", "claude")
        data = claude.read_bytes()
        self.assertTrue(data.startswith(b"\xef\xbb\xbf# Rules\r\n\r\n<!-- local-agent-tools"))
        self.assertNotIn(b"\n\n", data.replace(b"\r\n", b""))
        self.assertIn("unchanged", self.rules("--apply", "--harness", "claude"))
        self.rules("--remove", "--apply", "--harness", "claude")
        self.assertEqual(claude.read_bytes(), b"\xef\xbb\xbf# Rules\r\n")


if __name__ == "__main__":
    unittest.main()
