# BeeHAIve

<p align="center">
  <img src="docs/assets/beehaive-logo.png" alt="BeeHAIve logo" width="360">
</p>

BeeHAIve is a local console for the agent work on this machine. It has two
pages:

- **The Archon console** (`/`) shows and drives the runs of a local
  [Archon](https://archon.diy) install: every run, what each one is waiting
  on, launching a workflow, and the trigger bindings and schedules that
  Archon's own web UI does not expose. Its Config page shows and edits Claude
  Code's and Archon's configuration.
- **Claude Code sessions** (`/sessions`) is a read-only view of the Claude
  Code sessions you run from the desktop app or the CLI.

Both pages share one side bar that lists every page, and it folds into a top
bar on a narrow screen. Colors mean the same thing everywhere: blue marks a
run that is running, green a run that did its work with a model, slate a run
that did something with scripts alone, gray a run that found nothing to do,
orange a run that waits on you or hit a network error that the next run will
retry, and red a run that failed or is stuck. Every status also shows its
name as a word, and the console's status pills add a symbol as well, so
someone who cannot tell the colors apart can still read the status.
The pages follow the system's light or dark theme.

## The Archon console

It covers what Archon's own console does for runs, plus what Archon offers only
on the command line:

- **Overview**: the page the console opens on, which shows the last 24 hours
  of runs across every project. Five tiles count the runs that did work, ran
  only scripts, found nothing to do or failed, and add up what they cost. A
  run did work when it called a model, which its recorded cost shows. A run
  that did something without one, such as a queue that started a worker or a
  cleanup that removed worktrees, counts as script only. Archon records a cost
  for only some runs, so the spend says how many runs it covers, and a run
  with no cost recorded never counts as $0. A swimlane gives each project a
  lane with a mark at the time each run started. A run that did work is a
  solid block, a script-only run a half-height bar, a failed run a diamond, and a run that is still going, paused
  or was cancelled is a hollow block. Checks that found nothing to do are
  faint ticks along the lane's floor. When you point at a mark, a tooltip says
  what the run did and how long it ran, and clicking the mark opens the run.
  The marks do not stretch over a run's duration, because an ask can wait
  hours for its answer and a
  busy project can have more than a dozen runs open at once. Spend is ranked
  by project and by workflow. The failure causes are split into those a retry
  would likely fix, such as GitHub or the model API being unreachable or a
  rate limit, and those that need a look. A cancelled run is counted but
  names no cause there. The page reads the day again at least once a minute,
  and as often as every 30 seconds while Archon reports activity.
- **Runs**: every run across every project, filtered by status, project and
  text, updated live from Archon's event stream. Archon marks a queue check
  that found nothing as "completed", just as it does a run that moved an
  issue, so BeeHAIve labels each finished run with what it actually did. A run
  that did work says what it did and links its issue. A run that found nothing
  says "nothing to do", and so does a queue check that found an earlier run of
  the same queue still going, because it started nothing. A failed run gives the cause and the node it failed in,
  and says so when GitHub's rate limit or the network was to blame. The cause
  comes from the first node that failed on its own account, not from the
  failures that followed. When that node's output gives no message, for
  example because Archon kept only its tail, the run says which exit code the
  command ended with. A run that did work and then stopped to wait for your
  answer says "did work, held", or "script only, held" when it called no
  model. BeeHAIve folds consecutive idle checks into one
  line, which you can open to see them. It reads all of this from each run's
  terminal record and failure events, and keeps it once a run has ended, so it
  reads each run only once. Each row also shows how long the run took and what
  it cost.
- **Run detail**: the page opens with what the run did: the same outcome the
  runs list shows, and the steps a pbi queue reported as a numbered list, with
  long reports folded to three lines until you open them. Below that the run is
  drawn as a flowchart. Each step is a card that says how long it took, what
  it cost and how many turns its agent used, and an arrow joins each step to
  the step it waited on. A branch the run did not take sits beside the step
  that decided it, labelled with its condition. A loop's card opens its rounds
  below the chart, one flowchart per round, starting on the round that is
  running, failed or did the work. An agent step links to the flow of its
  Claude Code session. The arrows come from the workflow's definition as the
  project has it today, because Archon's API does not serve the copy the run
  used, so a step that a newer definition dropped just follows the step before
  it. Below the flowchart come the activity, artifacts, events and the run's
  details, and Cancel, Abandon or Resume. The raw result and Archon's full
  error stay on the page, folded away. A paused run shows its question with
  the answer form or the gate's decisions.
- **Session flow**: one Claude Code session, or one subagent in it, drawn as a
  flowchart. Steps of one sort in a row share a card: the files the session
  read, the files it changed, the commands it ran with what each was for, and
  its calls to each MCP server. Each subagent gets a card that opens the
  subagent's own flow. Subagents that ran at the same time sit side by side,
  and more than three of them share one card that links each. A session you
  prompted more than once shows one turn at a time. This page opens a session
  of any age by its id, while the Sessions page lists only recent ones.
- **Attention**: every run paused on a person, the same queue as
  `archon workflow attention --all`, answerable in place.
- **Pipeline**: for each repository a pbi queue binding serves, where every
  open issue stands: worked by a live run, waiting in a queue, waiting on your
  answer, or stuck, with the reason it is stuck. It also says whether each
  queue's trigger can start a run. It calls a run stalled when its current
  step has logged nothing for half an hour, when that step has been running
  for three hours, or when the run has gone three hours without a commit. It
  also lists pull requests that no issue owns. It runs `ledger.mjs` from
  archon-home's pbi workflows, which reads GitHub and takes about a minute, so
  the page keeps a reading for five minutes and reads again on Read again.
- **Burn-up**: issues closed over time against issues opened, for every
  GitHub repository Archon has as a project, combined and one by one. BeeHAIve
  reads them from GitHub with `gh` when you open the page, keeps the answer
  for five minutes, and the open page reads again that often.
- **Workflows**: every workflow in Archon's home, and every one Archon bundles,
  drawn as a map of its nodes. Each node's card says what the node does: the
  function a script node runs, with the comment above that function, the
  command file an agent follows, or the workflow an include runs. When you
  click a node, a side panel says why the node is there, taken from the
  comment above it in the YAML, when it runs, which outputs, inputs and files
  it reads, which nodes read what it gives, and which workflows it starts as
  runs of their own. An include or a started workflow links to that
  workflow's map, so you can follow one workflow into the next. The Check
  with Archon button runs `archon validate workflows <name>` and marks each
  issue on the node it is about. The page reads the YAML, command and script
  files as text and never runs a script. A workflow Archon bundles has no
  file in Archon's home, so its map comes from Archon's API and has no
  comments. The Edit button opens the workflow's file as text below the map.
  When you pause typing, the map is drawn again from your draft, and a list
  under the text shows what changed against the file on disk. Picking a node
  and choosing Select its lines in the editor jumps to that node's lines.
  While a draft is open, Check with Archon checks the draft in a throwaway
  copy of its pack. Save writes the draft over the file only when Archon
  loads it with no error and nobody changed the file since you opened it. A
  draft that renames the workflow is refused while another workflow includes
  it or a trigger binding starts it by its old name.
  The save goes straight into Archon's live home, so it takes effect on the
  next run and is not committed. Under the text, Ask Claude takes a plain
  request such as "add a node that posts a summary comment". Claude Code edits
  a copy of your text in a throwaway copy of the pack, with only file tools
  and your own hooks, and Archon checks the result. You then read Claude's
  explanation, Archon's verdict and the lines Claude changed, and you either
  use the proposal as your draft or throw it away. Nothing is saved until you
  save the draft yourself.
- **Launch**: you pick a project and a workflow, fill in the workflow's
  declared inputs, and start it.
- **Projects**: the projects Archon knows, with links to launch or schedule.
- **Triggers**: the binding files in `~/.archon/triggers/` that
  `archon trigger fire` reads, a form that writes a new one (with presets for
  the SDLC pack's build queue, merge queue, discoveries and worktree cleanup),
  Fire now, the recent trigger receipts, and on Windows a Task Scheduler task
  per binding that fires it on its interval. Archon installs schedules itself
  only on macOS. Bindings are grouped by the project folder they run in.
  Enable all and Disable all switch a project's tasks, or every project's, in
  one go: disable keeps a task and its interval but stops it firing, and
  enable resumes it or creates a missing one. BeeHAIve starts a new task at
  the time furthest from every other `Archon-` task's start times, paused
  ones included, so tasks scheduled together do not all fire at once. It also
  starts daily and six-hourly tasks hours apart from each other, rather than
  only keeping them clear of the half-hourly tasks. A task that
  is reinstalled on the same interval keeps its start times. A task that is
  enabled again keeps them too, because Task Scheduler skips the starts it
  missed while the task was disabled and carries on at its old times. The form's fields are choices
  wherever Archon or the other bindings already know the answer: the project
  sets the folder, the folder lists its workflows, the workflow declares its
  inputs, and the resource is a new one or one another binding claims. Each
  binding card says how its last fire went, read from its receipt, and marks
  the binding stuck when Archon refused the fire, because
  `archon trigger list` says "matched" whether or not Archon refused it.
  Archon fixes a resource's capacity the first time the resource is used, so
  BeeHAIve refuses a save that declares a different capacity. A save that
  BeeHAIve cannot check against Archon goes ahead with a warning.
  Disable, Unschedule and Delete also withdraw any starts Archon still has
  queued for the binding, so no later fire admits them. When you use any of
  these, the binding card also lists the runs Archon already started, each
  with a button to cancel it.
- **Restart safely**, on the Triggers page: before you restart the machine,
  Archon or BeeHAIve, pause the triggers. That disables every `Archon-` task
  that is on, so nothing new starts, while runs already going keep going.
  Unlike Disable, a pause does not withdraw the starts Archon has queued.
  BeeHAIve writes down which tasks the pause turned off, in
  `%LOCALAPPDATA%\BeeHAIve\trigger-pause.json`, and Resume turns on only
  those: a binding you had disabled yourself stays off, and so does one you
  disable during the pause. While paused, enabling, scheduling and firing a
  binding wait for Resume. If that file cannot be read, triggers still count
  as paused, and Pause and Resume refuse and leave it as it is: repair it, or
  delete it and turn the bindings back on yourself. The panel lists the runs
  still going and says when a restart is safe. A run whose archon process is
  gone still holds its binding's resource, so every later fire of that binding
  is skipped; the panel marks it interrupted and offers to cancel it. Every
  page says when triggers are paused, until you resume them.
- **Config**: Claude Code's and Archon's configuration, one tab per kind. See
  [The Config page](#the-config-page).

Chat, the workflow builder, settings, metrics and adding projects are still in
Archon's own console. The side bar links to it.

The side bar's pace monitor shows how the weekly pace gate holds Claude Code
sessions now. The gate is the `pace_gate.py` hook in Claude Code's folder: after
each tool batch it holds a session while weekly usage runs ahead of an even
curve. The card shows weekly usage against even pace and the cap, the hold per
batch, and how much the holds of the last half hour slowed work. That slowdown
is the time sessions spent held, divided by that time plus the time they worked
between holds. Its details add the hold for each model, the weekly reset and the
age of the usage feed. The card stays hidden when no gate is installed.

How it talks to Archon:

- `/archon/api/*` is passed through to Archon's server unchanged, event
  streams included, so the page needs only one origin.
- `/api/archon/*` is what BeeHAIve adds. Each route runs the Archon CLI,
  archon-home's `ledger.mjs`, Task Scheduler's PowerShell cmdlets or
  `tasklist.exe` with a fixed argument list, reads and writes binding files,
  or reads workflow files. A name from the browser is checked before it
  becomes a file name or an argument.
- `/api/config/*` lists, reads, saves and deletes configuration files for the
  Config page.
- `/api/pace` runs `pace_gate.py --status --json` and reads the gate's log of
  holds for the pace monitor. It writes nothing.
- Every request must name this machine in its Host header, and a request that
  changes something must carry the `X-BeeHAIve` header. Another website
  therefore cannot use your browser to start, answer or cancel a run.

Archon's server listens on all interfaces with no sign-in by default. BeeHAIve
does not change that. Set Archon's own bind address if other machines can
reach yours.

A page is a module in `beehaiive/web/console/views/` listed in
`console/main.js`. It exports `{ id, title, nav, match, mount }`; `mount` gets
the API client and the live feed, and returns a cleanup function. Rules that
need no DOM go in `console/model.js`, or in a module beside it such as
`console/binding-groups.js`, and `node --test` covers them. A page in the side
bar needs an icon under its id in `web/theme.css`, and a link in
`web/sessions.html`, whose side bar is static HTML. `web/theme.css` holds the
colors, type and side bar that both pages share.

## The Config page

The Config page (`/#/config`) shows Claude Code's and Archon's configuration
and edits it in place. It has one tab per kind:

- **Instructions**: your `CLAUDE.md` and `rules/`, and each project's
  `CLAUDE.md`, `CLAUDE.local.md`, `AGENTS.md` and `.claude/rules/`.
- **Memory**: each project's memory folder, newest first. A memory missing
  from `MEMORY.md`, and a `MEMORY.md` link to a file that is gone, are flagged.
- **Skills**, **Agents and commands**: yours, each project's, and those of
  every enabled plugin. A skill turned off in `skillOverrides` is marked off.
- **Hooks**: every hook in effect, from your settings, each project's settings
  and each enabled plugin, plus the scripts in `~/.claude/hooks/`. Picking a
  hook opens the file that declares it with the command selected.
- **Plugins**: installed plugins, with a switch that turns one on or off.
- **MCP servers**: the servers in `~/.claude.json`, each project's
  `.mcp.json`, and each enabled plugin. The list shows each server's program
  or host and the names of its env and header settings. It never shows their
  values, a server's arguments or a URL's path, any of which can hold a token.
- **Settings**: your and each project's `settings.json`.
- **Archon**: `config.yaml`, `.env` with every value hidden, and the workflows.

The projects are the folders listed in `~/.claude.json` that still exist,
leaving out session worktrees.

Rules about saving:

- A save names the version it started from. If the file changed on disk since
  then, BeeHAIve refuses the save and offers to keep your text or load the
  disk version.
- JSON and YAML must parse before they are written.
- A save keeps the file's line endings, byte-order mark and permissions, so a
  hook script stays executable, and replaces the file in one step.
- Unsaved edits survive switching tabs and pages, and the browser warns before
  you close the page with unsaved edits.

What the page will not change:

- Plugin files: a plugin update would overwrite the change, so change the
  plugin's source and publish it.
- Skills synced from claude.ai.
- Archon's `.env`.
- `~/.claude.json`, which Claude Code rewrites constantly.
- Credentials: these are never listed.
- A file that is a link to a place outside its folder, such as a `CLAUDE.md`
  kept in a dotfiles repository. The tab lists it but does not open it.

Saving an Archon workflow changes the live install at once. The change is not
committed, and it skips archon-home's worktree and pull request flow.

## Claude Code sessions

The left column lists the sessions that are working now, each with the request
or stage it is on, how long that has run, and one line per live subagent saying
what it is doing. Below them is a short list of recent sessions.

Selecting a session shows what it did at the level you would describe it, not
tool call by tool call:

- A session that runs dod-guard's `/goal-sdlc` is shown as one row per issue,
  with one chip per stage run (refine, next-ticket, draft PR, review, fix
  review, complete). Each chip shows how long the stage took and whether it
  finished, stopped, went quiet or failed. The session links to its GitHub
  repository, its open GitHub Projects and the pull requests it touched.
- Any other session is shown as its turns: what you asked, how long Claude
  worked on it, the first sentence of its answer, and the subagents it started.
- "Needs attention" lists only what a person has to act on: a stage that
  stopped, failed or went quiet and that no later stage for the same issue
  took over. Hook blocks, tool errors Claude recovered from and API retries
  are only counted.

Clicking a stage or subagent opens its result, its stop reason, its own
subagents and, folded away, every tool call it made. The session and each
subagent also link to their flowchart on the console's Session flow page.

This page never starts, stops or steers a Claude Code session, and never
writes to git or GitHub. It only reads what Claude Code writes to disk.

## Setup

Use Python 3.13 and `uv`. A local Archon install is needed for the console;
without one its pages say Archon did not answer. The GitHub CLI (`gh`), signed
in, is optional. For a goal-sdlc session it reads, over the REST API every five
minutes, which issues and pull requests are still open and which of the
owner's open Projects is named after the repository.

```powershell
git clone https://github.com/TychoHenzen/BeeHAIve.git
Set-Location BeeHAIve
uv sync
.\start_dashboard.bat
```

Open `http://127.0.0.1:8000/`. `uv run python -m beehaiive` starts the same
server without the launcher. The launcher refuses a port that is already in
use. It runs the server in the foreground as its own child, so stopping the
launcher (Ctrl+C, closing its window, or Stop in an IDE) stops the server too.
Archon's runs carry on, because Archon's own server and its scheduled tasks
run them, not BeeHAIve.

Every setting is optional. Put any of them in `.env` (see `.env.example`) or in
the environment, which wins over `.env`:

- `BEEHAIIVE_CLAUDE_PROJECTS`: the transcript folder, by default
  `~/.claude/projects`.
- `BEEHAIIVE_LOOKBACK_HOURS`: how far back to show sessions, by default 24.
- `BEEHAIIVE_PORT`: by default 8000.
- `BEEHAIIVE_ARCHON_HOME`: Archon's home folder. By default `ARCHON_HOME`,
  then `~/.archon`.
- `BEEHAIIVE_ARCHON_URL`: Archon's server. By default
  `http://127.0.0.1:<port>`, with the port from `server.json` in Archon's
  home, or 3090.
- `BEEHAIIVE_ARCHON_BIN`: the `archon` program. By default the `binary` named
  in `install.json` in Archon's home.
- `BEEHAIIVE_CLAUDE_HOME`: the Claude Code folder the Config page shows. By
  default `CLAUDE_CONFIG_DIR`, then `~/.claude`. With either set, the state
  file is `.claude.json` inside that folder, otherwise `~/.claude.json`.

Scheduled tasks run `archon` with its default home, so keep the default home
if you schedule bindings; the Triggers page warns when it is not.

## How the sessions page works

Claude Code writes each session to
`~/.claude/projects/<project>/<session-id>.jsonl`, and each subagent to a
`subagents/agent-<id>.jsonl` file beside it with a `.meta.json` file that
names the tool call that launched it. A background thread reads only the bytes
added since its last pass, every two seconds, and skips record types the
dashboard does not use. The first pass over a day of heavy use takes some
seconds; the page says so while it runs. A session that went quiet before
`BEEHAIIVE_LOOKBACK_HOURS` is read only when someone opens it by its id, which
is how an old run's agent step still opens its flow, and BeeHAIve keeps the
last eight it opened this way.

A thread counts as working when it wrote something in the last two minutes,
when a tool call it started less than fifteen minutes ago has not returned, or
when one of its subagents is working. A subagent that stopped without its
launch call returning is shown as stalled ("went quiet"). A stage counts as
stopped when its last message gives a "Stop reason".

The transcript format is internal to Claude Code and undocumented. Every field
is read defensively, so a format change shows up as missing detail or as a
count of records that could not be read, not as a crash. Codex sessions are
not read.

## Local gate

```powershell
uv run ruff format --check .
uv run ruff check .
uv run pyright
uv run pytest -q --cov=beehaiive --cov-report=term-missing --cov-fail-under=90
node --test tests/*.test.mjs
uv run pip-audit --progress-spinner off
```
