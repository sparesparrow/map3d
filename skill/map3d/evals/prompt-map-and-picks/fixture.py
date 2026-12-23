"""Write the eval's inputs: a small mcp-prompts library in the workspace and an earlier profile map with
picks in the run's own map3d store. Stdlib only and free of map3d imports, because it runs in
the eval workspace. tests/test_core.py checks that the ids below still match what map3d builds."""
import json
import os
from pathlib import Path

PROMPTS = [  # folder, id, name, template?, description, content
    ("development", "repo-tour-brief", "Repo tour", True, "Get an overview of an unknown repository.",
     "List the main modules of {{repo}} and how they depend on each other."),
    ("development", "review-diff-checklist", "Diff review checklist", False, "What to check in a code review.",
     "Check error handling, tests and naming. For an unknown repository start with repo-tour-brief."),
    ("general", "failing-test-hunt", "Failing test hunt", True, "Find why a test fails.",
     "Reproduce {{test}}, narrow it down, and only then propose a fix."),
    ("general", "phone-call-notes", "Phone call notes", False, "Turn a phone call into short notes.",
     "Write who called, what they want and by when."),
    ("general", "tasker-profile-draft", "Tasker profile draft", True, "Design a Tasker profile for the phone.",
     "Describe the trigger and the actions for {{goal}}."),
    ("misc", "voice-command-learning", "Learning voice commands", False, "Learn new voice commands from corrections.",
     "When the user corrects a command, store the phrase and its meaning."),
    ("misc", "spoken-answer-style", "Spoken answer style", False, "Keep spoken answers short.",
     "Answer in one or two sentences without lists."),
    ("misc", "release-notes-draft", "Release notes draft", True, "Draft release notes from merged changes.",
     "Summarise the changes since {{tag}} for users."),
]
PROFILES = {
    "phone": {"description": "Phone work", "prompts": ["phone-call-notes"], "templates": ["tasker-profile-draft"]},
    "coding": {"description": "Software development", "prompts": ["development"], "templates": ["development"]},
}
# The user picked the whole "phone" column, then two single prompts: a template and a plain one.
MAP = "prompts-profile"
COLUMN = "g-root-phone"
PICKS = [COLUMN, "Bez profilu::release-notes-draft", "coding::review-diff-checklist"]


def write_library(lib: Path) -> None:
    for folder, pid, name, template, desc, content in PROMPTS:
        f = lib / folder / f"{pid}.json"
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps({"id": pid, "name": name, "description": desc, "content": content, "isTemplate": template,
                                 "tags": [folder], "version": "1.0.0"}, ensure_ascii=False, indent=1))
    (lib / "profiles.json").write_text(json.dumps({"profiles": PROFILES}, ensure_ascii=False, indent=1))


def picked_map() -> dict:
    """The profile map the picks were made in, reduced to what the selection needs."""
    def column(cid, title, ids):
        return {"id": cid, "title": title, "children": [
            {"id": f"{title}::{p[1]}", "title": p[2], "body": p[4], "tag": "template" if p[3] else "prompt"} for p in PROMPTS if p[1] in ids]}
    phone = {"phone-call-notes", "tasker-profile-draft"}
    coding = {p[1] for p in PROMPTS if p[0] == "development"}
    rest = {p[1] for p in PROMPTS} - phone - coding
    return {"title": "Prompty podle profilů", "kind": "prompts", "links": [], "root": {"id": "root", "title": "Knihovna promptů", "children": [
        column("g-root-bez-profilu", "Bez profilu", rest), column("g-root-coding", "coding", coding), column(COLUMN, "phone", phone)]}}


def write_store(store: Path) -> None:
    for folder, data in (("maps", picked_map()), ("selections", {"ids": PICKS})):
        (store / folder).mkdir(parents=True, exist_ok=True)
        (store / folder / f"{MAP}.json").write_text(json.dumps(data, ensure_ascii=False))


if __name__ == "__main__":
    write_library(Path("prompts"))
    write_store(Path(os.environ["HOME"]) / ".local" / "share" / "map3d")
