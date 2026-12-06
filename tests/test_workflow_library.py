from __future__ import annotations

import hashlib
import json
from pathlib import Path

from beehaiive.records import Record, as_dict, as_list, dig
from beehaiive.workflows import WorkflowLibrary
from beehaiive.workflows.library import _MAX_BYTES, first_paragraph, workflow_map
from beehaiive.workflows.nodes import Place

BUILD = """\
name: pbi-build
description: |
  Builds a PBI.

  More detail.
model: sonnet
returns: finish
inputs:
  issue:
    description: The issue.
    default: 3
  flag: not a mapping
nodes:
  # Reads the queue.
  - id: read
    bash: node "$PACK_DIR/scripts/cli.mjs" status
  - id: check
    include: pbi-check
    with:
      issue: $INPUTS.issue
  - id: repeat
    loop_group:
      nodes:
        - id: fix
          include: pbi-fix
  - id: finish
    depends_on: [check, ghost]
    prompt: Done.
"""

CLI = """\
// The queue's command line.

// Prints the queue.
export function status() {
  return 1;
}

runCli({ commands: { status } });
"""


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, "utf-8")
    return path


def manifest(folder: Path, document: Record) -> None:
    write(folder / "archon-plugin.json", json.dumps(document))


def sample_home(tmp_path: Path) -> Path:
    """A dod-guard pack, a pack with no usable name, and loose files."""
    flows = tmp_path / "workflows"
    dod = flows / "dod"
    manifest(dod, {"name": "dod-guard", "entrypoints": {"build": "build/build.yaml"}})
    write(dod / "build" / "build.yaml", BUILD)
    write(dod / "build" / "commands" / "note.yaml", "name: not-a-workflow\n")
    write(dod / "check" / "check.yaml", "name: pbi-check\nnodes: []\n")
    write(dod / "check" / "check.stubs.yaml", "name: stubs\n")
    write(dod / "fix" / "fix.yaml", "name: pbi-fix\n")
    write(dod / "scripts" / "cli.mjs", CLI)
    write(dod / "scripts" / "stub.yaml", "name: script-stub\n")
    write(flows / "loose" / "broken.yaml", "name: broken\nnodes: [\n")
    write(flows / "loose" / "solo.yml", "description: 7\n")
    other = flows / "other"
    manifest(other, {"name": 5})
    write(other / "dup.yaml", "name: pbi-check\n")
    write(other / "main.yaml", "name: other-flow\n")
    return tmp_path


def rows_of(library: WorkflowLibrary) -> dict[str, Record]:
    return {str(row["name"]): row for row in library.catalog()}


def test_the_catalog_lists_each_workflow_once_by_pack(tmp_path: Path) -> None:
    rows = rows_of(WorkflowLibrary(sample_home(tmp_path)))

    # Commands, scripts and stub files hold no workflows, and the second
    # pbi-check (other/dup.yaml) gives way to the first in path order.
    assert list(rows) == [
        "pbi-build",
        "pbi-check",
        "pbi-fix",
        "broken",
        "solo",
        "other-flow",
    ]
    assert rows["pbi-check"]["file"] == "dod/check/check.yaml"
    assert {name: row["pack"] for name, row in rows.items()} == {
        "pbi-build": "dod-guard",
        "pbi-check": "dod-guard",
        "pbi-fix": "dod-guard",
        "broken": "",
        "solo": "",
        "other-flow": "other",
    }


def test_the_catalog_marks_entry_points_and_includes(tmp_path: Path) -> None:
    rows = rows_of(WorkflowLibrary(sample_home(tmp_path)))

    assert rows["pbi-build"] == {
        "name": "pbi-build",
        "description": "Builds a PBI.",
        "source": "global",
        "file": "dod/build/build.yaml",
        "pack": "dod-guard",
        "entrypoint": True,
        "includes": ["pbi-check", "pbi-fix"],
        "includedBy": [],
        "error": None,
    }
    assert [n for n, row in rows.items() if row["entrypoint"]] == ["pbi-build"]
    assert rows["pbi-check"]["includedBy"] == ["pbi-build"]
    # An include inside a loop counts as well.
    assert rows["pbi-fix"]["includedBy"] == ["pbi-build"]
    assert rows["solo"]["description"] == ""


def test_a_changed_manifest_is_read_again(tmp_path: Path) -> None:
    home = sample_home(tmp_path)
    library = WorkflowLibrary(home)
    assert rows_of(library)["pbi-fix"]["entrypoint"] is False

    dod = home / "workflows" / "dod"
    manifest(dod, {"name": "dod-guard", "entrypoints": {"fix": "fix/fix.yaml"}})

    # The workflow files did not change, yet the flags follow the manifest.
    rows = rows_of(library)
    assert (rows["pbi-fix"]["entrypoint"], rows["pbi-build"]["entrypoint"]) == (
        True,
        False,
    )


def test_a_file_that_fails_to_parse_is_reported(tmp_path: Path) -> None:
    library = WorkflowLibrary(sample_home(tmp_path))

    row = rows_of(library)["broken"]
    mapped = library.map("broken")

    assert str(row["error"]).startswith("The file is not valid YAML on line ")
    assert row["includes"] == []
    assert mapped is not None
    assert mapped["error"] == row["error"]
    assert (mapped["nodes"], mapped["checks"]) == ([], [])


def test_the_map_of_one_workflow_is_built_from_its_file(tmp_path: Path) -> None:
    home = sample_home(tmp_path)

    mapped = WorkflowLibrary(home).map("pbi-build")

    assert mapped is not None
    raw = (home / "workflows" / "dod" / "build" / "build.yaml").read_bytes()
    assert mapped["hash"] == hashlib.sha256(raw).hexdigest()
    assert (mapped["name"], mapped["file"], mapped["pack"]) == (
        "pbi-build",
        "dod/build/build.yaml",
        "dod-guard",
    )
    assert (mapped["source"], mapped["entrypoint"], mapped["error"]) == (
        "global",
        True,
        None,
    )
    assert mapped["description"] == "Builds a PBI.\n\nMore detail.\n"
    assert (mapped["model"], mapped["returns"]) == ("sonnet", "finish")
    assert mapped["inputs"] == [
        {"name": "issue", "description": "The issue.", "default": 3},
        {"name": "flag", "description": "", "default": None},
    ]
    nodes = [as_dict(n) or {} for n in as_list(mapped["nodes"])]
    assert [n["id"] for n in nodes] == ["read", "check", "repeat", "finish"]
    assert nodes[0]["why"] == "Reads the queue."
    # $PACK_DIR is the pack's folder, so the node's script is read.
    assert dig(nodes[0], "what", "file") == "dod/scripts/cli.mjs"
    assert dig(nodes[0], "what", "doc") == "Prints the queue."
    assert dig(as_list(nodes[2]["children"])[0], "what", "workflow") == "pbi-fix"
    assert mapped["checks"] == [
        {
            "level": "error",
            "node": "finish",
            "message": "It depends on ghost, but this workflow has no node ghost.",
        }
    ]


def test_the_map_names_who_includes_a_workflow(tmp_path: Path) -> None:
    library = WorkflowLibrary(sample_home(tmp_path))

    check = library.map("pbi-check")
    solo = library.map("solo")

    assert check is not None and check["includedBy"] == ["pbi-build"]
    assert check["entrypoint"] is False
    assert solo is not None and (solo["pack"], solo["includedBy"]) == ("", [])


def test_a_missing_name_has_no_map(tmp_path: Path) -> None:
    library = WorkflowLibrary(sample_home(tmp_path))

    assert library.map("no-such-flow") is None
    assert WorkflowLibrary(tmp_path / "empty").catalog() == []


def test_files_too_big_or_not_text_are_left_out(tmp_path: Path) -> None:
    flows = tmp_path / "workflows"
    write(flows / "big.yaml", "name: big\n# " + "x" * _MAX_BYTES + "\n")
    (flows / "bad.yaml").write_bytes(b"name: bad\n\xff\xfe\n")
    (flows / "bom.yaml").write_bytes(b"\xef\xbb\xbfname: with-bom\n")

    assert list(rows_of(WorkflowLibrary(tmp_path))) == ["with-bom"]


def test_a_changed_file_is_read_again(tmp_path: Path) -> None:
    library = WorkflowLibrary(sample_home(tmp_path))
    first = rows_of(library)
    kept = rows_of(library)

    solo = tmp_path / "workflows" / "loose" / "solo.yml"
    solo.write_text("name: solo-renamed\ndescription: Longer now.\n", "utf-8")
    again = rows_of(library)

    assert kept == first
    assert "solo" not in again
    assert again["solo-renamed"]["description"] == "Longer now."


def test_a_served_copy_maps_without_its_file() -> None:
    data: Record = {"description": 5, "model": None, "returns": 1, "nodes": "x"}

    mapped = workflow_map(data, (), Place(None, None, None, ()), None)

    assert mapped == {
        "description": "",
        "model": "",
        "returns": "",
        "inputs": [],
        "nodes": [],
        "checks": [],
    }


def test_first_paragraph_reads_only_text() -> None:
    assert first_paragraph("  One\nline.\n\nTwo.") == "One line."
    assert first_paragraph(None) == ""
