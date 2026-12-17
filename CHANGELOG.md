# Changelog

Releases of the second-brain template. Run `/update-brain` to pull one in.

## v0.5.18 (2026-12-17)

- **Reschedule without leaving Needs me.** Press `p`, use the row's hover button, the item menu, or select several items. It moves the item's due date and time with the same picker as Snooze (in 3 hours, tomorrow 9 AM, next Monday 9 AM, or type a time), and the item stays in Needs me.
- **Needs me is in date order:** Overdue, then Today by time, then Upcoming by date, then items with no date by priority. Waiting keeps its order.
- **Due tags show the time** when there is one: "Today 2:00 PM", "Tomorrow 9:00 AM", "Overdue · 9:00 AM".
- **Due times you set stay put.** A time you reschedule to is recorded as yours. If a run changes it, `bin/due_gate.py` puts yours back and keeps the run's date as a suggestion: the item page shows "Suggested: …" with Accept and Keep mine. Items you never rescheduled work as before.
- **Faster queue.** Moving through the list and filtering reuse the sorted rows and update the selection in place. In an offline benchmark with 356 items, the time to show the next item fell from about 830 ms to about 17 ms (p95). Quiet sync timestamps no longer change the queue's response, and Performance loads its secondary reports when opened.
- **Architect:**
  - Finished question summaries are cached and progress is polled in smaller steps.
  - Live research starts alongside the local search.
  - The writer gets compact findings, and verification is capped at two attempts.
  - It drops stale research, keeps the original question through revisions, and flags missing evidence, invalid verdicts, mismatched numbers and unanswered numbered questions.
- **Cheaper syncs:** the thread pre-check skips items that are due a full sync anyway, unless they hold a reply for the shadow study.
- **Fixes:**
  - A docs link with a section anchor (`#L40`) is no longer read as a Slack channel when the Architect grades its sources. Published docs count as primary.
  - Stale checks and the fix queue read due times as well as dates.

## v0.5.17 (2026-12-14)

- **Test fix:** two trust tests read your real action log instead of a temporary one, so they failed on any brain with real presses. The app was unaffected.
- **Automatic actions are narrower.** Only drafts that stay private to you (Slack and email drafts) can become automatic. Brain edits, approved fixes, ledger proposals and new docs always wait for your press, whatever the config says. An automatic press re-checks the step, the item's state and the daily cap at the moment it presses, so a snooze or edit after the sweep picked it stops it.
- **Each press runs once, on what you saw.** The app sends the step's fingerprint with your press and the server refuses it if the step changed. The executor claims a press before running it, so a retry or crash can't send twice. A first send to a new recipient needs a confirm. A Slack send that returns no message link is marked unknown instead of sent.
- **Writes no longer overwrite each other.** The app, the executor, the gates and runs lock an item while they change it and write only if it is unchanged since they read it. Before, a note added while the executor waited on Slack could vanish.
- **Cheaper syncs.** A small model first checks only the threads each due item links. The full sync runs on items with something new, on items waiting on someone else whose wider searches are over 2 hours old, and on every item at least every 6 hours. Thread-only checks no longer move the cursor the wider searches use, so a reply elsewhere is not skipped. If the check fails or its answer can't be read, every due item gets the full sync.
- **Slack reconciliation, in shadow mode.** The sync check also notes replies of yours that you already posted in the thread. It only logs a proposal to close the step (`state/shadow/slack-reconcile.jsonl`), and `bin/sync_check.py report <area>` scores those proposals against what you did.
- **Meeting debriefs:** proposed updates to items that have closed since the meeting are dropped and counted, instead of blocking the whole list.
- **Fixes:**
  - The first message in a step's Talk panel no longer freezes that item.
  - An Architect claim with no verdict shows as low confidence, not "Confirmed".
  - Architect research jobs keep their 40-minute limit.
  - A pinned rule that mentions superseding another rule is no longer dropped from briefs.
- **Item pages show when the item was created**, with "yesterday" or "N days ago".
- **Handover check-ins** stop after each handover's `until` date and when nothing handed over is still open.
- **Security:**
  - The app signs in with a cookie: the token no longer appears in page, image or beacon URLs. Every POST needs a matching Origin, and pages carry security headers.
  - The sandbox writes only to agent folders, batch scripts, scratch and snapshot files. The tool guard denies unknown tools and denies on its own errors.
  - The memory index fails closed on the shared ledger: no cached access answer, or an answer for a different repo, means no ledger rows, including the Solution Architect's copy.
  - The ledger freshness check runs only with a reviewed copy of the ledger's stale-row tool in `bin/vendor/`, checked by hash. It no longer fetches and runs the ledger repo's own copy.

## v0.5.16 (2026-12-11)

- **Runs look things up instead of reading whole files.** A run used to Read a queue item or snapshot in full to find one fact, and every turn re-sends what it read. `state/memory.db` indexes every item, step and history event, your actions, and the snapshots, synopses, knowledge and codex pages, and is rebuilt before each run. Runs query it with `bin/memq.py`: `item` returns a compact item at about a tenth of the file's size, `search` returns path and line hits, and `sql` runs read-only queries. It opens read-only, runs SELECT only, and sees only the scopes you can read now, so a shared ledger drops out as soon as you lose access.
- **Several lookups in one turn.** A run that needs several facts writes one short script under `state/batch/` that imports `bin/brainapi.py` and runs it once in the sandbox, instead of making one tool call per turn.
- **Automatic actions you earn, off until you turn them on.** On the Performance page, a kind of action that stays with you (brain edits, approved fixes, ledger proposals, drafts in your own Slack or email, new docs) can run without a press after at least 10 decisions on it, 95% of them pressed as drafted and the last 8 in a row. One skip, revise or edit puts it back to manual, and you can keep any kind manual. Slack sends, PR approvals and merges, shared docs and invites always wait for you. Automatic presses go through the same checks as yours, notify you each time, and are left out of your stats and the learning loop.
- **Who starts the work.** Performance shows, week by week, how many items automations created, how many runs a schedule started, and your presses next to automatic ones. Runs now record whether a schedule or you started them.
- **Unused features.** Performance lists app controls unused in 30 days, and the weekly UX review weighs removing them.
- **Drafts:** the draft gate checks every pending send step of yours, not only the current one, so a reply sitting behind a read step is checked before you see it.

## v0.5.15 (2026-12-07)

- **Install in one line.** The template is now a Claude Code plugin marketplace. In Claude Code, `/plugin install second-brain --marketplace <owner>/second-brain` installs it; then say "run the Second Brain onboarding". The onboarding skill checks the Mac (Homebrew, Python, GitHub sign-in), downloads the brain, and walks through setup in plain language: it opens the Connectors page, gives the one line for the schedules, and adds your company's extension if you have one. No restart and no file editing.
- **Company extensions and a shared decision ledger.** `bin/extensions.py` finds `<org>/second-brain-extension` through your own GitHub access and adds what it lists (for example a shared decision ledger) without overwriting your settings. Every run checks your access to the ledger again; losing access turns it off and deletes local copies. Your brain proposes ledger rows as inbox files for the daily ingest, skipping rows already in the ledger or an open PR.
- **Solution Architect:**
  - The question list stays beside the open answer, so you switch questions in one click; Esc still returns to a new question.
  - The confidence badge says what it rests on (claims confirmed, questions partly answered), confirmed sentences open their source on click, and each client question gets one "partly answered" entry.
  - Read-only live API lookups answer "what is it right now" questions.
  - Follow-ups see only what you actually sent, and a reference to an unsent reply is flagged.
  - The follow-up box takes typing while a run works; Enter in the client box sends, and Cmd/Ctrl+Enter sends from the question box.
  - Answers are held to the length of the replies you send.
- **Drafts:** a draft built on a source the run didn't read, or on a time nobody quoted, is blocked. A message that only cc's you isn't treated as an ask. Runs read process files, PR exports and docs already on disk instead of saying they couldn't.
- **Waiting holds only what you wait on.** Other people's steps with nothing left for you close themselves, and far-out snoozes leave Waiting.
- **Health:** a failing daily input becomes one item with its cause named; fixes only code can make go to the fix queue, and approved fixes never put a reminder on your list.
- **Reliability:** runs survive the Mac sleeping, the app's sign-in token survives restarts, and the app picks up changes to the answer checker without a restart. Dates show the year when it isn't this year.

## v0.5.14 (2026-11-29)

- **Draft a message in about a minute.** The Solution Architect has a Message mode for broadcasts and team updates. One run fires every search at once: your DMs with the people you name (your notes and links, with forwarded messages read in their thread), the reference person's past messages, and the decision log, docs, Slack and Drive copies for the facts. It returns the draft, your notes applied or left out with a reason, the facts with their sources, and what to check before sending. Code traces every link in the draft to where the run found it.
- **Which review check changed what.** The reviewer tags each edit with its check (claim, completeness, brevity, voice, leak, authority). Each answer lists its edits, and Performance shows per check how many answers it changed and how many of its edits you kept, once you paste what you sent.
- **Faster research on multi-question messages.** Code searches each numbered question separately and hands each research run the passages around its hits, scoped to its own questions. Every numbered question must have a run before research starts, and "1;" and "1:" now count as question numbers.
- **Plans beat today's docs for future states.** A doc describing a test network doesn't overrule a newer team statement about a later release: the answer gives the statement as a plan. Slack searches include bot posts, where broadcasts often live.
- **Sources read ahead.** `bin/source_snapshot.sh` reads the Drive docs and sheets in `config/drive_sources.json`, and attachments open items couldn't read (found in Gmail or Drive), into `state/snapshots/drive/` before each pipeline run. Downloads are kept before the run's folder is deleted, text is extracted in the sandbox, and files with secret-looking text are withheld. Check K19 warns when a draft skipped a source already on disk.
- **The source alert fixes before it asks.** When tracked sources go unread, it first starts your local catch-up job (`docs_sync_job` in the ledger config), and only then opens an item, whose step is Approve fix.
- **Queue fixes:**
  - A second action on the same item within the 5-second undo window sends the first instead of dropping it.
  - A step that waits on another ("once settled") never shows before the step it waits for.
  - Closing a step while another is pending says what's next.

## v0.5.13 (2026-11-25)

- **High-stakes drafts show their thinking first.** An external reply, a decision, or a reply that answers a list point by point (a redline, review comments) carries a brief: each source read, with its kind and dates, and, for each point, your newest stated position and where you said it. Someone else's recommendation is never treated as your position, and a point no source settles stays in the draft as `[your call: A or B]`. A draft without a brief goes back for one automatic revision before you see it (`bin/draft_gate.py`); if it still fails, check K18 blocks the send.
- **Replies only when something was asked:**
  - A reply step records the other person's words since your last message and what they asked you to do. A reaction after you've answered isn't an ask, and the item is retired.
  - A message you promised to send records the promise. It's retired when it was called off, when someone else took it over, or when the run didn't read the conversation back at least 7 days.
  - A send step with neither record is retired.
- **Claude's own follow-ups stay out of your queue.** A step that tells you to ask Claude to do something, or a review a Claude Code session made with nothing for you to press, goes to the fix queue (`bin/self_task_gate.py`). Fix-queue entries can wait until a set time (`not_before`).
- **Copy any draft in one click.** Every draft has a copy button. A reply you paste somewhere yourself, such as an answer to a doc comment, shows as a full draft instead of a one-line talking point.
- **Checks skip your own edits.** Once you edit a draft, the checks on the run's reasoning and prose (K13, K14, K17) no longer apply to it.
- **Point-by-point direction drafts** that didn't read the document under review or the chats with the people involved are blocked (K17).

## v0.5.12 (2026-11-24)

- **Confidence by sentence in Solution Architect answers.** Each sentence is marked by how well its sources back it, and the counts sit above the answer. A question the answer only partly covers is highlighted in the text with its label (A1, B2) and what is missing. Click a count to jump to the first sentence it counts.
- **Fixes go to the fix queue:**
  - Fix items from the learning run and from repeated job failures, and rules you already stated, go to the Claude Code fix queue (`bin/fixes.py`). The next Claude Code session in the folder implements them without asking.
  - UX suggestions come with an Approve fix button.
  - You only get an item when the fix needs you: signing in again or raising the spend limit.
- **No approve or merge items for your own PRs.** GitHub doesn't let an author approve their own PR, so `bin/pr_gate.py` retires these items at the start of every run.
- **Scheduled runs stay in working hours** (weekdays, 9 AM to 7 PM ET) and skip a dark wake (lid closed) instead of hanging until they time out. Runs you start from the app always go.
- **Edits to existing Google Docs.** A `gdoc_update` step applies `Replace:` / `With:` pairs as tracked suggestions. Runs can read tool results too large to return inline.
- **More context for runs:**
  - Today's and the next working day's meetings go into every drafting prompt (`bin/calendar_block.py`).
  - Group chats from a Telegram Desktop export are sliced to text runs can read: set `telegram_export` in `config/brain.json`.
- **Faster to work through the queue:**
  - Done, Skip and Approve take effect at once, with Undo in the toast for five seconds.
  - Lists show placeholders while loading and animate when items move.
  - Keyboard focus is visible only when you use the keyboard.
  - Hovering a source shows where it points.
  - An empty queue says so.
  - Muted text has more contrast.
- **Fixes:**
  - An unmatched file pattern in the Solution Architect's cleanup stopped every run.
  - The data-source alert names your configured ledger.

## v0.5.11 (2026-11-21)

- **Faster, better Solution Architect answers:**
  - Code runs the first round of searches.
  - Four research runs then work at once: the docs and the chat apps, each split by question.
  - A writer answers from their findings, citing each by number, and code fills in the sources.
  - Quotes from local files are confirmed in code, so the check that follows only verifies the rest.
  - The draft shows while it's being checked.
  - A five-question message went from about 11 minutes to about 7.
- **Code and docs come first.** Code, ADRs, specs and published docs are the source of truth. Chat, meeting notes and the decision log are secondary, used for plans and dates, and never override them.
- **No word cap.** Each answer opens with its status, then gives only what the client needs to act on. Unpublished details get the date they'll be published. Routes the research found but the answer leaves out are listed for you to check.
- **What I sent.** Paste the reply you actually sent. The learning run proposes rules from the differences, and your recent replies guide the next answers.
- **Follow-ups keep the thread,** and a follow-up's searches see the earlier questions and answers.
- **Fixes:**
  - Runs could not write files they were only given `Write(...)` permission for (ledger PR descriptions, the learning run's cursor, meeting check results, pipeline proposals). Every `Write` rule now has its `Edit` twin, enforced by a test.
  - A ledger step whose change the open PR already has now finishes as done.
  - The learning run's input is prepared in code, and code moves its cursor.
  - Runs that hit the spend limit send a notification.
- **Less text on screen:**
  - Placeholders are a word or two.
  - Dialogs keep only what changes the decision.
  - Hover text is a few words at most.
  - The Solution Architect has Archive under the answer, and Escape goes back a screen.
  - Tests keep all of these short.
- **Starter rules P39 to P41:**
  - Your habits alone never become rules.
  - Code does what has one right answer.
  - Read the source that owns a fact, not a copy of it.## v0.5.10 (2026-11-20)

- **Add your own to-dos.** A + on Needs me (or N, or "New to-do" in the command palette) adds an item from a title, with an optional note, link and due date. Tick "Have the brain plan the steps" and the brain drafts the steps from your note.
- **Slack Saved for later becomes to-dos.** With Slack connected, each message you save for later becomes a Needs me item, and clearing it in Slack closes the item. One area owns these, so there are no duplicates.
- **Solution Architect answers are more complete and more reliable:**
  - Thorough search is the default. It searches Slack and every other source, so answers include dates and plans that live only in threads.
  - Answers use the client's own question numbers.
  - An answer that says "no date" or "not published" without having searched Slack is sent back once to check.
  - Stated plans and target dates go in the answer, worded as plans.
  - A question about moving funds or integrating gets every route that exists, each with its status.
  - Messages with several questions get more room: 55 words per numbered question.
  - Failed answers have a Retry button, and pasted images go along with the question.
  - Enter sends; Shift+Enter adds a line.
- **Runs recover on their own.** A run that goes 8 minutes without any activity is stopped and retried once, and an expired Claude sign-in sends a notification telling you to sign in again.

## v0.5.9 (2026-11-18)

- **Faster meeting agendas.** Prep starts with the meeting, the agenda's source rows, your rules and the ledger's recent changes already in its brief, and checks the at-risk rows' status in up to three parallel lanes before one run writes the agenda (about 2 minutes, was 4 to 7).
- **The agenda shows when it's ready.** It opens expanded, and it loads as soon as the run finishes, without a page refresh.
- **Solution Architect answers stand alone.** Notes, reviewer flags, gaps and coverage fold into one closed "Reasoning and checks" section; its summary counts anything to check before sending.

## v0.5.8 (2026-11-18)

- **The pipeline feeds the lead.** With `modules.pipeline` on, a scout lists what's new in every watched connector (each from its own read window), specialists research and write proposals, and the lead runs as editor: it decides what reaches your queue with the full thread, queue and rules in view, applies updates, checks your DMs and mentions for anything missed, and writes the synopsis. The lead's own sweep stands down. `bin/pipeline_review.py` compares a week before and after.
- **Sync backs off quiet items:** checked every 30 minutes while active, hourly after 2 quiet checks, every 2 hours after 4; activity resets it, and a run with nothing due doesn't start.
- **Waiting items find their answers.** For each step waiting on someone, sync also searches that person's messages, DMs and email, not just the linked thread.
- **Leaner screens (unslop-ui pass):** no subtitle repeating the item title, no page intros, no blurb under every connector, no zero counts in the synopsis header.
- **Meetings refresh every weekday** at 9 AM (was Mondays only); rerun `bin/install-schedules.sh` to pick it up.
- The app finds the native Claude Code install first, like the runs.

## v0.5.7 (2026-11-18)

- **Fix items you can read.** When the brain proposes a code fix, the item says what went wrong and what will change in plain words, with an **Approve fix** button. Approving queues the technical spec for your next Claude Code session in the brain's folder (`AGENTS.md`, Approved fixes). Drafts that read like an agent's spec are sent back to be rewritten.
- **"What came of it?" only when there's an answer.** It shows for calls, meetings, questions and decisions, not for every step you mark done.
- **Done elsewhere works without a note.** An empty note no longer does nothing; the lead checks the sources.
- **Skip says what's left.** It tells you how many steps remain on the item and points to Dismiss for dropping the whole item.

## v0.5.6 (2026-11-17)

- **Every page is in the sidebar.** Solution Architect and Meetings always show; until one is set up, its page says what it does and how to turn it on (in Claude Code: "set up the Solution Architect", or `/onboard` step 5).

## v0.5.5 (2026-11-17)

- **Solution Architect answers as short as the question.** The answer may run at most 1.2 times the client's words (50 to 160). The voice drops the greeting, closing question and casual fillers; every prompt and the checker carry the limit; code runs one hidden tightening pass on anything still over it.
- **No AI-prose tics (S19).** Drafts and answers are scanned with the linter from the declauding skill (vendored in `bin/vendor/`, MIT): check K14 flags drafts, and Solution Architect answers with tics get the rewrite pass. Short chat messages aren't held to rhythm rules.
- New tests: `tests/test_architect.py`, `tests/test_prose.py`.

## v0.5.4 (2026-11-17)

- **Update without a slash command.** `bin/update.sh` does what `/update-brain` does from Terminal: shows what's new and the code that changes, asks before merging, merges the release tag, runs the tests and restarts the app.
- **`/onboard` and `/update-brain` are skills** (`.claude/skills/`). They still run as slash commands, and Claude also picks them up when you ask in plain words ("update my brain").
- The README says to start `claude` inside the brain folder: commands and skills load from the folder Claude starts in.

## v0.5.3 (2026-11-17)

- **Run a second copy beside your brain.** The app takes the next free port when 7878 is in use and records it in `state/app.port`; alerts and links follow it. The README shows how to try `/onboard` in a sandbox without touching a brain you already run.

## v0.5.2 (2026-11-17)

- **Your own steps always show their actions.** Runs that wrote your first name as a step's owner made the app treat the step as someone else's, hiding Send, Skip, Ask and the agent. Your first name now always counts as you, and the app rewrites any of your names to your owner token on load.
- **Every script finds Homebrew and Claude Code.** The meeting agent and other app-started runs stopped before starting when the app's bare PATH hid `gh`. The app now gives every process it starts the full PATH, every script loads `bin/_env.zsh` (a test enforces it), and start-up output goes to `logs/spawn-<script>.log`.
- **External copy reads like a company announcement (S18).** Text for partners or clients uses sentence case and full punctuation; `execute.audience: external` marks it, and check K13 flags chat-style copy before Send.
- The action bar's long "Open …" link shortens instead of pushing the menu off the card.

## v0.5.1 (2026-11-17)

Fresh-install fixes, from the first outside setup.
- **Runs find Claude Code wherever it's installed.** Scheduled runs use a bare PATH that missed `~/.local/bin`, where the native installer puts `claude`, so every run said "Runs are paused" while you were signed in. One shared environment file (`bin/_env.zsh`) now sets PATH for every script.
- **The right alert.** A missing `claude` now says "Claude Code not found", not "signed out".
- **Connector discovery keeps prefixed tools.** Tools named like `slack_read_channel` were all dropped, and a shortened name could be stored. Discovery now takes the real tool names from the connector itself, classifies them in code by their verbs (writes are still refused), and never stores a name the connector doesn't have.
- **`bin/doctor.sh`** checks setup the way the schedules see it (Python, where Claude Code is, sign-in, GitHub CLI, required connectors). `/onboard` runs it in step 1.
- New tests: `tests/test_setup.py`.

## v0.5.0 (2026-11-17)

Fixes found in daily use. Update if you press actions in the app.
- **Quick presses no longer collide.** Pressing several actions within seconds could start two executors whose edits blocked each other; one executor now runs at a time, held by an operating-system lock.
- **PR actions work when the app runs in the background.** Comment, approve, request changes and merge crashed under the background job's minimal PATH and stayed Running. The executor now sets its own PATH, marks a step failed with the reason on any unexpected error, and logs to `logs/execute-<date>.log`.
- **Brain edits report correctly.** A trimmed `git status` line made a successful rule edit read as "not added"; an edit is now judged only by what its own run changed, and one that touches another file is undone.
- **Reply gate.** Every reply step records the ask it answers (who, when, whether you were named, whether it came after your last message, who answered since). `bin/reply_gate.py` retires a reply that stopped being yours, and sync closes instead of redrafting when someone else answered. The reply specialist follows the same rule.
- New tests: `tests/test_executor.py` (brain edits end to end in a scratch repo) and `tests/test_reply_gate.py`.

## v0.4.0 (2026-11-14)

- **Claude is yours.** The brain runs on your own Claude Code sign-in; no key or account detail is ever stored here. The Connectors page shows the account in use, `/onboard` walks through signing in (plan, Console, API key, Bedrock or Vertex in your Claude Code user settings), and runs stop with an alert when you are signed out.
- **Connector settings.** Each connector has a role (Watch: lead runs read it for new work; Lookup: only when an item needs it; Off), what to watch, how often (every lead run or once a day), areas, and whether runs wait for it. Defaults come from its category.
- **Per-connector read windows.** Each watch connector remembers when it was last read in each area; a new one reads back 48 hours on its first run. A window moves on only after the lead run succeeds.
- **Test read.** A dry run over the last 48 hours lists what a connector would bring in, without queuing anything.
- **Is it earning its place?** Items sourced and reads per day over 7 days per connector, and a nudge to switch a quiet watch connector to Lookup.
- Plugins to keep off in runs move to `config/brain.json` (`runs.disabled_plugins`). The privacy gate also blocks credential patterns.

## v0.3.0 (2026-11-14)

Security release. Update before connecting real accounts.
- **Only your press acts.** Each press is recorded outside the repo with a fingerprint of the step's target and draft. The executor is now plain code and runs a step only when a matching press exists; anything else marked queued is refused and comes back to you.
- **Exact sends.** Connector actions (Slack, Docs, Sheets, Calendar) go through one guarded call that receives the pressed arguments directly; the model never sees the draft. The Send button shows the real target, and a first send to a new recipient asks again.
- **Every run is guarded** (`bin/tool_guard.py`): reads and writes by allowlist, no secrets, no network shell commands, short web fetches only, registered connector reads only.
- **Sandboxed Python** (`bin/sandbox.sh`): no network, no home folder outside `~/Projects`, no Keychain. Git runs read-only through `bin/gitread.sh`.
- **App hardening:** a per-launch token, exact origin and JSON on every call; capped bodies; id checks; safe links; generic errors.
- **Private files:** runs, logs and state are written owner-only. `/update-brain` updates only to release tags and shows the code diff for approval before anything runs.
- Security tests in `tests/test_security.py`.

## v0.2.0 (2026-11-13)

- **Connectors page** (Setup, Connectors): every Claude connector by popularity, with search and the selected ones marked. Add finds a connector's read tools (never write tools) and every run gets them; Retry and Remove. Runs read the list from `config/connectors.json`, which starts empty.
- **Meetings module**: week calendar from Google Calendar, agenda prep from attendees' open items, and a debrief that reconciles your notes with the meeting notes.
- **Solution Architect module**: answers a client's question from your specs and docs, searched in the authority order you set (`modules.architect.sources` and `authority`), with a second agent checking every claim. Starter voice and rules in `brain.example/architect*.md`.
- **Decision ledger module**, now complete: the ledger area's lead gets a fresh snapshot each run, open digest PRs and stale rows become review items, and PRs others open on the ledger get a review and an approval to-do.
- **Pipeline module**: a scout plus specialist runs per area as a cheaper alternative to the lead; `"pipeline": true` adds its schedule.
- **Shadow router** and **handover check-ins**, both off until configured.
- `docs/modules.md` covers every module; `/onboard` walks through connectors and modules.

## v0.1.0 (2026-11-13)

First release.
- Queue app: Needs me, In progress, Waiting, Done; one current step per item with its draft, source and Send button; Ask and Agent side panels; ⌘K palette; light and dark themes.
- Runs: lead and sync per area, agents you can talk to, executor (sends only on your press), reviser, daily distill (proposes brain rules), cleanup, ops report, stale alerts, weekly UX review, Learn tutor, daily synopsis.
- Checks in code: drafts recorded as decisions, blanks in send-ready drafts, wordy items and stale titles, Slack table format, connectors missing at run time.
- Onboarding (`/onboard`): name the brain, connect sources, link codebases and channels, create the first area, install schedules.
- Updates (`/update-brain`): pulls a release without touching your brain, config or data.
- Optional decision-ledger module; Meetings, Solution Architect, Pipeline and PR review modules to follow.
