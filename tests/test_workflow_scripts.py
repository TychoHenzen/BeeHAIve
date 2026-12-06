from __future__ import annotations

from pathlib import Path

from beehaiive.workflows.scripts import _MAX_BYTES, ScriptDoc, ScriptReader

BUILD = """\
#!/usr/bin/env node
// Runs the build queue.
import { runCli } from "./cli.mjs";

// Shows what is queued.
export function status(args) {
  return args;
}

/**
 * Starts every item.
 */
export async function runAll(args) {
  return args;
}

runCli({
  commands: {
    status,
    "run-all": async (args) => runAll(args),
    again: runAll,
  },
});
"""


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, "utf-8")
    return path


def pack_of(tmp_path: Path) -> Path:
    return tmp_path / "workflows" / "dod"


def reader(tmp_path: Path) -> ScriptReader:
    return ScriptReader(tmp_path / "workflows")


def runner(commands: dict[str, str]) -> str:
    """A runCli table that hands each command to the named function."""
    rows = "".join(f"    {name}: {target},\n" for name, target in commands.items())
    return f"runCli({{\n  commands: {{\n{rows}  }},\n}});\n"


def test_a_command_resolves_to_the_function_it_runs(tmp_path: Path) -> None:
    write(pack_of(tmp_path) / "scripts" / "build.mjs", BUILD)

    doc = reader(tmp_path).call(
        'set -e\nnode "$PACK_DIR/scripts/build.mjs" run-all --repo=x\n',
        pack_of(tmp_path),
    )

    assert doc == ScriptDoc(
        file="dod/scripts/build.mjs",
        command="run-all",
        function="runAll",
        line=13,
        header="Runs the build queue.",
        doc="Starts every item.",
        code="export async function runAll(args) {\n  return args;\n}",
        handler="",
        starts=(),
    )


def test_a_shorthand_entry_names_its_own_function(tmp_path: Path) -> None:
    write(pack_of(tmp_path) / "scripts" / "build.mjs", BUILD)

    doc = reader(tmp_path).call(
        "bun run ${PACK_DIR}/scripts/build.mjs status", pack_of(tmp_path)
    )

    assert doc is not None
    assert (doc.function, doc.line, doc.doc) == ("status", 6, "Shows what is queued.")


def test_a_command_the_table_lacks_shows_only_the_script(tmp_path: Path) -> None:
    write(pack_of(tmp_path) / "scripts" / "build.mjs", BUILD)
    calls = reader(tmp_path)

    unknown = calls.call('node "$PACK_DIR/scripts/build.mjs" nope', pack_of(tmp_path))
    bare = calls.call('node "$PACK_DIR/scripts/build.mjs"', pack_of(tmp_path))

    for doc in (unknown, bare):
        assert doc is not None
        assert (doc.function, doc.line, doc.doc, doc.starts) == (None, None, "", ())
        assert doc.header == "Runs the build queue."
    assert unknown is not None and unknown.command == "nope"
    assert bare is not None and bare.command is None


def test_a_script_run_with_no_command_takes_none_from_the_next_line(
    tmp_path: Path,
) -> None:
    write(pack_of(tmp_path) / "scripts" / "build.mjs", BUILD)

    doc = reader(tmp_path).call(
        'node "$PACK_DIR/scripts/build.mjs"\nstatus=$?\n', pack_of(tmp_path)
    )

    assert doc is not None
    assert (doc.command, doc.function) == (None, None)


def test_every_script_a_shell_runs_is_read_once(tmp_path: Path) -> None:
    pack = pack_of(tmp_path)
    write(pack / "scripts" / "build.mjs", BUILD)
    shell = (
        'node "$PACK_DIR/scripts/build.mjs" status\n'
        'node "$PACK_DIR/scripts/missing.mjs" go\n'
        'node "$PACK_DIR/scripts/build.mjs" run-all\n'
        'node "$PACK_DIR/scripts/build.mjs" status --again\n'
    )

    docs = reader(tmp_path).calls(shell, pack)

    # The missing script is left out, and status is read only once.
    assert [(doc.command, doc.function) for doc in docs] == [
        ("status", "status"),
        ("run-all", "runAll"),
    ]


def test_text_that_calls_no_readable_script_gives_nothing(tmp_path: Path) -> None:
    pack = pack_of(tmp_path)
    write(pack / "scripts" / "huge.mjs", "//" + "x" * _MAX_BYTES)
    (pack / "scripts" / "binary.mjs").write_bytes(b"\xff\xfe\x00")
    calls = reader(tmp_path)

    assert calls.call("echo hello", pack) is None
    assert calls.call('node "$PACK_DIR/scripts/missing.mjs" go', pack) is None
    assert calls.call('node "$PACK_DIR/scripts/huge.mjs" go', pack) is None
    assert calls.call('node "$PACK_DIR/scripts/binary.mjs" go', pack) is None


def test_an_imported_function_is_read_where_it_lives(tmp_path: Path) -> None:
    scripts = pack_of(tmp_path) / "scripts"
    write(
        scripts / "lib.mjs",
        "// Shared helpers.\n\n"
        "// Launches the child workflow.\n"
        "export function launch(args) {\n"
        '  return spawn(["workflow", "run", "child-flow"]);\n'
        "}\n",
    )
    write(
        scripts / "cli.mjs",
        "// The build command line.\n"
        'import { launch as go } from "./lib.mjs";\n\n' + runner({"start": "go"}),
    )

    doc = reader(tmp_path).call(
        'node "$PACK_DIR/scripts/cli.mjs" start', pack_of(tmp_path)
    )

    assert doc is not None
    # The import names launch "go"; the function is read by its own name.
    assert (doc.file, doc.function, doc.line) == ("dod/scripts/lib.mjs", "launch", 4)
    assert doc.header == "The build command line."
    assert doc.doc == "Launches the child workflow."
    assert doc.starts == ("child-flow",)


def test_an_import_that_lacks_the_function_shows_the_script(tmp_path: Path) -> None:
    scripts = pack_of(tmp_path) / "scripts"
    write(scripts / "lib.mjs", "export function other() {}\n")
    write(
        scripts / "cli.mjs",
        'import { gone } from "./lib.mjs";\n'
        'import { lost } from "./missing.mjs";\n\n'
        "function viaGone() {\n  gone();\n}\n"
        + runner({"a": "gone", "b": "lost", "c": "nowhere", "d": "viaGone"}),
    )
    calls = reader(tmp_path)

    for command in ("a", "b", "c"):
        doc = calls.call(
            f'node "$PACK_DIR/scripts/cli.mjs" {command}', pack_of(tmp_path)
        )
        assert doc is not None
        assert (doc.file, doc.line) == ("dod/scripts/cli.mjs", None)
    via = calls.call('node "$PACK_DIR/scripts/cli.mjs" d', pack_of(tmp_path))
    assert via is not None and (via.line, via.starts) == (4, ())


OUTSIDE = 'export function leak() {\n  run(["workflow", "run", "escaped"]);\n}\n'


def test_a_script_outside_the_workflows_folder_is_refused(tmp_path: Path) -> None:
    write(tmp_path / "outside.mjs", OUTSIDE + runner({"go": "leak"}))

    doc = reader(tmp_path).call(
        'node "$PACK_DIR/../../outside.mjs" go', pack_of(tmp_path)
    )

    assert doc is None


def test_an_import_outside_the_workflows_folder_is_refused(tmp_path: Path) -> None:
    write(tmp_path / "outside.mjs", OUTSIDE)
    write(
        pack_of(tmp_path) / "scripts" / "cli.mjs",
        'import { leak } from "../../../outside.mjs";\n\n'
        "function inner() {\n  leak();\n}\n" + runner({"go": "leak", "via": "inner"}),
    )
    calls = reader(tmp_path)

    direct = calls.call('node "$PACK_DIR/scripts/cli.mjs" go', pack_of(tmp_path))
    nested = calls.call('node "$PACK_DIR/scripts/cli.mjs" via', pack_of(tmp_path))

    assert direct is not None
    assert (direct.file, direct.line, direct.starts) == (
        "dod/scripts/cli.mjs",
        None,
        (),
    )
    assert nested is not None and nested.starts == ()


def test_another_packs_script_inside_the_workflows_folder_is_read(
    tmp_path: Path,
) -> None:
    # The boundary is the workflows folder, so a shared script is followed.
    write(
        tmp_path / "workflows" / ".shared" / "x.mjs", OUTSIDE + runner({"go": "leak"})
    )

    doc = reader(tmp_path).call(
        'node "$PACK_DIR/../.shared/x.mjs" go', pack_of(tmp_path)
    )

    assert doc is not None and doc.starts == ("escaped",)


def test_a_changed_script_is_read_again(tmp_path: Path) -> None:
    script = write(pack_of(tmp_path) / "s.mjs", OUTSIDE + runner({"go": "leak"}))
    calls = reader(tmp_path)
    first = calls.call('node "$PACK_DIR/s.mjs" go', pack_of(tmp_path))
    kept = calls.call('node "$PACK_DIR/s.mjs" go', pack_of(tmp_path))

    # A longer text, so the change shows even within one clock tick.
    changed = OUTSIDE.replace("escaped", "renamed-flow")
    script.write_text(changed + runner({"go": "leak"}), "utf-8")
    again = calls.call('node "$PACK_DIR/s.mjs" go', pack_of(tmp_path))

    assert first is not None and kept == first
    assert again is not None and again.starts == ("renamed-flow",)


ENTRY = """\
// Writes the original tree of a commit into a folder.
import { isEntry } from "./cli.mjs";

// Writes each blob and returns how many it wrote.
export function materialize(args) {
  return args;
}

if (isEntry(import.meta.url)) {
  materialize(process.argv);
}
"""

REVIEW = """\
// review's script nodes. collect reads the last day into digest.json.
import { runCli } from "./cli.mjs";

function collectCommand(args) {
  return args;
}

function plan(args) {
  return args;
}

runCli({
  commands: {
    collect: collectCommand,
    // Plans the batch and starts its first review.
    batch: (args) => {
      plan(args);
      return run(["workflow", "run", "pbi-review"]);
    },
  },
});
"""


def test_a_script_without_a_command_runs_what_its_entry_calls(
    tmp_path: Path,
) -> None:
    write(pack_of(tmp_path) / "original.mjs", ENTRY)

    doc = reader(tmp_path).call(
        'node "$PACK_DIR/original.mjs" --commit=abc', pack_of(tmp_path)
    )

    assert doc is not None
    assert (doc.command, doc.function, doc.line) == (None, "materialize", 5)
    assert doc.doc == "Writes each blob and returns how many it wrote."


def test_a_header_sentence_says_what_an_undocumented_command_does(
    tmp_path: Path,
) -> None:
    write(pack_of(tmp_path) / "review.mjs", REVIEW)

    doc = reader(tmp_path).call(
        'node "$PACK_DIR/review.mjs" collect', pack_of(tmp_path)
    )

    assert doc is not None
    assert (doc.function, doc.handler) == ("collectCommand", "")
    assert doc.doc == "collect reads the last day into digest.json."


def test_a_written_out_handler_is_shown_and_searched_for_starts(
    tmp_path: Path,
) -> None:
    write(pack_of(tmp_path) / "review.mjs", REVIEW)

    doc = reader(tmp_path).call('node "$PACK_DIR/review.mjs" batch', pack_of(tmp_path))

    assert doc is not None
    assert doc.function == "plan"
    assert doc.doc == "Plans the batch and starts its first review."
    assert doc.handler.startswith("batch: (args) => {")
    assert doc.starts == ("pbi-review",)
