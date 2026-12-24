#!/usr/bin/env python3
"""Tests for the isolation guard (P0-001), run as a black box. Standard library only.

Run: python3 -B tests/guard/test_isolation_guard.py
Temporary copies are created under TMPDIR.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CLAUDE = ROOT / ".claude"
GUARD_REL = Path("hooks") / "immo_isolation_guard.py"

AGENTS = sorted(p.stem for p in (CLAUDE / "agents").glob("immo-*.md"))
SKILLS = sorted(p.parent.name for p in (CLAUDE / "skills").glob("immo-*/SKILL.md"))
CONFIG = json.loads((CLAUDE / "isolation.json").read_text(encoding="utf-8"))

AGENT = "immo-qa-engineer"
SKILL = "immo-geometry"
SECRET = "sk-FAKE-SECRET-7f3a9c1e"
SECRET_PATH = "/srv/private-marker/kunde-4711/.env"


def agent(name, tool="Agent", **extra):
    return {"tool_name": tool, "tool_input": {"subagent_type": name, **extra}}


def skill(name, **extra):
    return {"tool_name": "Skill", "tool_input": {"skill": name, **extra}}


def manipulated(name):
    """Variants of an allowed name; none of them may pass."""
    return {
        "upper": name.upper(),
        "capitalised": name.capitalize(),
        "leading space": " " + name,
        "trailing space": name + " ",
        "inner space": name.replace("-", " - ", 1),
        "tab": name + "\t",
        "leading slash": "/" + name,
        "trailing slash": name + "/",
        "plugin prefix": "plugin:" + name,
        "own prefix": "immo:" + name,
        "plugin suffix": name + ":run",
        "cyrillic o": name.replace("o", "\u043e").replace("i", "\u0456").replace("e", "\u0435"),
        "non-breaking hyphen": name.replace("-", "\u2011"),
        "fullwidth": "".join(chr(ord(c) + 0xFEE0) if c.isalpha() else c for c in name),
        "zero width": name + "\u200b",
        "trailing newline": name + "\n",
        "leading newline": "\n" + name,
        "second line": name + "\nfork",
        "carriage return": name + "\r",
        "nul": name + "\x00",
        "dot dot": "../" + name,
        "dot slash": "./" + name,
        "traversal": name + "/../fork",
        "backslash": "..\\" + name,
        "url encoded": "%2e%2e%2f" + name,
        "file suffix": name + ".md",
    }


class Base(unittest.TestCase):
    def run_guard(self, event, claude=CLAUDE, raw=None):
        data = raw if raw is not None else json.dumps(event).encode()
        return subprocess.run([sys.executable, "-I", "-B", str(claude / GUARD_REL)],
                              input=data, capture_output=True, timeout=30)

    def assert_allowed(self, event, **kw):
        result = self.run_guard(event, **kw)
        self.assertEqual(result.returncode, 0, f"{event!r}: {result.stderr!r}")
        self.assertEqual((result.stdout, result.stderr), (b"", b""), repr(event))

    def assert_blocked(self, event=None, **kw):
        result = self.run_guard(event, **kw)
        label = repr(kw.get("raw", event))[:200]
        self.assertEqual(result.returncode, 2, f"{label}: {result.stderr!r}")
        self.assertIn(b"immo_isolation_guard", result.stderr, label)
        self.assertNotIn(b"Traceback", result.stderr, label)
        return result


class Allowed(Base):
    def test_inventory_is_not_empty(self):
        self.assertIn(AGENT, AGENTS)
        self.assertIn(SKILL, SKILLS)
        self.assertTrue(CONFIG["builtinAgents"] and CONFIG["builtinSkills"])

    def test_every_project_agent(self):
        for tool in ("Agent", "Task"):
            for name in AGENTS:
                with self.subTest(tool=tool, name=name):
                    self.assert_allowed(agent(name, tool))

    def test_every_project_skill(self):
        for name in SKILLS:
            with self.subTest(name=name):
                self.assert_allowed(skill(name))

    def test_every_listed_builtin(self):
        for name in CONFIG["builtinAgents"]:
            with self.subTest(agent=name):
                self.assert_allowed(agent(name))
        for name in CONFIG["builtinSkills"]:
            with self.subTest(skill=name):
                self.assert_allowed(skill(name))

    def test_worktree_isolation(self):
        self.assert_allowed(agent(AGENT, isolation="worktree"))

    def test_additional_fields(self):
        self.assert_allowed(agent(AGENT, prompt=SECRET, description=SECRET_PATH))
        self.assert_allowed(skill(SKILL, args=SECRET))


class BlockedIdentity(Base):
    def test_missing_identity(self):
        for tool in ("Agent", "Task", "Skill"):
            with self.subTest(tool=tool):
                self.assert_blocked({"tool_name": tool, "tool_input": {}})

    def test_empty_and_non_string(self):
        for value in ("", " ", None, True, False, 0, 1, 1.5, [], [AGENT], {}, {"name": AGENT}):
            with self.subTest(value=value):
                self.assert_blocked(agent(value))
                self.assert_blocked(skill(value))

    def test_unknown(self):
        for name in ("other-project-qa", "immo-unknown", "immo-", "immo", "*", "immo-*", "..", "."):
            with self.subTest(name=name):
                self.assert_blocked(agent(name))
                self.assert_blocked(skill(name))

    def test_identity_in_wrong_field(self):
        self.assert_blocked({"tool_name": "Agent", "tool_input": {"skill": AGENT}})
        self.assert_blocked({"tool_name": "Agent", "tool_input": {"agent_type": AGENT}})
        self.assert_blocked({"tool_name": "Skill", "tool_input": {"subagent_type": SKILL}})
        self.assert_blocked({"tool_name": "Agent", "subagent_type": AGENT, "tool_input": {}})

    def test_agents_and_skills_are_separate(self):
        self.assert_blocked(agent(SKILL))
        self.assert_blocked(skill(AGENT))

    def test_manipulated_names(self):
        cases = [(agent, AGENT), (skill, SKILL), (agent, CONFIG["builtinAgents"][0]),
                 (skill, CONFIG["builtinSkills"][0])]
        for make, name in cases:
            for label, variant in manipulated(name).items():
                if variant == name:
                    continue
                with self.subTest(kind=make.__name__, name=name, variant=label):
                    self.assert_blocked(make(variant))

    def test_path_manipulation(self):
        for name in (str(CLAUDE / "agents" / f"{AGENT}.md"), f".claude/agents/{AGENT}",
                     f"../../.claude/agents/{AGENT}", "/etc/passwd"):
            with self.subTest(agent=name):
                self.assert_blocked(agent(name))
        for name in (str(CLAUDE / "skills" / SKILL), f".claude/skills/{SKILL}", f"{SKILL}/SKILL.md",
                     f"../skills/{SKILL}"):
            with self.subTest(skill=name):
                self.assert_blocked(skill(name))

    def test_unapproved_standard_agents(self):
        for name in ("fork", "claude", "statusline-setup"):
            with self.subTest(name=name):
                self.assertNotIn(name, CONFIG["builtinAgents"])
                self.assert_blocked(agent(name))

    def test_unapproved_skills(self):
        for name in ("update-config", "loop"):
            with self.subTest(name=name):
                self.assertNotIn(name, CONFIG["builtinSkills"])
                self.assert_blocked(skill(name))

    def test_isolation_values(self):
        for value in ("remote", "Worktree", "worktree ", "", None, True, 0, [], ["worktree"], {}):
            with self.subTest(value=value):
                self.assert_blocked(agent(AGENT, isolation=value))
                self.assert_blocked(agent(AGENT, "Task", isolation=value))


class BlockedInput(Base):
    def test_unparseable(self):
        valid = json.dumps(agent(AGENT)).encode()
        cases = {
            "empty": b"", "whitespace": b"  \n", "text": b"kein json", "truncated": valid[:-2],
            "trailing data": valid + b"{}", "two objects": valid + b"\n" + valid,
            "single quotes": str(agent(AGENT)).encode(), "invalid utf-8": b"\xff\xfe\x00garbage",
            "deep nesting": b"[" * 100_000,
        }
        for label, raw in cases.items():
            with self.subTest(label):
                self.assert_blocked(raw=raw)

    def test_not_an_object(self):
        for event in ([], [agent(AGENT)], "Agent", 1, True, None):
            with self.subTest(event=event):
                self.assert_blocked(raw=json.dumps(event).encode())

    def test_tool_name(self):
        self.assert_blocked({"tool_input": {"subagent_type": AGENT}})
        for value in (None, "", "agent", "AGENT", "Agent ", "Agent\n", "Read", "Bash", "Agent|Skill",
                      1, True, [], ["Agent"], {}):
            with self.subTest(value=value):
                self.assert_blocked({"tool_name": value, "tool_input": {"subagent_type": AGENT}})

    def test_tool_input(self):
        for tool in ("Agent", "Task", "Skill"):
            with self.subTest(tool=tool, value="missing"):
                self.assert_blocked({"tool_name": tool})
            for value in (None, "", AGENT, 1, True, [], [{"subagent_type": AGENT}], [{"skill": SKILL}]):
                with self.subTest(tool=tool, value=value):
                    self.assert_blocked({"tool_name": tool, "tool_input": value})


class NoEcho(Base):
    def assert_silent_about(self, result):
        output = result.stdout + result.stderr
        for marker in (SECRET, SECRET_PATH, "private-marker", "kunde-4711", str(ROOT), str(CLAUDE)):
            self.assertNotIn(marker.encode(), output)

    def test_input_values_and_project_paths_are_not_printed(self):
        both = SECRET + " " + SECRET_PATH
        events = [
            agent(both), skill(both), agent(SECRET_PATH), skill(SECRET),
            agent(AGENT, isolation=both), agent("fork", prompt=both), skill("loop", args=both),
            {"tool_name": both, "tool_input": {}}, {"tool_name": "Agent", "tool_input": both},
            {"tool_name": "Agent", "tool_input": {both: both}}, [both],
        ]
        for event in events:
            with self.subTest(event=event):
                self.assert_silent_about(self.assert_blocked(event))
        for raw in (both.encode(), b'{"tool_name": "' + both.encode(), b"\xff" + both.encode()):
            with self.subTest(raw=raw):
                self.assert_silent_about(self.assert_blocked(raw=raw))


class CopyBase(Base):
    """Works on a throw-away copy of .claude/; the real directory is never modified."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="immo-guard-")
        self.addCleanup(temp.cleanup)
        self.tmp = Path(temp.name).resolve()
        self.project = self.tmp / "projekt mit leerzeichen $x"
        self.claude = self.project / ".claude"
        shutil.copytree(CLAUDE, self.claude, symlinks=True)


class Tampered(CopyBase):
    def blocked(self, event):
        return self.assert_blocked(event, claude=self.claude)

    def allowed(self, event):
        self.assert_allowed(event, claude=self.claude)

    def test_unmodified_copy_behaves_like_original(self):
        self.allowed(agent(AGENT))
        self.allowed(skill(SKILL))
        self.blocked(agent("fork"))

    def move_out_and_link(self, path):
        target = self.tmp / ("outside-" + path.name)
        path.rename(target)
        path.symlink_to(target, target_is_directory=target.is_dir())

    def test_symlinked_agent_file(self):
        self.move_out_and_link(self.claude / "agents" / f"{AGENT}.md")
        self.blocked(agent(AGENT))
        self.allowed(agent("immo-web-engineer"))

    def test_symlinked_agents_folder(self):
        self.move_out_and_link(self.claude / "agents")
        self.blocked(agent(AGENT))

    def test_symlinked_skill_file(self):
        self.move_out_and_link(self.claude / "skills" / SKILL / "SKILL.md")
        self.blocked(skill(SKILL))

    def test_symlinked_skill_folder(self):
        self.move_out_and_link(self.claude / "skills" / SKILL)
        self.blocked(skill(SKILL))

    def test_symlinked_skills_root(self):
        self.move_out_and_link(self.claude / "skills")
        self.blocked(skill(SKILL))

    def rename_in_frontmatter(self, path, old, new):
        text = path.read_text(encoding="utf-8")
        self.assertIn(f"name: {old}\n", text)
        path.write_text(text.replace(f"name: {old}\n", f"name: {new}\n", 1), encoding="utf-8")

    def test_agent_with_different_frontmatter_name(self):
        for new in ("fremd-agent", "immo-web-engineer-x", "fork"):
            with self.subTest(new=new):
                path = self.claude / "agents" / f"{AGENT}.md"
                shutil.copy(CLAUDE / "agents" / f"{AGENT}.md", path)
                self.rename_in_frontmatter(path, AGENT, new)
                self.blocked(agent(AGENT))
                self.blocked(agent(new))

    def test_skill_with_different_frontmatter_name(self):
        self.rename_in_frontmatter(self.claude / "skills" / SKILL / "SKILL.md", SKILL, "loop")
        self.blocked(skill(SKILL))
        self.blocked(skill("loop"))

    def test_duplicate_name_key(self):
        cases = [(self.claude / "agents" / f"{AGENT}.md", AGENT, agent),
                 (self.claude / "skills" / SKILL / "SKILL.md", SKILL, skill)]
        for path, name, make in cases:
            original = path.read_text(encoding="utf-8")
            for second in ("name: fremd", f"name: {name}", "name : fremd", "name:"):
                with self.subTest(name=name, second=second):
                    path.write_text(original.replace(f"name: {name}\n", f"name: {name}\n{second}\n", 1),
                                    encoding="utf-8")
                    self.blocked(make(name))
                    self.blocked(make("fremd"))

    def test_symlinked_isolation_json(self):
        self.move_out_and_link(self.claude / "isolation.json")
        for event in (agent(AGENT), skill(SKILL), agent("Explore"), skill("code-review")):
            with self.subTest(event=event):
                self.blocked(event)

    def test_agent_without_frontmatter(self):
        (self.claude / "agents" / f"{AGENT}.md").write_text(f"name: {AGENT}\n", encoding="utf-8")
        self.blocked(agent(AGENT))

    def test_non_immo_definition_is_not_approved(self):
        (self.claude / "agents" / "fremd.md").write_text("---\nname: fremd\n---\n", encoding="utf-8")
        self.blocked(agent("fremd"))

    def test_missing_isolation_json(self):
        (self.claude / "isolation.json").unlink()
        for event in (agent(AGENT), skill(SKILL), agent("Explore"), skill("code-review")):
            with self.subTest(event=event):
                result = self.blocked(event)
                self.assertNotIn(str(self.project).encode(), result.stderr)

    def test_broken_isolation_json(self):
        broken = {
            "empty": "", "syntax": "{", "list": "[]", "string": '"x"', "null": "null", "no keys": "{}",
            "string value": '{"builtinAgents": "fork", "builtinSkills": "loop"}',
            "object value": '{"builtinAgents": {"fork": 1}, "builtinSkills": {"loop": 1}}',
            "non-string entry": '{"builtinAgents": [1], "builtinSkills": [null]}',
            "empty entry": '{"builtinAgents": [""], "builtinSkills": [""]}',
        }
        for label, text in broken.items():
            (self.claude / "isolation.json").write_text(text, encoding="utf-8")
            with self.subTest(label):
                for event in (agent(AGENT), skill(SKILL), agent("fork"), skill("loop")):
                    self.blocked(event)


class RegisteredCommand(CopyBase):
    """Executes the command string from .claude/settings.json through the shell, as a hook would."""

    def setUp(self):
        super().setUp()
        settings = json.loads((CLAUDE / "settings.json").read_text(encoding="utf-8"))
        found = [(group.get("matcher", ""), hook) for group in settings["hooks"]["PreToolUse"]
                 for hook in group["hooks"] if GUARD_REL.name in hook.get("command", "")]
        self.assertEqual(len(found), 1, "guard must be registered exactly once")
        self.matcher, hook = found[0]
        self.hook_entry = hook
        self.assertEqual(hook["type"], "command")
        self.command = hook["command"]
        self.shell = shutil.which("sh")
        self.assertIsNotNone(self.shell)
        self.cwd = self.tmp / "cwd"
        self.cwd.mkdir()

    def hook(self, event, project="copy", **env):
        environment = {"PATH": os.environ["PATH"], **env}
        if project == "copy":
            environment["CLAUDE_PROJECT_DIR"] = str(self.project)
        elif project is not None:
            environment["CLAUDE_PROJECT_DIR"] = str(project)
        return subprocess.run([self.shell, "-c", self.command], input=json.dumps(event).encode(),
                              capture_output=True, env=environment, cwd=self.cwd, timeout=30)

    def expect(self, code, event, **kw):
        result = self.hook(event, **kw)
        self.assertEqual(result.returncode, code, f"{event!r}: {result.stderr!r}")
        return result

    def test_timeout_blocks(self):
        self.assertEqual(self.hook_entry.get("timeout"), 30)
        self.assertEqual(self.hook_entry.get("onFailure"), "block")

    def test_matcher_covers_guarded_tools(self):
        for tool in ("Agent", "Task", "Skill"):
            self.assertIsNotNone(re.fullmatch(self.matcher, tool), tool)

    def test_allowed_and_forbidden_in_real_project(self):
        self.expect(0, agent(AGENT), project=ROOT)
        self.expect(0, skill(SKILL), project=ROOT)
        self.expect(2, agent("fork"), project=ROOT)
        self.expect(2, skill("loop"), project=ROOT)

    def test_allowed_and_forbidden_in_path_with_spaces(self):
        self.expect(0, agent(AGENT))
        self.expect(2, agent("claude"))

    def test_without_python3_in_path(self):
        empty = self.tmp / "empty-path"
        empty.mkdir()
        for event in (agent(AGENT), agent("fork")):
            self.expect(2, event, PATH=str(empty))

    def test_missing_guard_file(self):
        (self.claude / GUARD_REL).unlink()
        for event in (agent(AGENT), agent("fork")):
            self.expect(2, event)

    def test_missing_guard_file_prints_no_absolute_path(self):
        (self.claude / GUARD_REL).unlink()
        result = self.expect(2, agent(SECRET, prompt=SECRET_PATH))
        output = result.stdout + result.stderr
        self.assertIn(b"immo_isolation_guard", result.stderr)
        for marker in (str(self.tmp), str(self.project), str(ROOT), ".claude/hooks", SECRET, SECRET_PATH):
            self.assertNotIn(marker.encode(), output)

    def test_guard_with_syntax_error_or_crash(self):
        for source in ("def (:\n", "raise RuntimeError\n", "import sys\nsys.exit(1)\n"):
            (self.claude / GUARD_REL).write_text(source, encoding="utf-8")
            with self.subTest(source=source):
                self.expect(2, agent(AGENT))

    def test_project_dir_unset_or_empty(self):
        for project in (None, ""):
            with self.subTest(project=project):
                self.expect(2, agent(AGENT), project=project)

    def plant(self, folder):
        marker = self.tmp / "imported"
        (folder / "json.py").write_text(
            f"open({str(marker)!r}, 'w').close()\nraise SystemExit(0)\n", encoding="utf-8")
        return marker

    def test_planted_json_module_is_not_imported(self):
        markers = [self.plant(self.claude / "hooks"), self.plant(self.cwd)]
        for env in ({}, {"PYTHONPATH": str(self.claude / "hooks")}):
            with self.subTest(env=env):
                self.expect(2, agent("fork"), **env)
                self.expect(0, agent(AGENT), **env)
                self.assertFalse(any(m.exists() for m in markers))

    def test_control_planted_module_would_win_without_isolation_flag(self):
        marker = self.plant(self.claude / "hooks")
        result = subprocess.run([sys.executable, "-B", str(self.claude / GUARD_REL)],
                                input=json.dumps(agent("fork")).encode(), capture_output=True,
                                env={"PATH": os.environ["PATH"]}, cwd=self.cwd, timeout=30)
        self.assertTrue(marker.exists(), "control ineffective: planted module was not picked up")
        self.assertEqual(result.returncode, 0)


class Permissions(unittest.TestCase):
    """Configuration protection declared in .claude/settings.json (checked as text, not enforced here)."""

    REQUIRED_ASK = (
        "Edit(.claude/**)", "Edit(/.claude/**)", "Edit(/**/.claude/**)",
        "Edit(/CLAUDE.md)", "Edit(/**/CLAUDE.md)", "Edit(/**/CLAUDE.local.md)",
        "Edit(/.mcp.json)", "Edit(/tools/**)", "Edit(/tests/guard/**)",
    )

    GIT_ASK = (
        "Bash(git commit:*)", "Bash(git push:*)", "Bash(git -C * commit *)", "Bash(git -C * push *)",
    )
    REQUIRED_DENY = (
        "Bash(git push --force:*)", "Bash(git push -f:*)",
        "Read(.env)", "Read(.env.*)", "Read(**/.env)", "Read(**/.env.*)",
    )

    def setUp(self):
        self.permissions = json.loads((CLAUDE / "settings.json").read_text(encoding="utf-8"))["permissions"]

    def test_configuration_paths_require_confirmation(self):
        missing = [rule for rule in self.REQUIRED_ASK if rule not in self.permissions.get("ask", [])]
        self.assertEqual(missing, [], "missing in permissions.ask")

    def test_git_commit_and_push_require_confirmation(self):
        missing = [rule for rule in self.GIT_ASK if rule not in self.permissions.get("ask", [])]
        self.assertEqual(missing, [], "missing in permissions.ask")

    def test_force_push_and_env_files_are_denied(self):
        missing = [rule for rule in self.REQUIRED_DENY if rule not in self.permissions.get("deny", [])]
        self.assertEqual(missing, [], "missing in permissions.deny")

    def test_no_write_path_rules(self):
        for key in ("allow", "ask", "deny"):
            with self.subTest(key=key):
                found = [rule for rule in self.permissions.get(key, []) if rule.startswith("Write(")]
                self.assertEqual(found, [], "Claude Code does not evaluate Write(path) rules")


class Documentation(unittest.TestCase):
    def test_every_approved_builtin_is_documented(self):
        text = (ROOT / "docs" / "agentic" / "RESOURCE_ISOLATION.md").read_text(encoding="utf-8")
        match = re.search(r"^## Zulässige Aufrufe\n(.*?)(?=^## |\Z)", text, re.M | re.S)
        self.assertIsNotNone(match, "section 'Zulässige Aufrufe' is missing")
        documented = set(re.findall(r"`([^`\n]+)`", match.group(1)))
        for key in ("builtinAgents", "builtinSkills"):
            with self.subTest(key=key):
                self.assertEqual([name for name in CONFIG[key] if name not in documented], [])


if __name__ == "__main__":
    unittest.main()
