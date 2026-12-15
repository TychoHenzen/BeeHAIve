# BeeHAIve contributor workflow

## Delivery workflow

- Ideas enter the linked GitHub Project through `/add-backlog-idea` as Backlog issues.
- `/refine-backlog-item` researches an issue and moves the refined PBI to Todo.
- `/next-ticket` implements one issue branch and pushes it.
- `/submit-draft-pr` creates or updates the draft pull request.
- Review needs no approval from the user. The reviewer posts its findings, the agent then makes one fix pass on the findings that hold up, and `/complete-pr` merges the pull request once the required checks pass. The cap on how many findings a review posts still applies.
- `/complete-pr` alone owns making a pull request ready, merging it, confirming the linked issue, and deleting the branch.

## Transcript data

- Claude Code transcripts are an internal, undocumented format. Read every field through the `beehaiive/records.py` helpers so an unexpected shape yields "unknown", never an exception.
- The sessions page is read-only: BeeHAIve never writes to transcripts, git, or GitHub, and it never runs `git` or `gh` while a request holds the index lock.

## Archon

- The console acts on Archon in several ways. It starts, answers, cancels and resumes runs. It writes binding files under Archon's `triggers/` folder. It installs, enables, disables and removes Windows scheduled tasks named `Archon-<binding>`. When a binding is disabled, unscheduled or deleted, it also withdraws that binding's queued start requests with `archon trigger withdraw`. To undo a pause of all triggers, the console writes one file of its own, `%LOCALAPPDATA%\BeeHAIve\trigger-pause.json`, which lists the tasks the pause turned off. Apart from what the Config page, the Workflows page's editor and its Ask Claude panel write (all described below), the console writes nothing else. To tell a running run from one whose process is gone, it lists `archon*` processes with `tasklist.exe` and a fixed argument list.
- The Workflows page reads workflow YAML files, command files and script files under Archon's home as text, and it never runs a script. Its Check with Archon button runs `archon validate workflows <name> --json`, one check at a time, and that command only reads.
- The Workflows page's editor writes one kind of file: the workflow YAML file it opened, and only through `beehaiive/configfiles/store.py` with the hash it loaded, after Archon accepts the draft. To check a draft, it copies the workflow's pack into a temporary folder, writes the draft there and runs `archon validate workflows <file name> --workflow-source <copy>`. Archon names a workflow under `--workflow-source` by its file name, while its live loader uses the YAML `name`, so the two checks pass different names.
- The editor's Ask Claude panel runs Claude Code through `Proposer` in `beehaiive/workflows/proposer.py`, with a fixed argument list (`-p --restricted --strict-mcp-config --tools Read,Edit,Write,Glob,Grep --permission-mode acceptEdits --settings <~/.claude/settings.json>`) and the person's instruction on stdin, never in the arguments. Restricted mode removes shell and web tools and keeps the file tools inside the working folder, and `--settings` brings back the user's hooks, the pace gate among them. Claude works in a copy of the workflow's pack at `%LOCALAPPDATA%\BeeHAIve\workflow-proposal`, which BeeHAIve deletes when the proposal ends, so Claude never writes Archon's home. Claude Code writes that session's own transcript as any session does. One proposal runs at a time. A proposal reaches the workflow's file only when you take it into the editor and save, so the save goes through the editor's PUT and `store.py` like any other. Tests use `FakeClaude` from `tests/archon_fakes.py`, so no test runs the real `claude`.
- `/archon/api/*` forwards Archon's own API unchanged. Put anything Archon's API lacks in the `beehaiive/routes/archon_tools/` package, with one module for each Triggers, Pipeline or Workflows concern.
- Run the Archon CLI only through `ArchonCli` with a fixed argument list, never a shell string. The Pipeline page runs archon-home's `ledger.mjs` the same way, through `PipelineReader`, and only for a repository a pbi trigger binding names. `ledger.mjs` only reads. Check every value that comes from the browser (names, ids) against a pattern before it becomes a path or an argument, and refuse one that could read as an option.
- The Burn-up page takes its repositories from `archon project list` and reads their issues with `gh api` over REST, through `beehaiive/burnup.py` with a fixed argument list. It only reads.
- `beehaiive/guard.py` refuses any request whose Host is not this machine, any foreign Origin, and any non-GET request without `X-BeeHAIve: 1`. Keep that header in step with `web/console/api.js`, and test with `TestClient(app, base_url="http://127.0.0.1")`.
- Tests never touch the real Archon install: build the app with `tests/archon_fakes.py`.

## Config page

- The Config page writes Claude Code's and Archon's configuration files. It writes nothing else, with one exception: its plugin switch changes only `enabledPlugins` in `~/.claude/settings.json`.
- The browser names a file by source id and relative path, never an absolute path. Which files a source shows, and which it may save or delete, is the rule list in `beehaiive/configfiles/sources.py`. Widen that list deliberately; never accept a path no rule allows.
- Every save and delete goes through `beehaiive/configfiles/store.py`. It checks the hash the editor loaded and answers 409 on a mismatch. It keeps line endings, the BOM and the file's permissions, and swaps the file in atomically.
- Plugin files, synced skills, synced plugins, Archon's `.env` and `~/.claude.json` stay read-only. Credentials are never listed. MCP listings show a server's program or host and its env and header names, never their values, its arguments or a URL's path.
- The Hooks tab reads one registry value, `Settings` under `HKCU\SOFTWARE\Policies\ClaudeCode`, through `beehaiive/configfiles/policy.py`, so a hook that Windows policy registers shows where its script runs. It only reads, and tests pass a fake reader.
- A file whose path leads outside its source through a link is refused, even when a tab always lists it; the tab shows it as not opened instead of failing.
- Tests build the app with `tests/archon_fakes.py`, which points the Claude folder at `tmp_path`. `tests/config_fixture.py` lays out a sample home.

## Pace monitor

- The console's side bar shows how the weekly pace gate holds Claude Code sessions right now. The gate is the `pace_gate.py` hook in Claude Code's folder. `GET /api/pace` only reads, so it writes nothing and never switches the gate off.
- The gate's policy, meaning the even pace, the cap and how long each model is held, lives only in the hook. BeeHAIve runs `pace_gate.py --status --json` through `GateReader` with a fixed argument list, and passes on only the fields it has checked. Never repeat the policy in BeeHAIve, because the hook keeps changing it.
- `beehaiive/pace/holds.py` works out the slowdown from the hook's log, `hook-state/pace-gate.log`. The slowdown is the time held divided by the time held plus the time worked between holds, over the last half hour.
- Tests build the app with `tests/archon_fakes.py`, whose `pace_runner` stands in for the hook, so no test runs the real one.

## Type checking

- `uv run pyright` checks both `beehaiive/` and `tests/` under strict mode; `reportPrivateUsage` is off only for `tests/` (see `pyproject.toml`). Do not add `type: ignore` to silence it.
