"""Portable changelog skill: render, archive, rotate, history, and init."""
import contextlib
import gzip
import importlib.util
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / "skills" / "changelog"
_SPEC = importlib.util.spec_from_file_location("changelog_script", SKILL / "changelog.py")
MODULE = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(MODULE)
archive_file = MODULE.archive_file


def main(argv):
    """Call the skill while keeping fixture reports out of the test log."""
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        return MODULE.main(argv)


def entry(version, kind):
    return {
        "version": version,
        "commit_message": f"Proposed: {version}",
        "commit": None,
        "status": "proposed",
        "version_change": {"kind": kind, "reason": "Exercise the changelog script."},
        "files_changed": {"modified": ["README.md"], "added": [], "deleted": []},
        "changes_explained": [{"path": "README.md", "description": "Exercise the changelog script."}],
        "notes": ["plain note"],
        "command_examples": [],
    }


def changelog_bytes(*entries):
    data = {
        "_meta": {
            "rendering": {"title": "CHANGELOG", "entry_order": "newest_first"},
            "generator": {"script": "scripts/changelog.py"},
            "archive_ranges": [],
            "version_files": {"runtime": "src/fixture/__init__.py"},
        },
        "entries": list(entries),
    }
    return (json.dumps(data, indent=2) + "\n").encode()


def write_repo(tmp_path: Path) -> None:
    (tmp_path / "history").mkdir()
    (tmp_path / "changelog.json").write_bytes(changelog_bytes(entry("0.1.1", "Patch"), entry("0.1.0", "Initial")))
    (tmp_path / "pyproject.toml").write_text('[project]\nversion = "0.0.1"\n\n[tool]\n', encoding="utf-8")
    package = tmp_path / "src" / "fixture"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text('__version__ = "0.0.1"\n', encoding="utf-8")
    (tmp_path / "note.txt").write_text("archive me\n", encoding="utf-8")


class ChangelogTests(unittest.TestCase):
    def setUp(self):
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        write_repo(self.root)

    def test_archive_is_deterministic_and_refuses_overwrite(self):
        source = self.root / "note.txt"
        payload = source.read_bytes()
        first = main(["--root", str(self.root), "archive", "--dest", "history/note.txt.gz", "--move", "note.txt"])
        self.assertEqual(first, 0)
        self.assertFalse(source.exists())
        archived = self.root / "history" / "note.txt.gz"
        raw = archived.read_bytes()
        self.assertEqual(int.from_bytes(raw[4:8], "little"), 0)
        self.assertEqual(raw[3] & 0x08, 0)
        self.assertEqual(gzip.decompress(raw), payload)
        with self.assertRaisesRegex(ValueError, "overwrite"):
            archive_file(self.root, Path("changelog.json"), Path("history/note.txt.gz"), move=False, dry_run=False)

    def test_archive_rejects_paths_outside_history_and_repository(self):
        preview = main(["--root", str(self.root), "archive", "--dest", "history/preview.gz", "--dry-run", "note.txt"])
        self.assertEqual(preview, 0)
        self.assertFalse((self.root / "history" / "preview.gz").exists())
        self.assertTrue((self.root / "note.txt").is_file())
        outside = self.root.parent / "outside.txt"
        outside.write_text("nope\n", encoding="utf-8")
        self.addCleanup(outside.unlink, missing_ok=True)
        with self.assertRaisesRegex(ValueError, "escapes"):
            main(["--root", str(self.root), "archive", "--dest", "history/outside.txt.gz", str(outside)])
        with self.assertRaisesRegex(ValueError, "history/"):
            main(["--root", str(self.root), "archive", "--dest", "note.txt.gz", "note.txt"])
        self.assertTrue((self.root / "note.txt").is_file())

    def test_rotate_moves_old_entries_and_keeps_the_archive(self):
        self.assertEqual(main(["--root", str(self.root), "rotate", "--through", "0.1.0", "--dry-run"]), 0)
        self.assertEqual((self.root / "changelog.json").read_bytes().count(b'"version": "0.1.0"'), 1)
        self.assertEqual(main(["--root", str(self.root), "rotate", "--through", "0.1.0"]), 0)
        data = json.loads((self.root / "changelog.json").read_text(encoding="utf-8"))
        self.assertEqual([item["version"] for item in data["entries"]], ["0.1.1"])
        archive, = data["_meta"]["archive_ranges"]
        self.assertEqual((archive["path"], archive["versions"]), ("history/changelog-0.1.0.json.gz", "0.1.0"))
        archived = json.loads(gzip.decompress((self.root / "history" / "changelog-0.1.0.json.gz").read_bytes()))
        self.assertEqual([item["version"] for item in archived["entries"]], ["0.1.0"])
        text = (self.root / "CHANGELOG.md").read_text(encoding="utf-8")
        self.assertIn("## 0.1.1", text)
        self.assertNotIn("## 0.1.0", text)
        with self.assertRaisesRegex(ValueError, "no entries"):
            main(["--root", str(self.root), "rotate", "--through", "0.1.0"])

    def test_sync_version_updates_package_files_and_renders(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(MODULE.main(["--root", str(self.root), "--sync-version"]), 0)
        self.assertIn('version = "0.1.1"', (self.root / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertIn('__version__ = "0.1.1"', (self.root / "src" / "fixture" / "__init__.py").read_text(encoding="utf-8"))
        self.assertTrue((self.root / "CHANGELOG.md").is_file())
        self.assertIn("updated", output.getvalue())
        self.assertEqual(main(["--root", str(self.root), "--check"]), 0)

    def test_history_contains_current_and_all_archived_content_without_rewriting(self):
        root = ["--root", str(self.root)]
        main([*root, "rotate", "--through", "0.1.0"])
        main([*root, "archive", "--dest", "history/subdir/note.txt.gz", "note.txt"])
        active = self.root / "changelog.json"
        before = active.read_bytes()
        self.assertEqual(main([*root, "history"]), 0)
        report = self.root / "outputs" / "changelog-history.md"
        first = report.read_bytes()
        self.assertIn(b"## Release index", first)
        self.assertIn(b"0.1.0", first)
        self.assertIn(b"0.1.1", first)
        self.assertIn(b"history/subdir/note.txt.gz", first)
        self.assertIn(b"archive me", first)
        self.assertIn(b"CHANGELOG.md", first)
        self.assertIn(b"changelog.json", first)
        self.assertEqual(main([*root, "history"]), 0)
        self.assertEqual(report.read_bytes(), first)
        self.assertEqual(active.read_bytes(), before)
        (self.root / "history" / "broken.gz").write_bytes(b"not gzip")
        with self.assertRaisesRegex(ValueError, "broken.gz"):
            main([*root, "history"])
        self.assertEqual(report.read_bytes(), first)

    def test_copied_scripts_bootstrap_and_run_without_application_package(self):
        project = self.root / "other"
        scripts = project / "scripts"
        scripts.mkdir(parents=True)
        for script in SKILL.glob("changelog*.py"):
            shutil.copy2(script, scripts)
        (project / "pyproject.toml").write_text('[tool.demo]\nname = "sample"\n')

        def run(*args):
            return subprocess.run(
                [sys.executable, str(scripts / "changelog.py"), *args],
                cwd=project.parent,
                text=True,
                capture_output=True,
                check=True,
            )

        run("init", "--title", "Other project")
        run("--sync-version")
        run("--check")
        run("history")
        self.assertTrue((project / "CHANGELOG.md").read_text().startswith("# Other project\n"))
        self.assertTrue((project / "outputs" / "changelog-history.md").is_file())

    def test_installed_script_uses_the_working_directory(self):
        project = self.root / "cwd-project"
        project.mkdir()
        completed = subprocess.run(
            [sys.executable, str(SKILL / "changelog.py"), "init", "--title", "Working directory"],
            cwd=project,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertTrue((project / "CHANGELOG.md").read_text().startswith("# Working directory\n"))
        checked = subprocess.run(
            [sys.executable, str(SKILL / "changelog.py"), "--check"],
            cwd=project,
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(checked.returncode, 0, checked.stderr)

    def test_git_history_includes_superseded_files_and_deleted_archive(self):
        root = ["--root", str(self.root)]
        main([*root, "archive", "--dest", "history/old.txt.gz", "note.txt"])

        def git(*args):
            subprocess.run(["git", "-C", str(self.root), *args], check=True, capture_output=True)

        git("init")
        git("add", "changelog.json", "history")
        git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-m", "initial")
        git("rm", "history/old.txt.gz")
        git("-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid", "commit", "-m", "archive removed")
        main([*root, "history", "--git"])
        text = (self.root / "outputs" / "changelog-history.md").read_text()
        self.assertIn("history/old.txt.gz", text)
        self.assertIn("archive me", text)
        self.assertIn("Git commit", text)
        self.assertEqual(text.count("## changelog.json\n"), 1)

    def test_rotate_preflights_markdown_and_checks_the_archived_hash(self):
        root = ["--root", str(self.root)]
        command = [*root, "rotate", "--through", "0.1.0"]
        markdown = self.root / "CHANGELOG.md"
        markdown.write_text("<!-- changelog.py:generated:end -->")
        archive = self.root / "history" / "changelog-0.1.0.json.gz"
        with self.assertRaisesRegex(ValueError, "generated region"):
            main(command)
        self.assertFalse(archive.exists())
        markdown.unlink()
        main([*root, "--sync-version"])
        main(command)
        self.assertEqual(main([*root, "--check"]), 0)
        archive.write_bytes(gzip.compress(b"different, still valid gzip"))
        self.assertEqual(main([*root, "--check"]), 1)

    def test_help_lists_every_command(self):
        completed = subprocess.run(
            [sys.executable, str(SKILL / "changelog.py"), "--help"],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        for name in (
            "archive", "archives", "extract", "rotate", "history", "between",
            "init", "status", "bounds", "--check", "--sync-version", "--dry-run", "--format",
        ):
            self.assertIn(name, completed.stdout)

    def test_between_joins_active_entries_and_archives(self):
        root = ["--root", str(self.root)]
        main([*root, "--sync-version"])
        main([*root, "rotate", "--through", "0.1.0"])
        main([*root, "archive", "--dest", "history/note.txt.gz", "note.txt"])
        report_path = self.root / "outputs" / "changelog-0.1.0-to-0.1.1.json"
        self.assertEqual(main([*root, "between", "0.1.1", "0.1.0", "--dry-run"]), 0)
        self.assertFalse(report_path.exists())
        self.assertEqual(main([*root, "between", "0.1.1", "0.1.0"]), 0)
        first = report_path.read_bytes()
        self.assertEqual(main([*root, "between", "0.1.0", "0.1.1"]), 0)
        self.assertEqual(report_path.read_bytes(), first)
        report = json.loads(first)
        self.assertEqual(report["generated_by"], "changelog.py between")
        self.assertEqual(report["from"], "0.1.0")
        self.assertEqual(report["to"], "0.1.1")
        self.assertEqual([item["version"] for item in report["entries"]], ["0.1.1", "0.1.0"])
        sources = {item["path"]: item["versions"] for item in report["sources"]}
        self.assertEqual(sources["changelog.json"], ["0.1.1"])
        self.assertEqual(sources["history/changelog-0.1.0.json.gz"], ["0.1.0"])
        self.assertEqual(report["skipped_archives"], [
            {"path": "history/note.txt.gz", "reason": "not a JSON changelog archive"},
        ])
        self.assertEqual(report["files"], [{
            "path": "README.md",
            "actions": ["modified"],
            "versions": ["0.1.1", "0.1.0"],
            "changes": [
                {"version": "0.1.1", "action": "modified", "description": "Exercise the changelog script."},
                {"version": "0.1.0", "action": "modified", "description": "Exercise the changelog script."},
            ],
        }])
        alien = self.root / "outputs" / "alien.json"
        alien.write_text("{}\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "refusing to overwrite"):
            main([*root, "between", "0.1.0", "0.1.1", "--output", "outputs/alien.json"])
        with self.assertRaisesRegex(ValueError, "is not in changelog.json"):
            main([*root, "between", "0.1.0", "9.9.9"])
        other = dict(entry("0.1.0", "Initial"))
        other["changes_explained"] = [{"path": "README.md", "description": "A different story."}]
        payload = (json.dumps({"entries": [other]}) + "\n").encode()
        (self.root / "history" / "conflict.json.gz").write_bytes(gzip.compress(payload))
        with self.assertRaisesRegex(ValueError, "version 0.1.0 differs"):
            main([*root, "between", "0.1.0", "0.1.1"])

    def test_between_defaults_to_json_and_markdown_is_explicit(self):
        root = ["--root", str(self.root)]
        main([*root, "--sync-version"])
        completed = subprocess.run(
            [sys.executable, str(SKILL / "changelog.py"), *root, "between", "0.1.0", "0.1.1"],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        self.assertIn("format json", completed.stdout)
        self.assertNotIn("Exercise the changelog", completed.stdout)
        self.assertTrue((self.root / "outputs" / "changelog-0.1.0-to-0.1.1.json").is_file())
        self.assertFalse((self.root / "outputs" / "changelog-0.1.0-to-0.1.1.md").exists())
        self.assertEqual(main([*root, "between", "0.1.0", "0.1.1", "--format", "md"]), 0)
        markdown = (self.root / "outputs" / "changelog-0.1.0-to-0.1.1.md").read_text(encoding="utf-8")
        self.assertTrue(markdown.startswith("<!-- changelog.py:between -->"))
        self.assertIn("### 0.1.1", markdown)
        self.assertIn("README.md", markdown)
        with self.assertRaisesRegex(ValueError, "disagrees"):
            main([*root, "between", "0.1.0", "0.1.1", "--format", "json", "--output", "outputs/span.md"])

    def test_archive_round_trip_prints_size_not_bytes(self):
        blob = self.root / "blob.bin"
        blob.write_bytes(b"\0\1binary-and-text\n")
        root = ["--root", str(self.root)]
        self.assertEqual(main([*root, "archive", "--dest", "history/blob.bin.gz", "blob.bin"]), 0)
        listed = subprocess.run(
            [sys.executable, str(SKILL / "changelog.py"), *root, "archives"],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertIn("history/blob.bin.gz", listed.stdout)
        self.assertIn("\tfile", listed.stdout)
        self.assertNotIn("binary-and-text", listed.stdout)
        extracted = subprocess.run(
            [sys.executable, str(SKILL / "changelog.py"), *root, "extract", "history/blob.bin.gz", "--output", "restored.bin"],
            text=True,
            capture_output=True,
            check=False,
        )
        self.assertEqual(extracted.returncode, 0, extracted.stderr)
        self.assertIn("bytes ", extracted.stdout)
        self.assertNotIn("binary-and-text", extracted.stdout)
        self.assertEqual((self.root / "restored.bin").read_bytes(), blob.read_bytes())
        alien = self.root / "restored.bin"
        alien.write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "refusing to overwrite"):
            main([*root, "extract", "history/blob.bin.gz", "--output", "restored.bin"])


if __name__ == "__main__":
    unittest.main()
