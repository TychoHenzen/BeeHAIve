"""How a script's text leads each command to the function that runs it. Each
script below copies the shape of one script in the dod-guard pack."""

from __future__ import annotations

from beehaiive.workflows.commandtable import Handler
from beehaiive.workflows.scriptmodule import read_module

# The shapes of the shared build scripts: a shorthand entry, a quoted key that
# wraps one call, and a bare function name.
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

# skill-migrate's migrate.mjs: the table is a named object the runCli call
# wraps.
NAMED = """\
import { runCli } from "./cli.mjs";
import { verbatim } from "./form.mjs";

const COMMANDS = {
  verbatim: (args) => verbatim(args),
  options: (args) => JSON.stringify(options(args)),
};

function options(args) {
  return args;
}

runCli({
  url: import.meta.url,
  commands: Object.fromEntries(
    Object.entries(COMMANDS).map(([name, command]) => [name, gated(command)]),
  ),
});
"""

# worktree-cleanup's cleanup.mjs: handlers written out over several lines,
# one with a comment above it, and a method entry.
INLINE = """\
import { runCli } from "./cli.mjs";

function cleanup(options) {
  return options;
}

runCli({
  commands: {
    run: (args) => {
      const report = cleanup({ days: Number(args.days) });
      return { out: JSON.stringify(report), code: 0 };
    },
    // Says whether one worktree could go, and touches nothing.
    check: (args) => {
      if (!args.path) throw new Error("check needs --path");
      return JSON.stringify({ ok: true });
    },
    report(args) {
      return String(cleanup(args));
    },
  },
});
"""

# doc-reconcile's reconcile.mjs: the handler wraps its call in String().
WRAPPED = """\
import { runCli } from "./cli.mjs";
import { prep } from "./judging.mjs";

function camelKeys(args) {
  return args;
}

runCli({
  commands: {
    prep: (args) => String(prep(camelKeys(args))),
  },
});
"""

# blind-rewrite's original.mjs: no table, so the code that runs when the
# script is started names the function.
ENTRY = """\
// Writes the original tree of a commit into a folder.
import { isEntry, parseArgs } from "./cli.mjs";

// Writes each blob and returns how many it wrote.
export function materialize({ commit, target }) {
  return [commit, target].length;
}

if (isEntry(import.meta.url)) {
  try {
    const written = materialize(parseArgs(process.argv.slice(2)));
    process.stdout.write(`${written}\\n`);
  } catch (error) {
    process.exit(2);
  }
}
"""


def test_a_module_reads_its_functions_imports_and_table() -> None:
    module = read_module(BUILD)

    assert module.header == "Runs the build queue."
    assert module.imports == {"runCli": ("./cli.mjs", "runCli")}
    assert module.commands == {
        "status": Handler("status", "", ""),
        "run-all": Handler("runAll", "", ""),
        "again": Handler("runAll", "", ""),
    }
    assert module.entry is None
    status = module.functions["status"]
    assert (status.line, status.doc) == (5, "Shows what is queued.")
    assert status.code == "export function status(args) {\n  return args;\n}"


def test_a_table_kept_in_a_named_object_is_read() -> None:
    module = read_module(NAMED)

    assert module.commands == {
        "verbatim": Handler("verbatim", "", ""),
        "options": Handler("options", "", ""),
    }


def test_a_handler_written_out_keeps_its_lines_and_comment() -> None:
    module = read_module(INLINE)

    run = module.commands["run"]
    assert run.target == "cleanup"
    assert run.doc == ""
    assert run.code.splitlines()[0] == "run: (args) => {"
    assert run.code.splitlines()[-1] == "},"
    assert "const report = cleanup(" in run.code
    check = module.commands["check"]
    assert check.doc == "Says whether one worktree could go, and touches nothing."
    # It calls nothing the script declares or imports.
    assert check.target is None
    assert module.commands["report"].target == "cleanup"
    assert module.commands["report"].code.startswith("report(args) {")


def test_a_handler_skips_calls_to_names_the_script_does_not_have() -> None:
    module = read_module(WRAPPED)

    assert module.commands["prep"] == Handler("prep", "", "")


def test_a_script_without_a_table_runs_what_its_entry_calls() -> None:
    module = read_module(ENTRY)

    assert module.commands == {}
    # isEntry() only asks whether the script was started.
    assert module.entry == "materialize"


def test_a_script_with_a_runcli_call_has_no_entry() -> None:
    assert read_module(INLINE).entry is None


def test_a_script_with_no_table_and_no_calls_has_neither() -> None:
    module = read_module("// Only a comment.\nexport const LIMIT = 3;\n")

    assert (module.commands, module.entry) == ({}, None)


def test_a_table_that_names_no_object_reads_as_empty() -> None:
    text = "runCli({\n  commands: makeCommands(),\n});\n"

    assert read_module(text).commands == {}


def test_a_shorthand_table_reads_the_object_named_commands() -> None:
    text = (
        "const settings = { commands: { other } };\n"
        "const commands = {\n"
        "  verbatim: (args) => verbatim(args),\n"
        "};\n"
        "function verbatim(args) {\n"
        "  return args;\n"
        "}\n"
        "runCli({ url: import.meta.url, commands });\n"
    )

    # The `commands:` key in settings is no table: only runCli's own is.
    assert read_module(text).commands == {"verbatim": Handler("verbatim", "", "")}


def test_a_table_outside_runcli_or_in_a_variable_is_not_read() -> None:
    outside = "const t = {\n  commands: {\n    go,\n  },\n};\n"
    held = "const options = { commands: { go } };\nrunCli(options);\n"
    bare = "runCli({ url: import.meta.url });\n"

    for text in (outside, held, bare):
        assert read_module(text).commands == {}


def test_a_header_sentence_can_say_what_a_command_does() -> None:
    header = (
        "// review's script nodes. collect reads the last day into digest.json.\n"
        "// apply checks each action.\n"
        "//\n"
        "//   prep    --dir=<artifacts>     queue the pairs\n"
    )
    module = read_module(header + "export function collect() {}\n")

    assert module.command_doc("collect") == (
        "collect reads the last day into digest.json."
    )
    assert module.command_doc("apply") == "apply checks each action."
    # A usage line is no sentence about the command.
    assert module.command_doc("prep") == ""
    assert module.command_doc("missing") == ""
