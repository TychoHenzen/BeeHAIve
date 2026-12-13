# SkillOpt on real development messages: results

Date: 2026-11-25. Private data (transcript excerpts) stays in the ignored
`data/`, `data_split/`, `runs/` and `out/` folders.

## Question

Can SkillOpt find a version of /dod-guard:blind-rewrite whose rewrite of a
gate-rejected end-of-turn message passes the owner's readability gate while
keeping the owner-needed information?

Target set before the run: gate pass at least 79 percent of reads and owner
points kept above 76 percent, which is what the session's own fixed messages
(the "accepted" arm) reach.

## Held-out test: 12 picked drafts

| Version | Gate pass | Owner points kept |
|---|---|---|
| Rejected drafts | 21% | 1.00 |
| Current skill, harness brief "every owner point REQUIRED" | 24% | 0.92 |
| Trained skill (2 rewrites x 3 reads per draft) | 62% | 0.78 |
| Gate reader's own rewrite | 75% | 0.72 |
| Session's own fixed message (accepted) | 79% | 0.76 |

The "current skill" row is the seed skill under this harness's first brief,
not the real skill in use: the real extractor sends ties to OBSERVED and a
human prunes that list, which this setup never measured.

The trained skill writes 0.75 x the draft's length. It misses the pass bar.
Its owner points (0.78) tie the accepted finals (0.76) within the noise of 12
drafts.

Both at once (a majority of reads pass and owner points at least 0.76):

| Version | Both | Pass when it keeps >= 0.76 | Pass when it keeps less |
|---|---|---|---|
| Trained skill | 9/24 = 38% | 26/48 = 54% | 19/24 = 79% |
| Gate reader's own rewrite | 9/24 = 38% | 9/11 | 9/13 |
| Accepted | 4/12 = 33% | 10/14 = 71% | 9/10 |
| Current skill, harness brief | 6/35 = 17% | 16/64 = 25% | 1/6 |

Every arm passes more often when it drops points. On the joint measure the
trained skill matches the accepted finals and the reader's own rewrite. Its
remaining gap is the dense messages: when it keeps enough, it passes 54% of
reads against 71% for the accepted finals.

## Validation drafts (10, one rewrite, 3 reads each)

| Version | Gate pass | Owner points kept |
|---|---|---|
| Current skill, harness brief "every owner point REQUIRED" | 17% | 0.91 |
| Current skill, brief that states only the task | 37% | 0.65 (one rewrite failed) |
| SkillOpt step 2 (accepted; steps 1, 3 and 4 rejected) | 67% | 0.74 |

The test has no "current skill with the new brief" arm (budget), so on the
test set the brief's effect and SkillOpt's edits are not separated. On
validation both contributed.

## What changed in the skill

Extractor, for chat and end-of-turn messages:
- REQUIRED = the owner needs it to know the current state (what exists, where
  it lives, what was or was not touched, what is done), to find something, or
  to act. Recommendations from the previous message on still-open items carry
  forward.
- OBSERVED = causal history, mechanism, timeline detail and side remarks the
  decision does not depend on.
- Never put every claim in one bucket.

Writer:
- Treat the length as a gate: a reader cutting 30% or more means too long.
- Cut words, not claims (no filler openers, section labels, stray timestamps or
  IDs, restated paste text, second hedges). If still over, say each point once,
  then cut causal history, then side remarks.
- One point per sentence.

A writer section "OBSERVED is not optional" also landed. It had no effect in
this harness (the writer never sees OBSERVED) and talks about "the scorer", so
it must not be ported as written.

## Readability score of every arm (added 2026-11-26)

The goal of the thread was a readable message, measured by the study's
composite (`score.py`; zero is the 15-model average, lower is easier, the
owner's target is -1). The gate's own verdict was the wrong target: it passes
79% of the accepted finals, which the owner calls unreadable. `score_arms.py`
scores the cached texts of the 12 held-out drafts:

| Arm | Composite | Stacked nouns (z) | Words per sentence |
|---|---|---|---|
| Rejected draft | +2.97 | +14.8 | 11.7 |
| Accepted (gate rewrite loop) | +2.41 | +12.7 | 10.6 |
| Gate reader's WANTED draft | +2.71 | +17.5 | 10.0 |
| Trained blind rewrite | +2.99 | +17.4 | 10.9 |

No arm moves toward -1. Noun stacks of three or more dominate the composite;
sentence length was never the problem. Caveat: the baseline is physics
explanations, so names that are not in backticks inflate the stacked count.

`compare_edit.py`: every arm keeps the same word overlap with the draft
(0.43); the accepted finals are 0.80 x the draft's length, the WANTED drafts
0.56 x. The gate's reader can only cut the draft's own words and facts, and
the feedback tells Claude to match that draft.

## Noun-stack writer rule (added 2026-11-26)

`test_noun.py`: the trained skill plus `noun_rule.md` in the writer (no noun
strings of three or more, names in backticks, no thinking or saying verbs for
tools), reusing the trained extractor's cached contracts. 12 held-out drafts x
2 rewrites.

| Arm | Composite | Stacked (z) | Owner points | Owner >= 0.76 |
|---|---|---|---|---|
| Trained + noun rule | +3.19 | +16.5 | 0.79 | 15/24 |
| Trained (control) | +2.99 | +17.4 | 0.78 | 16/24 |

No effect. `show_stacks.py` shows why: the noun-rule rewrites hold 4.6 stacks
per 1000 words, about one or two per message, and nearly all are names the
owner uses (UI panels, plugin and tool names, "draft pull request") or parse
errors on comma-less lists. The baseline (`results/skill-baseline.json`) has
stacked mean 0.16 and spread 0.28 per 1000 words, so 4.6 per 1000 reads as
z +16. On development messages the composite mostly measures vocabulary, not
difficulty, and the -1 target (set on physics explanations) does not carry over.

Four of the other five measures (both object relatives, dependency length,
denominal verbs) sit near the model average for every arm. `inanimate` is high
(about +3 for drafts and accepted finals, +1.4 to +2 for the rewrites) against a
normal spread (mean 4.85, spread 1.71), so that one may be real, but it is a
WordNet heuristic. Neither the gate's verdict nor this composite matches the
owner's judgment yet. `build_cases.py` saved no owner reply after each accepted
message; the session id and timestamp would let one be recovered.

## Owner rating set (added 2026-11-26)

`build_rating.py` builds a private page from `rating_page.html`: six rejected
drafts (d0002, d0030, d0077, d0078, d0059, d0056), each with three rewrites in
shuffled order as A, B and C. The arms are the accepted final, the gate
reader's WANTED draft (read 1) and the trained blind rewrite (sample 1). The
key is in `runs/rating/key.json`; the owner's answers are stored in the page's
`ratings` collection.

Caveats for the analysis:
- The WANTED draft is not fully blind. In five of six drafts it is the only
  version with `[...]` notes for missing facts. The page asks the owner to
  judge it as if those facts were filled in.
- d0077 is mainly a content failure: every version reports work the owner had
  just objected to. Report it apart from any comparison with the composite.

Result: the owner rated all 18 versions not good enough to send, picked "none"
as best for five drafts, and picked the WANTED draft for d0002. In chat: "none
of the rewrites are anywhere near acceptable".

The gate passed 29 of the 36 cached reads of those versions: accepted 11/12,
WANTED 5/6, trained 13/18. The composite rates every arm about +2.5, so it
agrees they are hard but cannot rank them.

Diagnosis: structural. All three arms take the rejected draft and keep its
points in fewer or plainer words. The gate's WANTED rule, the feedback text and
this harness's owner-points judge (which penalised dropping points) all define
a good message that way, and the owner rejects every result. The hook-time
restructure proposed earlier (extractor plus blind writer) is the trained arm,
so it is refuted too. What a good message holds, not how it is worded, is the
open question.

## Answer-only reader (added 2026-11-26)

Shown two hand-written answers that keep only the answer to the request and a
decision needed now, the owner said "closer". `answer_reader.md` is the gate's
reader prompt with WANTED rewritten to that target (answer what was asked, add
only what must be done or decided now, drop older open decisions, caveats,
background and process) and "anything you did not ask about" added to the
not-needed problems. `test_answer.py` swaps it in for one process and replays
the six rated drafts (cache `runs/answer/`).

| Draft | WANTED words (2 reads) | New verdict on the accepted final | WANTED read back |
|---|---|---|---|
| d0002 | 54, 72 | fail, too long | pass (54 -> 55) |
| d0030 | 65, 53 | pass (cut 58, just under 60) | pass (65 -> 25) |
| d0056 | 67, 83 | fail, too long | pass (67 -> 70) |
| d0059 | 124, 122 | fail, too long | pass (124 -> 101) |
| d0077 | 63, 56 | fail, cannot act and too long | fail, cannot act |
| d0078 | 97, 107 | fail, too long | pass (97 -> 80) |

The WANTED drafts drop from 0.56 to about 0.25 of the draft's length. The new
verdict blocks five of the six finals the owner rejected (the old prompt
passed 11 of 12 reads). Reading WANTED back as the message passes except on
d0077, a content failure. Misses: d0030 still carries the Dependabot decision
from earlier, and reads vary (d0002's second read adds the Tailscale offer).

Not yet changed: `feedback.md` still tells Claude to treat WANTED as a shape
and add back what the owner needs, which is where the accepted finals regrew
to 0.80 of the draft. Building this into the hook needs that line replaced by
"send this draft, fix wrong facts, fill in the brackets, add nothing", and a
check on drafts outside the six.

## Answer-only gate as shipped (added 2026-11-26)

dod-guard PR 1272 ports the answer-only WANTED into `prompts/reader.md`
(plus "if you asked to see something, include it in full", and "decisions
raised before your request, even ones the message calls still open"), rewrites
`prompts/feedback.md` to "send that draft; fix wrong facts, fill the brackets,
drop what you do not mean; add nothing", and aligns `prompts/guide.md`.
`test_holdout.py` reads through `reader.py` with no override, so it tests the
branch prompts as they ship (cache `runs/holdout/`). Bars were fixed before
the run (in the script's docstring).

| Bar | Result |
|---|---|
| Six rated finals still blocked in at least 5 | 6 of 6; d0030 drops the Dependabot decision in both reads |
| Six other rejected drafts: WANTED reads back as a pass | 5 of 6; d0060 fails on content (its WANTED has brackets for missing facts) |
| Ordinary finals under 80 words: at most 1 in 10 blocked | Missed: 3 of 6 (old prompt 1). The two new blocks (o004, o005) do not answer the request or use a label the owner cannot place |
| Simulated rewrite within 1.2 x WANTED | 10 of 12 at 0.89 to 1.05; d0060 grew to 1.74 by filling a bracket that asked for a list; d0077 is the content failure |

Ordinary finals (33, turns with no gate block; new / old prompt blocked):
under 80 words 3 / 1, 80 to 150 words 5 / 0, 150 to 300 words 6 / 4, over 300
words 4 / 2, event-started turns 4 / 2, question requests 5 / 5. So nearly
every message over 80 words now fails once and comes back as the reader's
draft. Hand checks of the medium and question cases found the WANTED drafts
were answer-only messages of the kind the owner called "closer". The
"ordinary" label is loose: the old prompt itself blocks 14 of them, so many
predate the gate or reads vary.

Rewrites were simulated with `claude -p --model opus` given the request, the
draft and the filled-in feedback, without the session's history, so "fix
wrong facts" was not exercised. The guide change was not measured.

Spend: about 100 gate reads and 12 Opus rewrites, roughly $4.

## Method notes

- Gate verdicts are replays of the live readability gate's own code and
  reader prompt (`reader.py`). Owner points: Opus 5.5 judge against a point
  list tagged owner or process (`arms.py`).
- The harness drops the contract's OBSERVED list before the writer, standing in
  for the human pruning step.
- Score per rollout: 0.7 x pass + 0.3 x (credit for a small reader cut) minus
  2 x the shortfall below 0.76 owner points. A first run that multiplied by an
  owner ramp paid the optimizer to keep everything; `rescore.py` picked this
  shape on cached results.
- Spend for this stage was about $31: rollouts and judge $16, optimizer $4,
  point lists $1, and about 340 gate reads estimated at $10.
