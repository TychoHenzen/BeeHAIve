"""The workflows a script's function starts, found through what it calls."""

from __future__ import annotations

from pathlib import Path

from beehaiive.workflows.scripts import _DEPTH, ScriptDoc, ScriptReader, started_in

DEPS_SCRIPT = """\
import { kick } from "./lib.mjs";

// Starts the build through its dependencies.
export async function main(args, deps = DEPS) {
  await deps.launch(args);
}

const DEPS = { launch, record };
// Launches the build.
async function launch(args) {
  await run(["workflow", "run", "pbi-build"]);
}

function record() {
  return "archon workflow run pbi-merge";
}

export function begin() {
  kick();
}
"""


def runner(commands: dict[str, str]) -> str:
    """A runCli table that hands each command to the named function."""
    rows = "".join(f"    {name}: {target},\n" for name, target in commands.items())
    return f"runCli({{\n  commands: {{\n{rows}  }},\n}});\n"


def script(tmp_path: Path, name: str, text: str) -> None:
    path = tmp_path / "workflows" / "dod" / "scripts" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, "utf-8")


def run(tmp_path: Path, name: str, command: str) -> ScriptDoc | None:
    pack = tmp_path / "workflows" / "dod"
    shell = f'node "$PACK_DIR/scripts/{name}" {command}'
    return ScriptReader(tmp_path / "workflows").call(shell, pack)


def test_the_workflows_a_function_starts_are_found_through_names(
    tmp_path: Path,
) -> None:
    script(
        tmp_path,
        "lib.mjs",
        "export function kick() {\n\n  go('workflow', 'run', 'kicked');\n}\n",
    )
    script(
        tmp_path, "deps.mjs", DEPS_SCRIPT + runner({"main": "main", "begin": "begin"})
    )

    main = run(tmp_path, "deps.mjs", "main")
    begin = run(tmp_path, "deps.mjs", "begin")

    # main names DEPS, whose object names launch and record.
    assert main is not None and main.starts == ("pbi-build", "pbi-merge")
    # begin calls kick, which another module declares.
    assert begin is not None and begin.starts == ("kicked",)


def chain(length: int) -> str:
    """step0 calls step1 and so on; step_n starts the workflow "start-n"."""
    lines: list[str] = []
    for at in range(length):
        call = f"  step{at + 1}();\n" if at + 1 < length else ""
        lines.append(
            f"function step{at}() {{\n"
            f"  run(['workflow', 'run', 'start-{at}']);\n{call}}}\n"
        )
    return "".join(lines) + runner({"go": "step0"})


def test_the_search_for_started_workflows_stops_at_its_depth(tmp_path: Path) -> None:
    script(tmp_path, "chain.mjs", chain(_DEPTH + 3))

    doc = run(tmp_path, "chain.mjs", "go")

    # The entry function and the _DEPTH calls below it are searched.
    assert doc is not None
    assert doc.starts == tuple(sorted(f"start-{at}" for at in range(_DEPTH + 1)))


def test_a_function_reached_first_too_deep_is_searched_again(tmp_path: Path) -> None:
    # main reaches helper through a long chain and directly. However the
    # names are ordered, helper's callee is within reach of the direct call.
    lines = ["function main() {\n  a(); helper();\n}\n"]
    path = ["a", "b", "c", "d", "helper"]
    lines += [
        f"function {n}() {{\n  {m}();\n}}\n"
        for n, m in zip(path, path[1:], strict=False)
    ]
    lines.append("function helper() {\n  starter();\n}\n")
    lines.append("function starter() {\n  run(['workflow', 'run', 'deep']);\n}\n")
    script(tmp_path, "both.mjs", "".join(lines) + runner({"go": "main"}))

    doc = run(tmp_path, "both.mjs", "go")

    assert doc is not None and doc.starts == ("deep",)


def test_functions_that_call_each_other_are_searched_once(tmp_path: Path) -> None:
    text = (
        "function ping() {\n  pong();\n}\n"
        "function pong() {\n  ping();\n  run(['workflow', 'run', 'rally']);\n}\n"
    )
    script(tmp_path, "cycle.mjs", text + runner({"go": "ping"}))

    doc = run(tmp_path, "cycle.mjs", "go")

    assert doc is not None and doc.starts == ("rally",)


def test_started_in_finds_runs_in_code_and_shell() -> None:
    text = 'archon workflow run "pbi-a" && x(["workflow", "run", "pbi-b"])'

    assert started_in(text) == {"pbi-a", "pbi-b"}
    assert started_in("archon workflow list") == set()
