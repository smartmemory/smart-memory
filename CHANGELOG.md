## Unreleased - Setup does not write an old crash report answer back (BUG-LITE-SETUP-CONSENT-RACE-1)

- fix: switching crash reports off in another terminal while setup ran could be undone, because setup wrote back the "on" it had read earlier. A setup that cannot ask now reads under the writers' lock and does not write a stored answer again. In both question forms, accepting an offered "on" no longer undoes an off stored while the question was open: reports stay off and setup says so.
- test: `tests/cli/test_setup_crash_consent_race.py`.

## Unreleased - Setup asks about crash reports and keeps the answer (BUG-LITE-SETUP-TURNS-CRASH-REPORTS-BACK-ON-1)

- change: `smartmemory setup` asks whether anonymous crash reports stay on, in the full-screen setup and in the text questions. Reports are still on by default and Enter keeps them on. A first setup sends nothing before the answer is stored. A run that cannot ask keeps the stored answer and prints one line saying how to turn reports off.
- fix: running setup again turned crash reports back on after you had turned them off. Hosted login, `smartmemory uninstall` followed by a new install, a daemon port move and a remote workspace switch could also lose the answer or write environment values into the config file.
- fix: `sm config crash_reports false` printed `True` and changed nothing. It now stores the answer and says what is set. `sm config` with an unknown key, or a value for a key that cannot be set, now fails with an error.
- fix: `setup --yes` keeps the local choices already stored in the config file.
- fix: running setup again with Enter all the way keeps every stored choice, in both forms: mode, provider, model, coreference, embeddings, spaCy model, data folder, and the picked hosted workspace. Before, it could put the data folder back to the standard one.
- fix: every writer of the config file now reads, changes and replaces it under one lock and replaces the file whole, so a program writing at the same moment cannot bring back an older crash report answer. A lock that cannot be had within 5 seconds is an error.
- fix: `smartmemory uninstall` replaces the config file in one step, so the stored no stays when it is broken off.
- fix: reports queued before a first setup was answered are no longer sent by another program, also after the setup was broken off.
- change: a setup that cannot ask (`--yes`, no terminal, CI) never waits. Piped answers are no longer read. It stops with a message naming what is missing, and does not use settings inherited from the shell that the project has not reviewed, with one line saying so.
- fix: setup prints one crash report status line also when `SMARTMEMORY_CRASH_REPORTS` decides.
- fix: the full-screen setup kept neither a stored LLM provider nor a stored embedding provider that is not on its list. It now shows it as the first, highlighted row, so Enter keeps provider, model and address.
- fix: a setup stopped between storing the answer and removing its "question open" mark held that computer's crash reports back for good. A stored answer now wins over the mark, and the mark is made only when no answer is stored. A program that saves other settings while the question is open no longer writes the default as if it were an answer.
- change: the install checks (`scripts/check_install.sh`, `check_published.sh`, `fresh_install_check.py`) store their local choices before setup.
- fix: `fresh_install_check.py` expected exit 0 from a setup that left shell settings out. That setup exits 1 because its closing `sm doctor` still fails on them, and the check now asserts exactly that.
- test: `tests/cli/test_setup_crash_reports.py`, `tests/cli/test_setup_crash_reports_breaks.py`, `tests/cli/test_setup_crash_reports_left.py`, `tests/unit/test_fresh_install_check.py`.

## Unreleased - Crash reports carry no user text, and off means off (BUG-LITE-CRASH-REPORT-CARRIES-USER-TEXT-1)

- security: automatic crash reports carried log lines and error messages through a word filter, so a search query or the start of a note could go out. A report is now built from a fixed list of fields: versions, operating system, command and option names, error class names, stack frames, and time, level, logger, file and line of recent log lines. Message texts stay on the machine, except our own fixed sentences with empty placeholders.
- security: a file, function, class or logger name is sent only when it is written in Python, in SmartMemory or in a package on a fixed list of what SmartMemory installs (`report_names.PACKAGES`). Being in site-packages is not enough. A function or class made at run time does not pass, whatever file it claims. Everything else is `<other>`, or the nearest known class. The last check before a report is queued looks every name up again.
- security: the usage events `index.start` and `index.complete` no longer carry the repository name. Every usage event has a fixed list of fields, numbers and fixed words only, applied in the command and again in the daemon's `/launch/event` route. The route no longer forwards an event it does not know. The hosted "repositories per active user" chart gets no data from this version on.
- security: reports an older version left in the outbox are deleted unsent, with one warning.
- fix: `SMARTMEMORY_CRASH_REPORTS` turned reports off only for `0`. Now `0`, `false`, `no` and `off` do, in any case, in the variable and in the config file. An empty or unknown value also turns them off, with one warning. The variable cannot turn on what the config file turned off, and a config file that cannot be read counts as off. When off, nothing is queued or sent, and the next start or error deletes what waits in the outbox, malformed and unfinished files included.
- change: `smartmemory report --send` prints the exact report before it asks, and also with `--yes`. Its logs follow the automatic rule.
- feature: a report about a refused install names the `doctor` checks that failed.
- change: daemon and debug log lines name the source file and line.
- fix: stack frames of the published core library keep their names. It has compiled files only, and those were not recognised.
- docs: the README lists what a report contains, and says that crash reports and usage events have two separate switches and what each sends.
- test: `tests/cli/test_crash_report_no_user_text.py`, `tests/cli/test_crash_report_fixed_names.py`, `tests/unit/test_launch_event_fields.py`.

## Unreleased - Quick saves start one worker (BUG-LITE-WORKERS-PILE-UP-ON-QUICK-SAVES-1)

- fix: several saves in quick succession, from the command line or through the daemon, each started a background worker until the first one had loaded. The app now uses the core library's start rule (`start_worker_once`) for every worker it starts, so they share one. A worker that dies while it loads is replaced by the next save.
- With a core library that does not have this rule yet (2.0.28 and before) saves still work and start a worker the old way, and one warning per process says so.
- change: a daemon start whose worker cannot be started logs a warning and goes on, as a save does. The next save starts the worker.
- fix: `sm uninstall --delete-data` also removes `.worker.starting`, the mark of a worker that is loading.
## Unreleased - Emptying a field of a local note empties it (BUG-PATCH-CLEAR-FIELD-DROPPED-1)

- fix: the local daemon's `PATCH /memory/{id}` answered `updated: true` and could keep the old value or store an empty one. `null`, `""` and `{}` now remove the field.
- feature: a field that may not be emptied (the text, the type, dates the product sets) is answered with 422 `field_not_clearable`, which names it. Nothing is changed.
- fix: with a core that cannot empty a field, such an edit is refused with 501 `empty_fields_unsupported` and nothing is changed. It was answered as done.
- feature: `/health` has `capabilities.empty_fields`. A daemon from before this change does not have the key, and there an empty value may leave the old one in place.
- Needs the core change of the same id.
- test: `tests/unit/test_patch_empties_field.py`.

## Unreleased - The README says what evolution does in lite mode (BUG-LITE-EVOLUTION-SAYS-DONE-WHEN-NOTHING-RAN-1)

- docs: the README said evolution runs in the background in lite mode. It does not: it is off by default and nothing schedules it. No code change.
## Unreleased - The temporal aging job is removed (BUG-TEMPORAL-AGING-WORSENS-NOTES-1, 2026-12-22)

- docs: the README no longer lists `TemporalAgingEvolver`. The core release that removes it ignores its name in old settings with one warning, and notes it already wrote stay readable.

## Unreleased - doctor counts vectors that are not in the index file yet (BUG-LITE-DOCTOR-MISCOUNTS-WAITING-VECTORS-1)

- fix: newer versions of the core library keep new vectors in the database for a while before writing them to the index file. `smartmemory doctor` now counts them, so a healthy store no longer reports a missing index file or a large count mismatch, and no longer tells you to reindex. Deleted notes are not counted. Vectors that are really missing still warn. Doctor only reads the store.

## Unreleased - The released 2.0.28 post releases are on main (LITE-WRAPPER-POST-RELEASE-1)

- change: main carries what 2.0.28.post1 and 2.0.28.post2 shipped, and its version is 2.0.28.post3, which is not a released one. `tokenizers>=0.15,<1` is a requirement of the `lite` extra, and the MCP pin is `smartmemory-mcp==2.0.13`.
- fix: the install and upgrade check looks for the unreviewed-setting warning on every search attempt, and the published check installs `smartmemory[lite]` when the wheel PyPI offers has that extra.
- fix: the release check compares every requirement of the wheel with the source, the extras too, and refuses a wheel that does not offer a declared extra.
- fix: the fresh install check fails on the unreviewed-setting warning at every `sm add` and every `sm search` attempt, and compares the whole installed version.
- fix: finding inherited settings reads only the value of `SMARTMEMORY_BILLING_MODE` and no longer imports core to do it.

## Unreleased - A plain install and an upgrade can be checked on a clean machine (LITE-WRAPPER-POST-RELEASE-1, 2026-12-23)

- test: `scripts/check_install.sh` runs three cases in a clean Linux container, saving and searching a note in each: a plain install of a wrapper wheel, an upgrade from a published wrapper that has `tokenizers<1`, and a repair of a published wrapper whose local setup fails on `tokenizers` 1.x. Each case prints the installed `tokenizers` version, all three run, and any failure fails the check. The "Fresh install check" workflow has a second job, started by hand, that runs it for a given commit and versions. No runtime change.
- fix: the fresh install check and the install and upgrade check install `smartmemory[lite]` for local mode when the wheel offers that extra, and check that a plain install refuses local mode with its install message. The check's fake server answers the save, read, search and delete that remote setup ends with, and asserts what was sent. The workflow runs the script of its own ref for any commit, prints each wheel's sha256, and runs for different commits no longer cancel each other.

## Unreleased - A wrapper-only post release can be cut (LITE-WRAPPER-POST-RELEASE-1)

- change: `scripts/release.sh` accepts a wrapper version equal to the core pin, or the core pin plus `.postN` (N from 1). It refuses `.devN`, pre-release and `+local` additions, `.post0`, a core pin with `.postN`, and a missing or non-exact core pin. `.github/workflows/publish.yml` still requires equal versions.
- fix: the release check reads only the headers of the wheel's own METADATA (Name, Version, requirements), so text in the description no longer counts as a dependency. It compares them with `project.dependencies`, takes the core pin in one spelling (`smartmemory-core[extras]==X`, no spaces), refuses a second base requirement under another spelling of the name, and uploads only the wheel it checked.

## Unreleased - Project labels hold on edge paths (BUG-LITE-WORKSPACE-TAG-SAVE-REFUSED-1, 2026-12-22)

- fix: in local mode a save whose workspace is named `local` or looks like a store identity (`lite_…`) keeps that label. Before, it was dropped and the note showed in every project.
- fix: a delete that fails leaves an older note in its project.
- fix: a note or decision that replaces another (`sm decide --replace` too) keeps the old one's project, unless the replacement names its own (logged).
- fix: `search("*", exact_type=False)` lists everything again instead of stopping at `top_k`.

## Unreleased - Local saves with a workspace are stored again (BUG-LITE-WORKSPACE-TAG-SAVE-REFUSED-1, 2026-12-22)

- fix: in local mode every save that carried a workspace was refused since core 2.0.2: session captures from hooks, `/memory/ingest` with `workspace_id` or `cwd`, `sm add` with a pinned workspace, and transcript captures. The project workspace is now its own label (`project_workspace`), no longer core's ownership stamp, so these saves are stored and recall keeps workspaces apart. Answers still show it as `metadata.workspace_id`.
- fix: memories a release before 2.0.2 stored with a workspace can be edited and deleted again, and an edit (a `replace` one too) keeps the workspace. Session lessons keep theirs.
- To get back captures that failed: `sm lifecycle requeue-hooks --dry-run` lists them, `sm lifecycle requeue-hooks` queues them again, and the running daemon stores them. For failed transcripts, run `sm lifecycle requeue --errors`, then `sm lifecycle drain`.
- fix: `sm clear` also deletes captures that are still queued, held or failed. Before, cleared text could be saved again.

## Unreleased - The Lite Runtime License names the company (RUNTIME-LICENSE-LEGAL-NAME-1, 2026-12-22)

- fix: `LICENSE` names Regression Analytics LLC as copyright holder, distributor and licensor, and is now version 1.1. No other term changed.

## Unreleased - A missing model tells you to run `sm setup` again (BUG-LITE-WRAPPER-MAIN-THREE-REDS-1)

- fix: when a local model is missing, the error starts with "Run sm setup to install the missing model, then retry.", followed by core's own text. Since core changed its text it named only `smartmemory-core install-models`, which does not install a configured spaCy model other than `en_core_web_sm`. Covers the app's store, daemon start and the transcript capture worker.
- fix: `storage.search` forwards `exact_type` (match one memory type, not its child types) instead of dropping it with a warning.

## Unreleased - `sm decide --replace` and `--keep-both` work in local mode (BUG-LITE-CLI-UNINSTALL-SYNC-DECIDE-1)

- fix: the local create honors `conflict_choices` (`replace` retires the named rule, `keep_both` records the scope) instead of dropping it. An unknown field in the request is refused (422). Local mode still runs no conflict check of its own.

## Unreleased - `sm folder sync` imports files (BUG-LITE-CLI-UNINSTALL-SYNC-DECIDE-1)

- fix: folder sync uses the paths the app serves (`/memory/ingest`, `/memory/{id}`), and removes the old note only after the new one is saved.

## Unreleased - `sm uninstall` asks before deleting memories (BUG-LITE-CLI-UNINSTALL-SYNC-DECIDE-1)

- fix: uninstall asks before deleting memories. With no terminal to ask on, it keeps them and says where they are. `--delete-data` deletes without asking, `--keep-data` keeps.
- fix: only SmartMemory's own files are removed from the data folder, other files stay. A folder set only in the config file is now handled.

## Unreleased - code bundle --renames-base (CODE-PINS-FINGERPRINT-1)

- feat: `smartmemory code bundle --renames-base <commit>` records git's file renames since that commit in the snapshot (`renames`, `renames_base`). Snapshots from a core with CODE-PINS-FINGERPRINT-1 also carry `fingerprint_scheme` and a body fingerprint and signature on each entity. Without the option the command behaves as before.

## Unreleased - README accuracy for memory-to-code links (CODE-DECISION-PINS-FILING-1)

- docs: README lines on memory-to-code bridging and StaleMemoryEvolver now say what ships: experimental, off by default, not applied to decisions, and no detection of renames or deletions. Decisions pinned to code are on the roadmap as CODE-DECISION-PINS-1.

## Unreleased

- BUG-HOOKS-ORIENT-COLD-ENGINE-WAIT-1: in local mode, when no warm daemon answers, the `lifecycle orient` and `lifecycle recall` hooks return no context at once instead of cold-starting the engine inside the hook (which cost the whole 8 s deadline on a large store and still injected nothing). They start the daemon in the background (at most once every 2 minutes) and log one WARNING. `SMARTMEMORY_HOOK_COLD_ENGINE=inprocess` restores the old in-process wait; `SMARTMEMORY_HOOK_AUTOSTART=0` stops the hook from starting the daemon.
- PKG-LITE-AS-EXTRA-1: Lite is now an opt-in extra. `pip install smartmemory` installs the service client (CLI, MCP server, viewer) without the local storage stack (core pin `smartmemory-core[wikipedia,typescript]`). `pip install "smartmemory[lite]"` adds it back. `smartmemory setup` offers the hosted service first and as the default. `--yes` with no `--mode` now means remote.
- Local mode without the Lite extra (including an upgraded install whose config says local) stops with one message naming `pip install "smartmemory[lite]"`, exits non-zero and leaves the config untouched.
- A run before setup no longer writes a local config by itself. It writes nothing, points to `smartmemory setup` and the Lite extra, and exits non-zero without prompting.
- The startup install check no longer reports the missing local storage libraries as a failure on a plain install (no `Native usearch: FAIL` line, no install-failure report). It shows one row naming the Lite extra.

## 2.0.28.post2

- MCP pin `smartmemory-mcp==2.0.13`: a decision you state through an assistant is recorded as stated by you, with its reason and the alternatives you rejected, and the replies name the saved decision. The MCP changelog lists all changes and known limits.
- Fixed: every Lite command warned that the project had not reviewed `SMARTMEMORY_BILLING_MODE`, a value SmartMemory sets itself. The value `local` is no longer reported, asked about or listed by `sm doctor` and `sm env`. A stored `ignore` for it now leaves the mode `local`. Any other value you set is reported as before.
- Wrapper-only release: core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.28`, `tokenizers>=0.15,<1` and client range are the same as in 2.0.28.post1.
- `scripts/release.sh` ends with the command that installs the released version from PyPI and checks it.

## 2.0.28.post1

- Fixed: on a new install, `sm setup --mode local` stopped with `Embedding model could not be loaded: 'tokenizers.Tokenizer' object has no attribute 'enable_truncation'`. `tokenizers` 1.0.0, published on 15 December 2026, removed that call. This release requires `tokenizers>=0.15,<1`, and upgrading to it replaces a 1.x already installed.
- Wrapper-only release: MCP pin `smartmemory-mcp==2.0.12`, core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.28` and client range are the same as in 2.0.28.
- `scripts/release.sh` accepts the core pin plus `.postN` (N from 1) as the wrapper version.
- The release check reads only the headers of the wheel's own METADATA (Name, Version, requirements), so text in the description no longer counts as a dependency. It compares them with `project.dependencies`, takes the core pin in one spelling (`smartmemory-core[extras]==X`, no spaces), refuses a second core requirement under another spelling of the name, and uploads only the wheel it checked.

## 2.0.28

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.28` (lockstep: background saves are queued before they report stored and are retried, a rule change retires the earlier rule only where 2.0.27 would, search finds your own personal notes in a workspace, logs carry no exception text, credentials or person names).

## 2.0.27

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.27` (lockstep: deletes and workspace erases leave nothing behind, relationship phrases are learned per workspace, and a plain new value is flagged for review by default). MCP pin and client range unchanged.

## 2.0.26

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.26` (lockstep: with an Anthropic key, saving a note extracts its entities and decisions again, and a long note's model answer is no longer cut off). MCP pin unchanged at 2.0.11, client range unchanged.

## 2.0.25

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.25` (lockstep: a decision that depends on a replaced one is flagged for review, and Lite notes are ready sooner). MCP pin unchanged at 2.0.11, client range unchanged.

## 2.0.24

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.24` (lockstep: reading every item of one kind no longer stops at 2,000 without a word). MCP pin unchanged at 2.0.11, client range unchanged.

## 2.0.23

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.23` (lockstep: workspaces get workflows, named boards whose items move from stage to stage with every move kept). MCP pin unchanged at 2.0.11, client range unchanged.

## 2.0.22

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.22` (lockstep: Ask answers without streaming when the model provider refuses a streamed request, and failed model calls log the provider's status and error code). MCP pin unchanged at 2.0.11, client range unchanged.

## 2.0.21

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.21` (lockstep: one call answers what the team decided, changed and disputed in a window, and new notes get relations from everyday wording in SmartMemory's own definitions). MCP pin unchanged at 2.0.11, client range unchanged.

## 2.0.20

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.20` (lockstep: Ask has a streamed version that sends the notes it found first, then the answer's words, search and Ask are faster, decision provenance returns the "why" block, imported notes keep the dates their source recorded). MCP pin unchanged at 2.0.11, client range unchanged.

## 2.0.19

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.19` (lockstep: a replaced rule's history reads in plain words with no storage details, and related notes are listed once each, with notes that share a heading shown by their full title). MCP pin unchanged at 2.0.11, client range unchanged.

## 2.0.18

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.18` (lockstep: ask lists the related decisions and notes when no decision is recorded, an owner or admin key can carry loosened settings into an import of the same account's export with every change audited, record numbers such as DEV-03 find the prefixed record first, a fact whose source was removed shows its previous source, exports keep links as stored, the licence names the connectors package). MCP pin unchanged at 2.0.11, client range unchanged.

## 2.0.17

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.17` (lockstep: dated questions find the decision in force that day, the ask answer carries the decision's day and reasons, a draft that drops a requirement shows a conflict, clear provider-unavailable messages, citations written with typographic hyphens link to their records). MCP pin unchanged at 2.0.11, client range unchanged.

## 2.0.16

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.16` (lockstep: the all-decisions map read and four ask and search fixes). MCP pin unchanged at 2.0.11, client range unchanged.

## 2.0.15

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.15` (lockstep: the graph page's link read and link count no longer time out on a graph with thousands of link types). MCP pin unchanged at 2.0.11, client range unchanged.

## 2.0.14

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.14` (lockstep: the ask box shows the current decision, internal receipts stay out of lists, faster full graph reads, tenant-bound deletes, an import keeps a decision's recorded date). MCP stays `==2.0.11` and client `>=2.0.7,<2.1` (neither moved since 2.0.11).

## 2.0.13

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.13` (lockstep: an export is a full copy of the workspace, and it no longer changes when notes are read). MCP stays `==2.0.11` and client `>=2.0.7,<2.1` (neither moved since 2.0.11).

## 2.0.12

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.12` (lockstep: an export carries the extracted entity graph and an import restores it). MCP stays `==2.0.11` and client `>=2.0.7,<2.1` (neither moved since 2.0.11).

## 2.0.11

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.11` (lockstep). MCP `==2.0.11` (decision_create shows the create conflict check and takes conflict_choices). `sm decide` shows the conflict refusal and takes --replace, --keep-both, --cancel. Client stays `>=2.0.7,<2.1` (the CLI builds the request itself and does not need client 2.0.11).

## Unreleased - DECISION-CREATE-CONFLICT-CHECK-ALL-PATHS-1

- `sm decide` now shows the hosted service's refusal when the new decision contradicts a rule in force: nothing is recorded, and the command lists each rule in plain words (would replace it, or clashes and why). Answer by running it again with `--replace ID`, `--keep-both ID[=SCOPE]` (a clash needs the scope where the new rule applies) or `--cancel`. A check that could not run is reported plainly and also records nothing. The local (Lite) backend is unchanged.
- fix: `sm decide --cancel` sends nothing and records nothing. Before, it sent a plain create first, so a rule changed since the refusal let that create record the decision (DECISION-CREATE-CONFLICT-CHECK-ALL-PATHS-1 review r1 M3).

## 2.0.10

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.10` (lockstep). MCP `==2.0.10` (read-only decision effects tool, effects counts on decision write replies). Client stays `>=2.0.7,<2.1` (client did not move since 2.0.9).

## 2.0.9

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.9` (lockstep). MCP `==2.0.9` (decision tools carry the stated recommender and decider). Client stays `>=2.0.7,<2.1` (2.0.9 is in range).

## Unreleased

- Added `sm decide` to record a decision with its reason and optional ruled-out alternatives in Lite or hosted mode. `sm why` shows those details.

- Count raw backend connection access in the Lite kernel contract test.

- Added a Lite contract test that flags increases in per-file kernel back-door counts.

## 2.0.8

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.8` (lockstep). MCP stays `==2.0.7`, client `>=2.0.7,<2.1` (no change since 2.0.7 beyond tests).

## Unreleased - TEST-TEARDOWN-1

- Removed the README wording test for shell quoting.

## 2.0.7

## Unreleased - 2.0.7: core, MCP and client pins move to 2.0.7 (2026-11-25)

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.7` (was 2.0.6). MCP pin `smartmemory-mcp==2.0.7` (was 2.0.4): the hosted instructions now name the decision tools, and decision history and replaced decisions read correctly. Client range `smartmemory-client>=2.0.7,<2.1` (was `>=2.0.2,<2.1`): decision history paging, typed link rows, and import merge counts.
## Unreleased - BUG-OBSIDIAN-LITE-SAVE-RECEIPT-1: Lite saves answer a 2.0 receipt (2026-11-25)

- `POST /memory/ingest` on the Lite daemon now returns the save receipt core already made (schema 1.1, `placement: lite`, `subject.item_id`, `run_id`, `status_url`) next to the old `item_id` and `warning` keys, the same additive shape the hosted service returns. It used to drop the receipt, so 2.0 SDK readers (the Obsidian plugin in Lite mode) refused every save as `unsupported receipt schema_version null` while the note was stored, and each later save uploaded another copy. A save that comes back without a receipt still answers the old body and logs a WARNING.
- `GET /health` on a Lite daemon adds `okf_namespace`, the install's OKF namespace (the workspace part of `smartmemory://<namespace>/<item_id>` that Lite's own exporter and vault writer use), so the Obsidian plugin can write a Lite note's id into its frontmatter.

## 2.0.6

## Unreleased - 2.0.6: core pin moves to 2.0.6 (2026-11-25)

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.6` (was 2.0.5). This brings the core fixes landed since 2.0.5: decision history keeps who answered and pages without gaps, a replaced decision keeps its links, a full export then import no longer duplicates decisions, Lite stores repair old edge markers and plan task status on open, and erasure counts notes tagged with a learned name. MCP pin unchanged at `smartmemory-mcp==2.0.4`.

## 2.0.5

## Unreleased - 2.0.5: core pin moves to 2.0.5, the stored snapshot fix (2026-11-23)

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.5` (was 2.0.4): a stored snapshot no longer shows a note that was hidden after the snapshot was taken. MCP pin unchanged at `smartmemory-mcp==2.0.4`.

## 2.0.4

## Unreleased - OPS-REAL-USE-HOSTED-LITE-1: a real-use scenario for the Lite app (2026-11-23)

- `tests/real_use/` (new): one person's week offline (`harbor_lane_lite`, 24 rows frozen in smart-memory-ops `units/OPS-REAL-USE-HOSTED-LITE-1/notes-lite.md` before the code), sent through the Lite app's own local routes, the MCP local backend for decisions and the `export` / `import` commands; answers checked in plain code. No model key, every non-loopback socket refused and logged (row L-24), so nothing is recorded or replayed. Runs once per session under xdist (`_once.py`). The land gate runs this folder on every Lite app land. First run: 23 of 24 pass; L-22 is a known gap (BUG-LITE-IMPORT-NOT-ROUNDTRIP-1: an import brings the replaced decision back active and changes search answers).

## Unreleased - 2.0.4: core and MCP pins move to 2.0.4, the conflict flag fix (2026-11-23)

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.4` (was 2.0.3), MCP pin `smartmemory-mcp==2.0.4` (was 2.0.3): a strict read (`fail_if_conflicted`) never passes silently when it cannot decide, and the "could not decide" marker reaches local and remote callers. Client range unchanged (`>=2.0.2,<2.1`). REL-2-0-4-CUT-1.

## Unreleased - BUG-FAIL-IF-CONFLICTED-SOURCE-DATE-1 fix round 2: remote mode keeps the could-not-decide marker (2026-11-21)

- `RemoteMemory.search` keeps the REST body's top-level `conflict_check` (thread-local), read through the new `RemoteMemory.last_conflict_check()`. `storage.search` in remote mode now sets `last_conflict_check()` from it, as the local path already did. Each row's `conflict` (now carrying undecided pairs) passes through unchanged. Not built: a typed error for the 409 in remote mode (the generic HTTP error still carries the body). Test: `tests/unit/test_search_conflict_strict.py::test_w4_remote_mode_keeps_the_marker_and_the_rows_conflict`.

## Unreleased - BUG-FAIL-IF-CONFLICTED-SOURCE-DATE-1: the local search path carries the could-not-decide marker (2026-11-21)

- Checked, no change needed: `fail_if_conflicted` is already in `storage._ALLOWED` on `origin/main`, so the strict read reaches core and core's `ConflictCheckUndecidedError` and `RecallConflictError` arrive as themselves. What was dropped is the `mark` marker (it rides on a list subclass that `search()` flattens to plain rows).
- New `storage.last_conflict_check()`: core's "could not decide" marker (setting `conflict_check_unsure` at `mark`) from this thread's latest `search()`, unchanged, `None` after any other search.
- Tests: `tests/unit/test_search_conflict_strict.py` (new, real Lite core, no model call). Needs core `fix/conflict-undecided-switch` landed first.
## 2.0.3

## Unreleased - 2.0.3: core and MCP pins move to 2.0.3, the decision view and the decision doors (2026-11-22)

- Core pin `smartmemory-core[lite,wikipedia,typescript]==2.0.3` (was 2.0.2.2), MCP pin `smartmemory-mcp==2.0.3` (was 2.0.2): a rule's history, which rule is live at each site, automatic changes, and the refusal of generic writes to a decision's history. Client range unchanged (`>=2.0.2,<2.1`). REL-2-0-3-CUT-1.

## 2.0.2.2

## Unreleased - 2.0.2.2: core pin moves to the graph-view and first-install patch (2026-11-18)

- The wrapper pins `smartmemory-core[lite,wikipedia,typescript]==2.0.2.2` (REL-2-0-2-PATCH-LAND-1; see core CHANGELOG 2.0.2.2: the graph view loads again for workspaces with links, the hold works from a fresh local install, first-install edges). Nothing else changes: the MCP pin stays `==2.0.2` and the client range stays `>=2.0.2,<2.1`.

## 2.0.2.1

## Unreleased - 2.0.2.1: core pin moves to the approval patch (2026-11-18)

- The wrapper pins `smartmemory-core[lite,wikipedia,typescript]==2.0.2.1`, the 2.0.2 approval patch (BUG-HOLD-INPLACE-EDIT-1; see core CHANGELOG 2.0.2.1). Nothing else changes: the MCP pin stays `==2.0.2` and the client range stays `>=2.0.2,<2.1`.

## 2.0.2

## Unreleased - CLAIMS-BUILD-21: search results name the lanes that found them (2026-11-14)

- Lite search rows (library, daemon `/memory/search`, local MCP) carry `matched_by`, the retrieval lanes that found each result (`["lexical", "semantic"]`), copied from core's `_matched_by` stamp; `null` when core did not record it. Get and list rows gain no key. `sm search` prints `found by: ...` under a result that names its lanes, and `--json` rows carry the field.

## Unreleased - WRAPPER-CONTRACT-130: packaged mirror schema follows mirror contract 1.3.0 (2026-11-15)

- `smartmemory_app/mirror_schema.json` `$defs` are copied from the authoritative mirror contract 1.3.0 (json round-trip, the file keeps its own `$schema` + `$defs` layout). Before, the packaged copy was 1.2.0 plus CLAIMS-20's `DecisionBody` fields, and the drift test was red against the contract.
- Changes are additive: `ErrorCode` gains `PLAN_ENUMERATION_TOO_LARGE` and `PLAN_ENUMERATION_UNAVAILABLE`; `MappingRow` gains optional `applied_lifecycle`; `PlanMember` gains optional `prepared_effects` and `owned_incident_edges` (new defs `PreparedEffect`, `PreparedEffectReference`, `OwnedIncidentEdge`, `PlanControlEndpoint`); `ReviewedMemberState`, `RunReport` and `UnitResult` change descriptions only. No shape the app writes got stricter, so no producer changed.
- The app does not produce or read the plan enumerations, the new error codes or `applied_lifecycle` yet; they are vendored for validation only.
- Tests: the drift pin moves to 1.3.0 and the new hash; `tests/contract/test_mirror_contract_130.py` checks every error code the app raises is a contract code, and that 1.2.0- and 1.3.0-shaped plan members and mapping rows validate while malformed enumerations are refused.

## Unreleased - CLAIMS-20-FIX2: Lite mirror sync keeps who decided (2026-11-14)

- Fix: the packaged mirror schema's `DecisionBody` gains the contract's optional `decided_by` and `recommended_by`. Before, a Lite decision that named who decided or recommended it was refused by local unit validation and never synced. Only `DecisionBody` changed; the other post-1.2.0 contract defs are still not vendored here.

## Unreleased - CLAIMS-02-FIX1: `sm ask` with an LLM goes through core's grounded ask (2026-11-14)

- Fix: the daemon's synthesized `POST /memory/ask` no longer builds its own prompt and model call. Both modes now go through core's `SmartMemory.ask`, so a question with no matching memory answers "No stored record matches this question." without calling a model, an answer that cites none of its evidence is replaced by "The answer could not be tied to a stored record.", and every answer carries `used_evidence_ids` and `grounded`. Needs the core release with CLAIMS-BUILD-02 and CLAIMS-02-FIX1 (lockstep pin).
- `sm ask` prints "Cited records:" under a written answer: each cited record with its type and date. An answer that cites nothing prints no list.
- The store lock is released while the model answers, as before. Error responses are unchanged (coded 502 for a provider failure, the missing-`openai` text, 502 for an empty reply).
- Removed the daemon's own `_ask_relations`, `_ask_prompt`, `_fact_texts`, `_collapse_fields`, `_hit_id` and `_node_label` (core now walks the relations and shows collapsed facts to the model). `_split_answer` is core's `split_answer`.

## 2.0.1

Version bump to 2.0.1, every SmartMemory repo reads the same version (REL-2.0-VERSION-BUMP-2.0.1-1).

- Fix: with no LLM provider (or a local provider with no model), the wrapper's route hold replaced core's `llm_route_available` with a zero-argument function, and core 2.0.1 calls it as `llm_route_available(model)` (`pipeline/model_router.py`), so opening local memory raised `TypeError`. The hold now takes and forwards core's arguments; the tests' route mocks match the call shape (REL-2.0-CUT-1).

## Unreleased - CLI-REPORT-SEND-EMAIL-1: `report --send` takes an optional contact email (2026-11-10)

- `smartmemory report --send` resolves a contact email from `--email`, then the stored `contact_email` (`[smartmemory]` in config.toml, written only after an explicit "remember" yes), then one optional tty prompt. `--no-email`, `--yes` and non-tty input never prompt. The email is sent as `contact_email` and as PostHog `$set.email` (with `$process_person_profile` true, otherwise PostHog drops `$set`) so support can identify the reporter. It is attached after `private_value`, so the redactor is unchanged. `--zip`, `report_exception` and `report_event` never carry an email in their payloads, but they share the install id that `$set.email` is attached to, so after one send with an email, that install's automatic reports can be matched to it in PostHog. Tests: `tests/cli/test_report_send_email.py`.

## Unreleased - REL-2.0-RC2-CLIENT-DEP-1: the wrapper depends on smartmemory-client (2026-11-09)

- `pyproject.toml`: `smartmemory-client>=2.0.0rc1,<2.1` (decision by s1-chat, read back to the owner, reversible before 2.0.0). One `pip install smartmemory==2.0.0rcN` now brings the client too; rc1 needed a second install line. The rc1 lower bound names a pre-release, so pip admits 2.0.0rcN without `--pre`, and `<2.1` keeps the client on the 2.0 line.

## Unreleased - REL-2.0-VERSION-BUMP-1: version 2.0.0 (2026-11-08)

- Version set to 2.0.0 on the 2.0 branch (wrapper pins `smartmemory-core==2.0.0` and `smartmemory-mcp==2.0.0`). No tag, no publish (D-0138).

## Unreleased - CORE-2.0-OPENAI3-PIN-1 (2026-11-08)

- Cap `openai` below 3 (`openai>=1.0.0,<3`). openai 3.x builds on httpx2, which core's `destination_pin.py` refuses by design, so Groq calls failed closed on a fresh install. Test `tests/unit/test_openai_dependency_cap.py` asserts the bound.

## Unreleased - MCP-2.0-DHRUV-SUPERSESSION-LABEL-TWIN-1 fix r1 (2026-11-08)

- Native Lite recall (`format_recall_lines`) renders ` [replaces <id8>]` after the `[mem:<id>]` tag when an item carries `via_supersession_of` (top level, attribute or metadata). Same text as `smartmemory_mcp.result_labels.supersession_label`, copied because the pinned MCP release has no such module; a parity row on each side asserts it.

## Unreleased - WRAPPER-2.0-WORKSPACE-PARTIAL-TEST-ROW-1 (2026-11-07)

- Give the workspace partial recall test its own matching candidates so it exercises a spent scan budget while preserving the shared seed and strict assertions.
- The workspace partial row now also expects `complete` (CHANGELOG U5.21: a spent scan budget reports `complete` False), and the refusal test creates `sm2_intake` with `IF NOT EXISTS` since core creates it at construction when `sm2_save_local_admission` is ON.

## Unreleased - D-0139 gate rollback: RECALL-CONFLICT-FLAG-1 (2026-11-07)
## Unreleased - RECALL-CONFLICT-FLAG-1 D-0139 dependency repair

- Revalidate the restored adapter against its fixed core dependency and retain its typed conflict evidence boundary.

## Unreleased - D-0139 gate rollback: SM-HOOKS-2-0-1 (2026-11-07)

- Exclude the side-branch merge after its paired gate introduced a failure. Earlier entries remain as history. See REL-2.0-MERGE-D0139-1/gates/smart-memory-bisection.json.

# Changelog — smartmemory

## Unreleased - RECALL-CONFLICT-FLAG-1

- Forward strict conflict reads through the local search allowlist used by MCP.
## Unreleased - DOC-2.0-PARITY-R5B-NOTES-1 (2026-11-06)

- Lite access counts now track public retrievals. Internal ingestion lookups no longer increment `access_count` or refresh `last_accessed`. Wildcard search now records returned items through core search. Returned get and search counters show the value before the current read, so fresh saves can show lower counts than 1.5. See core CHANGELOG SEC-PROPS-FIELD-1 (2026-10-12), fixes r1 and r2.

## Unreleased

- LITE-2.0-SPAWN-SAFEPATH-ADJACENT-1: Tour, offline diagnostics, and update subprocesses use Python safe-path mode and an explicit resolved working directory so modules in the caller directory cannot shadow child imports.
- LITE-2.0-WORKER-SPAWN-SAFEPATH-1: Start the on-demand Lite worker with Python safe-path mode and the resolved data directory as its working directory, preventing imports from the caller's directory. Preserve both protections in worker-spawn regression tests.
- LITE-2.0-WORKGRAPH-WRAPPER-RED-1: verify Lite deferred work in the admitted receipt queue introduced by the 2.0 cutover, alongside the legacy rollback queue. Keep real SQLite coverage of keyless saves, re-extraction and cross-process worker completion.

- DRIFT-V3-DHRUV-BOUNDARIES-1: preserve dated and scoped search forwarding, warn when unknown options or options unsupported by an older core are dropped, and never retry a failed core search.

- fix(storage), SM-SCOPED-VALIDITY-1 U11: preserve `business_scope` and `valid_at` through local and remote search adapters, including independent transaction-time queries and core validation errors. Retain the live facade census for `manual_scan` and `exclude_speculative`. Real Lite tests cover site rollout boundaries, sponsor fallback, predecessor selection and schedule correction.
- fix, LITE-2.0-RECALL-DEADLINE-TWIN-1: daemon orient and recall now pass their read-phase deadline into lifecycle work. Recall stops starting new fetch rounds after that deadline, preserves partial coverage, and logs one WARNING naming the candidates cut by the deadline. Ports the missing handoff from release 1.5.38 (`bcec3f923d89`) while retaining the existing 2.0 fetch bounds and workspace IDs.

- test, LITE-2.0-RUNNER-GIT-SKIP-1: the three git-dependent tests in `tests/unit/test_workspace_id_worktree.py` skip when no `git` binary is on PATH (the runner image has none, OPS-RUNNER-IMAGE-GIT-1); the lander runs them locally until after 2.0. Test markers only.
- FWD-MERGE-4 (2026-11-04): main forward-merged into 2.0 again (main's 2026-10-18 to 2026-10-30 work: wrapper releases 1.5.28 to 1.5.31, incremental and costless transcript capture with release-held and requeue, the daemon port finder, the lifecycle read pool, hook install that never overwrites a locally modified hook, the live-host connect guard for tests). Where both lines fixed the same thing, the merge keeps the stricter rule:
  - Transcript capture asks for AI through one gate, `capture_queue.capture_llm_opted_in`. Either switch opts in (`SMARTMEMORY_CAPTURE_LLM=1` from 2.0, or main's per-source `SMARTMEMORY_INGEST_AI_SUMMARY=claude_code_transcript`), and the 2.0 provider rule still applies to both: with `llm_provider` none, or any provider other than groq, capture makes no LLM call. Skipped session lessons are recorded as `lessons_skipped` (main), not as a degradation, so an unchanged transcript is never re-imported just to retry them.
  - The same decision governs core's transcript chunk summary. Core reads `SMARTMEMORY_INGEST_AI_SUMMARY` itself and would call the configured LLM for the summary, so when capture makes no LLM call (provider none or not groq, or offline) the capture worker takes the transcript kind out of that switch, logs a WARNING and stores the extractive summary.
  - Hook recall and orient keep 2.0's read-gate accounting and also pass `manual_scan=False` (main), and they run on main's separate read pool with its time cap. The hook write routes keep 2.0's strict write, so a lost write still answers an error instead of `ok`.
  - `sm ask --help` says "Default: 8." in the `--limit` help (main) instead of Click's `[default: 8; x>=1]`, so every command's help passes main's no-semicolon rule on 2.0 too.
  - The crash reporter's under-pytest check (main) reads `sys.modules` by a constant key, so 2.0's `storage.ingest` consumer census can read the module. Behavior is unchanged.
- fix(recall), performance, LITE-RECALL-WIDEN-UNBOUNDED-1: a recall whose filters drop most candidates (for example a workspace with few memories in a large store) no longer doubles its fetch without end. Widening stops at `max(first fetch, 16, SMARTMEMORY_RECALL_WIDEN_FACTOR x requested)` (factor 8 by default; a bad value logs a WARNING and uses 8), logs a `recall shortfall` WARNING naming the fetch size and reason, and marks the result partial (`fetch_bound`, the stopped text starts with `ceiling: ` when this bound is tighter than the gate bound). A caller-supplied `deadline` is checked before the first round and each later one (and before the snapshot and decision lookups); orient starts neither its rules card nor its patterns recall once it has passed. On a synthetic 384,086-row store the hook-shaped recall went from a 120 s timeout to 5.2 s (with core's created_at index).
- fix(workspace), same unit: a linked git worktree now gets the same workspace id as its main checkout (`derive_workspace_id` resolves the common git dir in the same single `git rev-parse` call), so memories are shared across worktrees of one repo. A plain checkout, a subdirectory, a symlink, a non-git directory, a submodule and a bare repo's worktree keep their old ids. Memories stored earlier under a worktree's own id are no longer recalled from that worktree.
- test, same unit: `tests/unit/test_recall_widen_bound.py` (an expired deadline starts no lookup or fetch; orient skips its patterns recall after it), `tests/unit/test_workspace_id_worktree.py`; `tests/unit/test_gated_output_wrapper.py` pins the widen factor high so its rows keep testing the 200 gate bound (setup only).

- LITE-LOOPBACK-HOST-GATE-1 (security, user-visible, 2026-11-03): fix(daemon): a web page can no longer read, change or delete local memories through the Lite daemon (twin of 1.5.37). Before, DNS rebinding let any site read `/memory/graph/full` and delete or edit every memory, and a simple cross-site POST could start `/memory/reindex` or `/memory/reextract`. A new root middleware (`smartmemory_app/loopback_gate.py`), registered so it runs before every route, the `/memory` and `/lifecycle` APIs and the viewer page, answers 403 to any Host other than `localhost`, `127.0.0.1` or `[::1]` (no port or the daemon's own port), and to any POST, PUT, PATCH or DELETE (and any WebSocket handshake) whose `Origin` is not the daemon's own page (`Origin: null` included). No `Origin` still passes (CLI, hooks, TUI, Obsidian plugin). Each refusal logs one rate-limited WARNING. Tests: `tests/unit/test_loopback_gate.py`. Existing tests that addressed the daemon as `testserver` now use `localhost`. Cross-site GETs are refused too: a request carrying `Sec-Fetch-Site: cross-site` or `same-site` gets the same 403 on every method (unless its `Origin` is the daemon's own page or Obsidian's), and a foreign or `null` `Origin` is refused on GET as well, so a page can no longer make `GET /memory/recall` write the hook trace; a Host port longer than 5 digits or above 65535 gets the 403 instead of a server error.
- docs (DOCS-COREF-EXTRA-1): README documents the optional coreference install, `pip install "smartmemory-core[coreference]"` (the wrapper defines no extra of its own): resolves he/she/it on save, downloads a model on first use, not part of the default Lite install (OWNER D-0035). No code or packaging change.

- `sm clear` now works while the daemon is running (WRAPPER-2.0-CLEAR-UNDER-DAEMON-PORT-1, port of main CLI-CLEAR-DAEMON-1): it stops the daemon and its worker, clears the store in process, and restarts what it stopped. Before, it always answered "Store reset refused: live owners: .worker.pid, daemon.pid" because the daemon's own `/memory/clear` refused its own pid files. The refusal text no longer says to stop first when `sm clear` has already done that. The `sm doctor` AccessDenied port-row hunk was not taken.
- ci, CI-2.0-MANUAL-ONLY-SWEEP-1 (2.0 port of main GH-ACTIONS-MANUAL-1, owner policy 2026-10-29): the Actions workflow triggers on this line are `workflow_dispatch` only (no push or pull_request triggers). Workflow trigger blocks only, no job body change.

- `sm setup` no longer prints your provider key (WRAPPER-2.0-SETUP-KEY-MASK-PORT-1, port of main d12e6cec and 86701dbb). When it cannot write your shell profile it now says `export GROQ_API_KEY="<your key>"` instead of the real key, error text masks the exact key in plain, JSON-escaped and URL-quoted forms, the saved-key prompt shows only the last four characters, and both key prompts hide what you type.
- CORE-2.0-VISIBILITY-GATE-ALWAYS-ON-1 (tenancy, 2026-10-31, owner decision): the read visibility gate is always on. `smartmemory_app/storage.py` no longer reads `sm2_search_visibility_gate`: wildcard search always lists through core's gated enumeration (the snapshot-scan `_list_all_memories` arm is deleted), `_gated_fetch_cap()` always returns the bound, and recall/orient always carry the lost-context reasons. `recall_format._core_already_logged` no longer probes the switch. The OFF-arm rows in `tests/unit/test_gated_output_wrapper.py` and `test_read_status_wrapper.py` are deleted (arm retired by owner decision); `test_storage.py` patches `_core_wildcard_rows`. Needs the core `wk/CORE-2.0-VISIBILITY-GATE-ALWAYS-ON-1` change.
- test, WRAPPER-2.0-LLM-PROVIDER-ROUTE-PORT-1 fix r1: the same set-then-delete fix for `LLM_PROVIDER` and friends in `tests/unit/test_rules_card.py`, `tests/unit/test_lesson_lifecycle_live.py` and `tests/unit/test_worker_upgrade.py`, so no test file leaves an LLM env var behind for the files after it.
- test, WRAPPER-2.0-LLM-PROVIDER-ROUTE-PORT-1 fix r2: the Claude Agent SDK rows in `tests/unit/test_llm_provider_route_guard.py` fake `ClaudeAgentOptions`, so they pass with and without `claude_agent_sdk` installed.
- test, WRAPPER-2.0-LLM-PROVIDER-ROUTE-PORT-1 fix r1: `tests/unit/test_session_lessons.py` `lesson_env` sets then deletes `LLM_PROVIDER`, `LLM_API_KEY` and `OPENAI_BASE_URL`, so the values `session_lessons` writes into `os.environ` are removed at teardown (an absent name deleted with `raising=False` was never restored, and `LLM_PROVIDER=groq` leaked into the doctor rows that run after it).
- WRAPPER-2.0-LLM-PROVIDER-ROUTE-PORT-1 fix r1 (privacy, 2026-10-31, review r1 H1 + M1 + fold-ins): fix(llm): the send guard is now an allowlist of normalized hosts, not a denylist. A cloud provider reaches only its own host(s) from the one provider table (`config.LLM_PROVIDER_TABLE` gained a hosts column: groq `api.groq.com`, openai `api.openai.com` and its `us.`/`eu.` data-residency hosts, gemini `generativelanguage.googleapis.com`, anthropic and SDK-less claude-agent `api.anthropic.com` only when core has the Anthropic route); a local server (ollama, lmstudio) reaches only loopback or its `llm_base_url` host; an unknown provider reaches loopback only. Hosts are lowercased, stripped of userinfo, port and one trailing dot, then compared exactly (`llm_errors.normalized_host`, `refused_host`). Before, an `OPENAI_BASE_URL` naming any other host (a proxy, OpenAI's trailing-dot or regional host, Vertex) received memory text with the OpenAI key whatever provider was picked, and a local provider silently inherited it. Every refusal sends nothing, logs a WARNING and names `OPENAI_BASE_URL` and the remedy when that was the source. A local or unknown provider's call carries the local placeholder key, never an inherited cloud key, and no guarded call carries another provider's ambient key (`storage._bearer_for`). `sm ask` and the tour now tell an `anthropic` or SDK-less `claude-agent` user on a core without the Anthropic route to install the Claude Agent SDK or pick another provider, and no longer name `api.anthropic.com` as the endpoint (`LlmFailure` keeps the refused target). An explicitly set `llm_provider none` (in the config file or `SMARTMEMORY_LLM_PROVIDER`) now beats a leftover `llm_model` or `llm_base_url`: no LLM, zero requests; only a config with no `llm_provider` at all keeps the old "a model turns the LLM on" rule. `sm config llm_provider none` also clears `llm_model` and `llm_base_url`. Tests: `tests/unit/test_llm_provider_route_guard.py` (base-URL table with the reviewer's 15 probe hosts x groq/anthropic/ollama/unknown, normalization and look-alike rows, over-block rows, bearer-by-name on every row, ask refusal rows, explicit-none rows).
- test, WRAPPER-2.0-LLM-PROVIDER-ROUTE-PORT-1 (main 8271d353 test edit): `tests/cli/test_f1_help_hops.py` keys the keyless-notice row with the selected provider's own key (`GROQ_API_KEY` for groq), since only that key counts as keyed now.
- test, WRAPPER-2.0-LLM-PROVIDER-ROUTE-PORT-1: the acceptance rows for `anthropic` and SDK-less `claude-agent` on a core without the Anthropic route also assert where the refused call was headed (the OpenAI client, for the pinned Claude model), so dropping the model pin turns them red even though the guard still refuses the call.
- WRAPPER-2.0-LLM-PROVIDER-ROUTE-PORT-1 (privacy, 2026-10-31, port of main 8271d353188a, CLI-DAEMON-KEY-PRECEDENCE-1): fix(daemon): the daemon loads only the selected provider's key at boot (`config.load_llm_keys_from_stores`: env, then keychain, then shell profile), never every stored key, so a stale key for another provider can never be loaded or sent. A selected key found nowhere logs a WARNING naming it. `llm_key_present` and preflight count only the selected provider's key. Unsupported provider names (deepseek on 2.0) keep the old load-everything behaviour. Tests: `tests/unit/test_daemon_key_precedence.py` (ported from main, plus daemon-boot rows driving `viewer_server.main` against keychain and `~/.zshrc` stand-ins holding three providers' keys).
- WRAPPER-2.0-LLM-PROVIDER-ROUTE-PORT-1 (privacy, 2026-10-31, port of main 1317930b97cb + cd4c564bf2e6, CLI-PROVIDER-ROUTE-1): fix(llm): an LLM call goes only to the provider you picked. One provider table (`config.LLM_PROVIDER_TABLE`) now feeds setup, the TUI, `sm config`, doctor and the model pin, so `anthropic` pins `claude-haiku-4-5-20251001` and `claude-agent` pins `sonnet` instead of letting core choose a model by whichever key is ambient (before, `anthropic` with a Groq, Gemini or OpenAI key around sent memory text to that provider). New send guard (`storage._guard_llm_route`, installed by `apply_runtime_config` and the capture worker) wraps core's `call_openai_chat` and `_call_claude_agent`: a call bound for another known provider's endpoint is refused with a WARNING and nothing is sent (`LlmRouteRefused`, failure code `llm_route_unresolved`). Core 2.0 lacks main's Anthropic route (core 7d792b92), so on it `anthropic` and SDK-less `claude-agent` calls are refused rather than sent to api.openai.com, and `sm doctor` FAILs naming why. The guard also refuses core's extractor sending a `llama*` model to Groq while a local provider is picked. The capture LLM opt-in (`SMARTMEMORY_CAPTURE_LLM=1`) is honoured only with `llm_provider = "groq"` (its pipeline is Groq-only). Doctor: an unsupported provider is FAIL, an SDK-less `claude-agent` with no `ANTHROPIC_API_KEY` is FAIL with the install line, and a core with the Anthropic route shows `endpoint https://api.anthropic.com/v1/`. Tests: `tests/unit/test_llm_provider_route_guard.py` (new, every provider x every wrapper LLM path with the other providers' keys ambient), `tests/cli/test_provider_route_table.py` (ported from main, behind the guard), doctor and ask-failure rows.
- WRAPPER-2.0-LLM-PROVIDER-NONE-PORT-1 fix r1 (privacy, 2026-10-31): fix(worker): every work-graph worker the wrapper causes to start is now the wrapper's held entry (`python -m smartmemory_app.worker_entry --data-dir <d> --idle-exit 300`), never core's `python -m smartmemory.cli worker run`. Core's worker never runs the wrapper's provider config, so LLM extraction queued while a provider was set, followed by a switch to `llm_provider none`, was later sent to whatever key or `OPENAI_BASE_URL` was in the environment when an in-process save (`sm add` with the daemon down, the MCP local backend, the capture worker) started it (review probe: 4 requests carrying the note text). `storage.apply_runtime_config` and the capture worker point core's `spawn_worker_if_idle` at `worker_entry.spawn_worker_if_idle` (same lock, log and idle exit), and `sm worker requeue-dead` calls it directly. `worker_entry` takes `--idle-exit` (default 0, as before). Test: `tests/unit/test_llm_provider_none_hold.py` adds a spawn-argv table (core spawner after the hold, wrapper store, capture store, requeue-dead, a groq row), a groq control where the spawned entry still extracts, and the review probe end to end in real processes (queued under openai, switched to none, real `sm add`: 0 listener requests, the box dead `no_llm_route`).
- WRAPPER-2.0-LLM-PROVIDER-NONE-PORT-1 (privacy, 2026-10-31, port of CLI-TOUR-LLM-ROUTE-1 from main): fix(llm): provider `none` (the default) now means no LLM at all. Before, a provider key exported in the shell that started the daemon (for example `OPENAI_API_KEY` or `GROQ_API_KEY`), an `OPENAI_BASE_URL` or an importable Claude Agent SDK was used even with `llm_provider none`, so `sm ask`, the tour, Lite save extraction, re-extraction and the work-graph worker could send your text to that provider. Now the route resolver answers no and every core send function refuses before sending, in the daemon, the workers and the transcript-capture worker (where `SMARTMEMORY_CAPTURE_LLM=1` is ignored while the provider is `none`). Nothing is sent until you run `sm setup` or `sm config llm_provider <provider>`. `sm ask`, `sm tour` and `sm doctor` give plain messages with a code and the fix (missing key, rejected key, no LLM configured) instead of a raw provider error, and `sm doctor` no longer fails its LLM row with a `step=` TypeError.
- test, WRAPPER-2.0-LLM-PROVIDER-NONE-PORT-1: main's CLI-TOUR-LLM-ROUTE-1 rows ported to 2.0 (`tests/unit/test_llm_route_messages.py` new; doctor, keyless-disclosure, ask-failure, local_api, work-graph, preflight, f1-hops and remote rows that mean "LLM on" now set a groq config, and provider-none text is pinned).
- test, WRAPPER-2.0-LLM-PROVIDER-NONE-PORT-1: `tests/unit/test_llm_provider_none_hold.py`, one row per wrapper path (sm ask, daemon ask, tour ask, daemon ingest, in-process sm add, launch event, hook consumer, core call_llm, work-graph worker, re-extraction, capture worker) times three ambient routes (provider keys, OPENAI_BASE_URL, an importable Claude Agent SDK): provider none reaches no httpx transport, socket or SDK and no Lite save asks for LLM work. Five groq rows show a configured provider still routes.
- test, WRAPPER-2.0-LLM-PROVIDER-NONE-PORT-1: tests that exercise the capture LLM opt-in now also pick Groq in the config (`tests/_capture_llm.py` `opt_in_capture_llm`), because `SMARTMEMORY_CAPTURE_LLM=1` alone no longer reaches an LLM under the default `llm_provider = "none"`; the keyed row of `test_local_memory_disables_entity_grounding_by_default` picks Groq for the same reason. Setup only, no assertion changed.
- WRAPPER-2.0-LITE-BIND-BILLING-MODE-1 (user-visible, 2026-10-28): fix(billing): every Lite process entry binds the billing mode `local`. Core reads an unset `SMARTMEMORY_BILLING_MODE` as `enforce`, so once the meter reads the mode a Lite install that never set it would refuse every platform-keyed call. `smartmemory_app/billing_mode.py` is the one call (core's `bind_local_mode_for_lite`, `setdefault`: an explicit value wins and a hosted `enforce` stays `enforce`), made at the top of `cli.main` (console scripts `smartmemory` and `sm`, `python -m smartmemory_app`), `viewer_server.main` (the daemon, launchd, the tour's child), `worker_entry.main` (the worker, launchd) and a new `capture_worker.main` (`-m smartmemory_app.capture_worker`). Not bound, by design: `storage.get_memory` and the other library factories (a hosted process may import them), `diagnostic_worker` (offline child that never resolves the mode, env inherited) and the retired `enrichment_worker`. Test: `tests/unit/test_lite_bind_billing_mode.py` (per-entry rows, a hosted/explicit guard table, a real child interpreter, and an inventory row that fails when a new entry has no bind decision); `tests/conftest.py` restores the env var after each test.
- CLI-2.0-SEARCH-FACT-COLLAPSE-1 (user-visible, 2026-10-27, port of CLI-SEARCH-FACT-COLLAPSE-1 from main): fix(cli): `sm search` and `sm ask` rank source memories, not rows. A memory and the facts extracted from it came back as separate results, so on a small Lite store one memory's facts could fill 3 to 5 of the 5 slots and push a second memory out (49 of 110 top-5 slots were `[fact]` rows across the tester stores). The daemon now fetches deeper, groups rows under the memory that produced them (`metadata.source_item`, core `CLI-SEARCH-FACT-COLLAPSE-1`), ranks a memory by its best row, returns one row per memory and nests its matching facts (at most 3) under `children`, with a `collapse` block that says whether the memory matched itself, was promoted by a fact, or could not be read. A fact whose memory did not match on its own text promotes that memory, read through the scoped `get`. `--since/--until` drop rows before grouping. A fact with no `source_item` (stored before facts recorded it) stays its own row and logs one WARNING with the count. `sm search` prints each memory once with its facts indented under it, `--json` carries the additive `children` and `collapse` fields, and `POST /search` takes `collapse: "none"` for the old one-row-per-fact layout. `sm ask` evidence is one item per memory with its facts nested, and `--limit` now defaults to 8 (was 5), counted in memories. This does not make `sm ask` retrieve a memory whose wording shares nothing with the question ("who signed off" vs "approved by"): that is a separate retrieval fix.
  - 2.0 multi-source facts: a 2.0 fact edge can have several producers (G22 `source_items`), and core now copies the list onto the row as `metadata.source_items` with `source_item` = its last entry (core `CLI-2.0-SEARCH-FACT-COLLAPSE-1`). `collapse_to_parents` groups in two passes: it first collects the in-window memory ids in the pool, then puts each fact under the first of its `source_items` already in the pool, else under `source_item` (the most recent producer), promoted by the scoped `get`. A row with only `source_item` groups exactly as on 1.5. `sm ask --limit` keeps `show_default=True` on 2.0 (shows 8).
- test, CLI-2.0-SEARCH-FACT-COLLAPSE-1: `tests/cli/test_search_fact_collapse.py` from main, its rows unchanged, plus four rows in the same table: first producer already in the pool, none in the pool goes to the most recent, a scalar-only `source_item` grouped as on 1.5, and a seeded two-producer edge through `POST /search` on a real Lite store. `tests/cli/test_remote_commands.py::test_local_ask_unchanged` expects the new `limit: 8`.
- WRAPPER-2.0-RECEIPT-COLLAPSE-1 (2026-10-26, Urgency: user-visible): fix(storage): adds `storage.ingest_with_receipt`, the receipt doorway of `ingest`. It runs the same save and returns a `save_return.SaveReturn`: on core's receipt arm the subject id plus the wire receipt and its one-line summary, on the legacy arm exactly what `ingest` returns with `receipt` None (none is made up); hosted mode is `ingest`'s hosted return. `storage.ingest` is unchanged for its callers (CLI `sm add`, local API, lifecycle hooks): a receipt still reads there as its id string (U4.32, deliberate). Before, MCP `memory_save` on Lite went through `ingest`, so it answered `receipt: None` although core produced a receipt. `ingest` is now `_ingest_raw` (the save, under the write lock) plus `_legacy_ingest_view` (the legacy read, after the lock is released).
- DOCS-CLI-ZSH-DOLLAR-QUOTES-1 (user-visible, 2026-10-27): docs(readme): the first-run section tells people to single-quote `sm add` text that contains a dollar sign, because the shell expands `$48` inside double quotes (an external tester's `sm add "cost was $48 against $19"` stored "cost was  against"). Not a CLI bug. Test: `tests/unit/test_readme_dollar_quote_tip.py`, a 3-row table. Quickstart page: smart-memory-docs 6bb3cb0d.
- CLI-RECALL-EMPTY-STATE-1 (user-visible, 2026-10-27): fix(cli): `sm recall` with zero matches now says so. It printed only the scope line and nothing else, so a query that matched nothing looked like a hang or a bug. It now writes `No results. Try different words, or `sm search "<query>"`.` to stderr, and stdout stays empty because recall runs as a hook whose stdout feeds a model prompt. A recall that returns context is unchanged. Test: `tests/cli/test_recall_empty_state.py` (4 rows: daemon and in-process path, empty and non-empty).
- CLI-UNTIL-FORMAT-ERROR-1 (user-visible, 2026-10-27): fix(cli): a bad `sm search --since/--until` value now names its option and the accepted forms, and exits 2. Before, `--until garbage` printed `Invalid until: ... expected ISO-8601 timestamp` and exited 1, and an unquoted `--until 2026-10-26 21:11:00 query` was refused with "Multiple QUERY words", which blamed the query. `--since` and `--until` now fold an unquoted `DATE TIME` into one value (`SearchCommand` in `add_options.py`), so the space form parses, quoted or not. The help says what the filter reads: ISO-8601 with Z or an offset, or a relative duration (7d, 24h, 30m), and a time without an offset is read as UTC (unchanged behaviour, now documented). Test: `tests/cli/test_search_time_options.py`, one 14-row table (accepted forms, refusals, inverted window) plus a help row.
- test, CLI-SEARCH-PROPERTY-FILTER-FLAGS-1 (2026-10-27): `sm search --project X` and `--domain X` filter local results, before or after the query, with `--top-k` and `--until`, and a value that matches nothing prints `No results.`. The tester's `Error: Unsupported property option or missing value: <value>` on 1.5.30 came from the old hand-rolled flag scan in `cli.py` (line 164 at c168dee), which CLI-SEARCH-PROP-ORDER-1 (296af87) replaced; this unit adds the end-to-end proof. Test: `tests/cli/test_search_property_filter.py`, an 8-row table through the real `storage.search` post-filter. Test only.
- HOOK-CONSUMER-SCAN-1 (2026-10-26): fix(daemon): `/health` never waits on the store. The memory count of a Lite SQLite file is read on a read-only connection (WAL readers do not wait on a writer) that takes neither `backend._lock` nor the viewer's `_rw_lock`, and the three store-touching fields (count, re-extract offer, work status) each run in a single-flight helper thread that `/health` waits on for at most 0.1 s. Past that it answers `status: ok` with the last value (or `-1` / `null`), names the field in a new `stale` list and logs one WARNING a minute. Before, a multi-second store query held the lock and `/health` waited it out (a 6,586 ms probe was measured). Tests: `tests/unit/test_health_store_lock.py`.
- HOOK-CONSUMER-SCAN-1 (2026-10-26): fix(hooks): the hook consumer no longer rescans a large queue it cannot claim from. With every slot busy the loop skips `adopt_spill` and the queue scan and just waits for a job to finish or a stop, and `capture_queue.hook_jobs` caches each parsed record by `(path, mtime_ns, size)`, so a scan with a free slot parses only new or changed files and drops entries for files that are gone. `queued_ns` order, `not_before` and the one-job-per-session rule are unchanged, and a record whose session comes from a payload that is not there yet is never cached. Measured on 9,000 synthetic records: 0.68-0.76 s CPU per scan before, 0.10-0.11 s warm after (the diagnosis measured 0.74-0.91 s to 0.16 s on the real queue). Tests: `tests/unit/test_hook_consumer_scan.py`.
- HOOK-CONSUMER-WARMUP-STORE-GATE-FU-1 (2026-10-26): fix(daemon): shutdown no longer closes the store under the startup thread. The warmup now holds `store_in_use()` while it opens the store and while the re-extraction notice walks it (`reextract_offer` -> `plan_reextract` -> `get_all_nodes_scoped`), so a stop during that scan leaves the connection open instead of closing it under the running statement (the review's repro: closed under the scan, then `sqlite3.ProgrammingError: Cannot operate on a closed database`). Once shutdown has begun no store is opened or published: `get_memory()` refuses to construct one (`StoreClosingError`), a store whose construction finishes after shutdown began is closed by the thread that built it and never published, and warmup stops with a WARNING (no crash report). The atexit close shuts the gate under the same lock as its user count, so no store user can start between the check and the close. Test: `tests/unit/test_warmup_store_gate.py` (5 rows: startup scan on a real SQLite store, mid-construction, late open, late `get_memory`, exit-time close).
- HOOK-CONSUMER-SHUTDOWN-RACE-1 (2026-10-26): fix(daemon): a mid-drain stop no longer closes the store under a running hook job (measured: 2 of 6 SIGTERMs on a real store copy died with SIGSEGV in `sqlite.py` `execute`, one at 6.3 s, past launchd's 5 s). Work that can outlive uvicorn's drain now holds the store through `storage.store_in_use()`: hook consumer jobs and the `/lifecycle` phase pool (uvicorn 0.53 returns from `server.run()` while sync-route and `run_in_executor` threads still run). Cleanup closes the store only once the consumer thread has stopped and no gated work runs (`close_store_when_idle`, 0.25 s wait); otherwise the daemon exits with the store left open, the uncommitted write rolls back and the job stays in `running/`. The atexit close is gated the same way. A daemon stop during a job, and a lost store write lock (`StoreBusyError`), no longer use the job's failure budget: the consumer records the jobs a stop leaves running in `hook-queue/interrupted.json` and recovery requeues those without an attempt; both kinds get up to 40 free retries (`SMARTMEMORY_HOOK_MAX_FREE_RETRIES`, about 55 minutes of continuous lock loss), after which they count as failures again. Test: `tests/unit/test_consumer_shutdown_race.py` (3 shutdown rows, 7 attempt-budget rows).
- HOOK-CONSUMER-SHUTDOWN-RACE-1 round 2 (2026-10-26): fix(daemon): sync HTTP routes hold the store too. Every sync route of the `/memory` app (list, get, ingest, search, update, delete, ...) runs inside `store_in_use()` on the worker thread that executes it (`local_api._StoreGatedRoute`), and `/health` holds it around its node count and re-extract notice, so a slow request that outlives uvicorn's 1.5 s drain can no longer have the store closed under it; a request that arrives once the close has begun gets 503 and touches nothing. The gate is taken in the thread, not around the awaited handler, because uvicorn cancels the request task while the thread keeps running. fix(hooks): a daemon stop no longer uses an attempt when the consumer thread is still inside a backlog scan at the bound: measured on a real store copy (9.2K queued records), 2 of 3 mid-drain stops left no `interrupted.json` and the next start counted the in-flight jobs as failures. `DaemonConsumer.stop()` now names the `running/` jobs in the marker itself when the join times out (only while `worker.pid` names this process), the consumer skips the backlog scan while every slot is busy, and a stop seen mid-scan starts no new job. Tests: `tests/unit/test_consumer_shutdown_race.py` gains a 5-row route table and a 2-row stop-marker table. `tests/conftest.py` reopens the store gate after every test: a test that runs `viewer_server.main()` in-process left it closed, and since round 1 a later `test_health_during_slow_write` in the same xdist worker waited forever for a lifecycle phase that was refused.
- test, HOOK-INGEST-READ-BUGS-1 (2026-10-26): `tests/integration/test_hook_ingest_read_bugs.py`, one 5-row table on a real Lite store pinning, per writer (observe, learn, distill, `sm add`, a semantic non-hook fact), the stored `memory_type`, origin, whether the pipeline planned work, and whether core's auto-challenge ran (hook notes: never; semantic user fact: still). The wrapper deliberately keeps passing the type through `context` at `storage.ingest`: passing `memory_type=` to core moves distill (`pending`) onto core's pending bypass and drops its pipeline (measured: pipeline planned False). Fix itself is in core (this unit's core commits).
- DAEMON-WARMUP-SIGNAL-RACE-FU-1 (2026-10-26): fix(daemon): warmup no longer publishes hooks or starts the hook queue consumer in the up-to-50 ms window after uvicorn has handled SIGTERM. The hook-sync, consumer-start and post-warm guards read the serving server's `should_exit` (set by the signal handler itself) as well as `_shutdown_requested` (relayed by the stop watcher). The signal handlers are unchanged and take no lock. `tests/unit/test_daemon_warmup_shutdown.py` gains three rows that release a parked warmup the instant `should_exit` is set (warming, inside hook sync, between hook sync and consumer start). DAEMON-WARMUP-WARNING-PROSE-FU-1: the four daemon hook warnings in `viewer_server.py` lose their semicolons.
- fix(daemon): SIGTERM during warmup no longer leaves hooks queue-only with no consumer, stale pid files and an unclosed store (DAEMON-WARMUP-SHUTDOWN-1). uvicorn re-raises SIGTERM after it drains, and with the default handler that killed the process before `_cleanup` ran, so on every SIGTERM the hook consumer was never stopped, the store never flushed or closed, and `daemon.pid` and `hook-queue/worker.pid` stayed behind; the old comment said atexit covered it. `_run_until_stopped` now installs a flag-only SIGTERM handler that uvicorn restores before its re-raise, runs cleanup, then re-raises SIGTERM with the previous handler so the exit status is unchanged. A shutdown flag, set by the stop watcher as soon as uvicorn sees SIGTERM or a stop request and by cleanup under `_hook_lifecycle_lock`, stops warmup from syncing hooks or starting the consumer once shutdown began (each skip logs a WARNING; hook writes wait on disk for the next start). Shutdown is bounded for launchd's 5 s SIGKILL window: in-flight requests get 1.5 s (`timeout_graceful_shutdown`; an SSE stream or a held hook call used to keep uvicorn waiting until SIGKILL) and the consumer 1.5 s (was 30 s; jobs still running stay in `running/` and are retried on the next start). Measured in the test: SIGTERM to exit 1.7 s with the store close stubbed. Test: `tests/unit/test_daemon_warmup_shutdown.py` runs the real `main()` and uvicorn in a child process with a request held open and sends SIGTERM at three warmup stages (warming, hooks synced, consumer running); on the old code all three rows were SIGKILLed after 5 s with the store unclosed and pid files left.

### HOOK-WRITE-QUEUE-SPILL-REQUEUE-FU-1 (2026-10-26)

- fix(hooks): `sm lifecycle requeue-hooks` now requeues an adopted spill job that reached `dead/` (HOOK-WRITE-QUEUE-SPILL-REQUEUE-FU-1). It skipped every file named `spill-*`, but `_adopt_one` names each valid adopted job `spill-<stamp>-<pid>.<phase>.json`, so those jobs stayed dead after the store came back, through both `--name` and bulk requeue (the command reported "skipped" and exited 0). Requeue now reads the record: a `spill-*` file with a `spill` field and a `payload_path` is a job and requeues like any other (attempt count and error reset, `queued_ns` kept so its order holds); a raw envelope dead-lettered as malformed is still skipped. Table test `tests/unit/test_capture_queue.py::test_requeue_adopted_spill_jobs_table`.

### HOOK-WRITE-QUEUE-REMOTE-EXIT-FU-1 (2026-10-26)

- fix(hooks): in remote mode the last observe, learn or distill job no longer waits forever when the remote drainer exits while the hook is still reading its payload (HOOK-WRITE-QUEUE-REMOTE-EXIT-FU-1). The hooks read `worker.pid` once, before stdin, and reused that value after publishing the job to decide whether to start a drainer. A drainer that cleared its pid, rescanned an empty queue and exited during that window left the new job queued with no drainer and no WARNING until another hook fired. The hooks now read and check `worker.pid` again after the publish (`live_consumer` in `smartmemory_app/hooks/{observe,learn,distill}.sh`), which closes the handshake: the drainer clears its pid before its last scan and the hook publishes before its last pid read, so one of the two always sees the other. The early read still gates the depth cap. Local mode (no `remote-drain` marker) does no second read and starts nothing. Test: `test_drainer_exit_during_stdin_starts_a_replacement` in `tests/unit/test_hook_write_queue.py` (a real `consume` loop as the drainer, one row per phase plus a still-alive drainer row and a local-mode row).

### F3-HOOK-VISIBILITY-TQDM-STDOUT-1 (2026-10-26)

- test(cli): `tests/cli/test_cli_stdout_no_progress_bar.py`, one 6-row table driving `search --json` through the real CLI, real Lite store and real sentence-transformers models (direct and daemon, with and without the cross-encoder, a cold-load row, a wildcard row) and asserting the output parses as JSON and carries no tqdm bar. Spies on `SentenceTransformer.encode` / `CrossEncoder.predict` prove each row reached the model (skips with the reason if the host has no torch or the model is uncached). The bars came from core: the CLI sets the root logger to DEBUG for its file handler, sentence-transformers then draws `Batches:` bars by default, and transformers 5 draws `Loading weights` on every model load; both went to stderr, which click < 8.2 `CliRunner` mixes into `stdout`, so `tests/cli/test_f3_hook_visibility.py` failed under the miniconda interpreter (click 8.1.8) and passed under the workspace venv (click 8.5). Needs core 2.0 with F3-HOOK-VISIBILITY-TQDM-STDOUT-1 (`show_progress_bar=False` at every encode/predict, quiet model construct); against older core five rows fail. The `_configure_cli_logging` comment now says which libraries see the DEBUG root level.

### DAEMON-9014-CRASH-DIAG-1 + CLI-TEST-HOST-ISOLATION-1 port to 2.0 (2026-10-26, HOOK-WRITE-QUEUE-1 daemon-exit diagnosis)

- `sm stop` (and anything else that stops the daemon or worker) no longer switches off a background job it did not install (DAEMON-9014-CRASH-DIAG-1). macOS keys background jobs by user, not by home folder, so a process running with a different HOME (a test suite, a second install) saw your real `ai.smartmemory.daemon` job and booted it out; that is how the local daemon died twice on 2026-10-22 during test runs. A job now counts as ours only when `launchctl print` shows it loaded from this HOME's `~/Library/LaunchAgents/<label>.plist` (symlinks resolved); any other job is left running with one WARNING naming both paths. Covers `stop_daemon`, the worker stop and the legacy-worker retirement. Table test `tests/unit/test_launchd_ownership.py`.
- CLI tests can no longer touch the machine owner's real daemon, HOME or launchd job (CLI-TEST-HOST-ISOLATION-1). Every test gets a port reserved in `~/.ports` as `cliTest` and exported as `SMARTMEMORY_DAEMON_PORT` (released on teardown, failure path too), scratch launchd job labels, a `launchctl` shim that fails any call naming a real label, a bind guard on 9014/9015, the setup module's import-time paths pointed at the isolated HOME, and every process a test starts stopped at teardown. `tests/unit/test_host_isolation.py` proves each site. `viewer_server.main()` with no port now serves the configured port (`SMARTMEMORY_DAEMON_PORT`, config, then 9014) instead of a hard-coded 9014. Cause found: `daemon.stop_daemon()` and `_stop_workers()` ask launchd about `ai.smartmemory.daemon`/`worker` whatever HOME is, so a test that ran them unmocked booted out the real job.

### HOOK-CAPTURE-NO-LLM-LANDED-TEST-FU-1 (2026-10-26)

- test(capture): `tests/integration/test_hook_capture_no_llm.py` passes 5/5 under the isolated no-credential, outbound-TCP-denied, ports-pinned-to-1 run (HOOK-CAPTURE-NO-LLM-LANDED-TEST-FU-1). The 2.0 fixture writes under the store's own minted Lite workspace instead of an unrelated synthetic one (writes no longer raise `EffectScopeMismatch`). Both lines pin every backend to loopback port 1 in the fixture, stop counting those refused connects as LLM calls (any other TCP connect still counts and fails the row), and drain through `worker_entry.run_configured_worker` so `stage:enrich` boxes finish. No production change.

### HOOK-CAPTURE-NO-LLM-1 (2026-10-25)

- fix(capture): transcript capture makes no LLM call by default. The capture worker builds its memory with core's costless profile (`PipelineConfig.costless()`: spaCy rules extraction and local enrichers, no deferred LLM extraction, supersession judge, grounding or evolution), whatever provider keys the environment holds, and session lessons (three Groq calls per session) are skipped with a WARNING and the existing `degradation` receipt. `SMARTMEMORY_CAPTURE_LLM=1` restores the previous Groq-pinned pipeline and lessons (rollback). `SMARTMEMORY_CAPTURE_OFFLINE=1` still selects Tier 1 and wins over the opt-in.
- Hook notes (observe, learn, distill) need no wrapper change: core selects the costless profile by origin (`hook:*`, `lifecycle:distill`; core `SMARTMEMORY_COSTLESS_ORIGINS`), so the daemon's hook consumer and any direct `storage.ingest` caller are covered.
- Requires core with `PipelineConfig.costless()` (HOOK-CAPTURE-NO-LLM-1 core). Caveat: transcript captures keep the user-import origin (`import:claude_code`), so an explicit user-run `smartmemory reextract` in LLM mode can still send them to the LLM (core drops only hook and distill origins there); that is a user command, not background ingestion. Fix round 1: the e2e `lite_env` fixture sets `SMARTMEMORY_NO_UPDATE_CHECK=1`, so core's update check cannot dial out through a system proxy and trip the connect trap.
- Tests: `tests/integration/test_hook_capture_no_llm.py` (one table: hook observe, learn, distill, transcript capture, user-source control) asserts no LLM entry point or outbound connect is reached with a Groq key present and that rules extraction still wrote entities. Tests that drive the LLM lesson path now set `SMARTMEMORY_CAPTURE_LLM=1`.

### U20.S1-HOOK-STORE-WORKSPACE-REFUSAL-1 (2026-10-25)

- test(hooks): `tests/integration/test_hook_write_route_lite.py` golden rows (observe, learn and distill land a project-tagged memory through the route on a real Lite store) lose their strict xfail: core 2.0 ruling (a), `workspace_bind.lite_owner_scope`, lands them.
- fix(hooks): `POST /lifecycle/observe`, `/learn` and `/distill` no longer answer `{"status": "ok"}` when the write was lost. The route runs the phase strict; a failed store answers 500 with `{"status": "error", "phase", "lost", "error"}` and logs one WARNING `Lifecycle <phase> write failed; <what> not stored: <error>` (the CLI caller then runs the phase in-process, as for any daemon failure). Test: `tests/integration/test_hook_write_route_lite.py` (real Lite store; the three "a hook write lands a memory" golden rows are strict xfail on core 2.0 until the U20.S1 scope-bind producer fix).

### DAEMON-HEALTH-STARVE-1 (2026-10-25)

- fix(daemon): the `/lifecycle/*` routes (orient, recall, observe, distill, learn, persist) were `async def` handlers that ran synchronous store, embedding and write-lock work on the event loop, so one hook call stalled every request and `/health` never answered while hooks were flowing. They now run on a bounded `smartmemory-lifecycle` thread pool (`SMARTMEMORY_LIFECYCLE_THREADS`, default 4), separate from the threadpool that serves `/health` and the viewer. `/lifecycle/status` is a sync route.
- fix(daemon): `/health` counted memories by serializing the whole graph under the viewer lock on every probe. The Lite backend now answers with one `SELECT COUNT(*)`; other backends keep the old path.

### HOOK-WRITE-QUEUE-1 (2026-10-25)

- fix(hooks): the consumer reads and removes only its own queue's payload files. A record names its payload and state snapshot by absolute path, so a queue copied to another data dir (a test harness backlog snapshot) used to read the original's files and then delete them. Every producer writes those files next to the record in `<queue>/payloads/`, so `hook_jobs` now resolves both by name there and logs one WARNING per queue when a record named a path outside it. Found when the r2 load harness deleted 424 live payload files (restored). Test: `copied_queue_never_touches_the_original` row in `tests/unit/test_hook_consumer.py`.
- fix(hooks): no queue file can stop the one consumer (review r1 M2). A spill file with a pattern-valid but impossible timestamp, or any other unexpected per-file error, moves to `hook-queue/dead/spill-<name>` with a WARNING. A claim, requeue, dead-letter or completion write that fails (full disk, permissions) is retried after a backoff (0.5 s doubling to 30 s) and, after `SMARTMEMORY_HOOK_MAX_ATTEMPTS`, the record moves to `dead/` by rename (no new bytes needed); a completed job whose record cannot be removed is left for the next start (a duplicate, never a loss). A failing consumer pass logs and backs off instead of ending the thread, and the daemon's consumer thread restarts `consume` if it ever returns on an error. Persistent spill failures warn once per file and back the adoption pass off (1 s doubling to 60 s) instead of a WARNING every 0.1 s (L1). The hook's shed WARNING names the session and tool that were lost (L4). The hooks count `worker.pid` as a live consumer only when `ps` shows it is the daemon (`smartmemory_app.viewer_server`) or the remote drainer (`lifecycle drain-hooks`), so a pid reused after a crash does not switch the depth cap off (L6). `setup` publishes hook files by temp file + rename, so a hook running at the swap never reads a mix of old and new bytes (L5). Tests: `tests/unit/test_hook_consumer.py` rows for a poison spill name, ENOSPC on claim, EACCES on requeue, a once-only spill WARNING, the shed names and a foreign `worker.pid`.
- fix(hooks): the consumer adopts HOOK-SPILL-INTERIM-1's spill folder (`<data dir>/hook-spill/<ts>-<pid>-<phase>.json`, written by the interim pre-queue hooks when they shed) into the hook queue before each scan, in arrival order, so spilled observe, learn and distill payloads get the same per-session order, retry and dead-letter policy. A spill file is deleted only after its payload and queue record are fsynced; the job is named after the file, so a crash in between never queues it twice. `.tmp-*` files are ignored; a malformed file moves to `hook-queue/dead/spill-<name>` with a WARNING. Spilled distills carry no prompt snapshot and are stored unpaired, with a WARNING. The daemon's start line now reports the spill count.
- fix(hooks): daemon-sole-consumer. In local mode the daemon is the one reader of the hook queue: a consumer thread (`smartmemory_app/hook_consumer.py`, started after a warm backend, stopped before the store closes) runs each queued observe, learn or distill job in-process against the daemon's store, in order per session, with the existing retry and dead-letter policy. The hooks start no process: the drainer spawn, its HTTP hop to `/lifecycle/*` and its in-process fallback writer (`capture_worker.run_hooks`/`run_hook_job`) are gone. While the daemon is down jobs wait on disk and drain on the next start (orphans in `running/` are retried); past `SMARTMEMORY_HOOK_QUEUE_MAX` queued jobs (default 2000; counted, in C collation, only while no live consumer holds `worker.pid`, so the steady state pays nothing) a hook sheds its payload with a `WARNING: lifecycle <phase> payload shed` line in `hooks.log`. Remote mode has no daemon, so `setup` remote mode writes a `remote-drain` marker and only then do the hooks start `smartmemory lifecycle drain-hooks`, which now refuses (WARNING) in local mode
- fix(hooks): the observe, learn and distill hooks no longer write to the store or drop payloads under load. Each hook appends its payload to a durable queue under `<data dir>/hook-queue/` in pure bash (no Python start) and returns; HOOK-LOAD-CAP-1's "skipped under load" branches are deleted. A drainer, `smartmemory lifecycle drain-hooks`, started by the hook only when no drainer is alive, writes the jobs through the same `MemoryLifecycle` phases, oldest first and one at a time per session, at most `SMARTMEMORY_HOOK_DRAIN_MAX` (default 3) at once. A failed write is retried with backoff and moved to `hook-queue/dead/` after `SMARTMEMORY_HOOK_MAX_ATTEMPTS` (default 5), with a WARNING. Remote mode goes through the same queue. The one loss path left is a queue that cannot be written, logged as `payload lost` in `hooks.log`. Distill pairs the response with the prompt snapshotted when the Stop hook fired. Persist (SessionEnd) is unchanged.

### HOOK-WRITE-QUEUE-FU-1 (2026-10-25)

- fix(hooks): a full disk no longer dead-letters healthy hook jobs. The consumer claims a job with a bare rename into `running/` (it used to rewrite the record first, so on ENOSPC each session's head job went to `dead/` after `SMARTMEMORY_HOOK_MAX_ATTEMPTS` failed claims). The rename writes no bytes, so the job stays queued, and the file's mtime survives so it keeps its place in its session's order. The `claimed_at` field is gone (nothing read it). Tests: `enospc_on_every_queue_write_leaves_claims_working` and `claim_keeps_the_record_bytes_and_mtime` rows in `tests/unit/test_hook_consumer.py` replace the old dead-letter-on-claim row.
- feat(cli): `sm lifecycle requeue-hooks [--name <file>]... [--dry-run] [--dir <queue>]` moves dead-lettered observe, learn and distill hook jobs from `hook-queue/dead/` back to `queue/` with a fresh attempt count, keeping `queued_ns`. Malformed `spill-*` files, records with no known phase or a missing payload, and names already queued are skipped with a reason; an unknown `--name` exits 1. Test: `test_requeue_hooks_table` in `tests/unit/test_capture_queue.py`.

### WRAPPER-WORKER-V2-FALLBACK-1 (2026-10-25)

- fix(worker): `worker_entry.run_configured_worker` passes `v2=` only when core's `run_worker` accepts it. An older core (no `lite_handlers`, no `v2` parameter) now logs the WARNING and runs the legacy drain instead of raising `TypeError`.

### U20.S1-HANDLERS (2026-10-24)

- feat(worker): `worker_entry.run_configured_worker` passes core's switch-gated `v2=lite_v2_worker_config(data_dir)`; None (the legacy drain, unchanged) while `sm2_save_local_admission` is OFF, the default. An older core without `lite_handlers` logs one WARNING and runs the legacy drain.

### REL-CALLERS-PROMPTS-1 (2026-10-24)

- The `/ingest` and `/remember` skills (`smartmemory_app/skills/ingest.md`, `remember.md`) call `memory_save` instead of the deleted `memory_ingest` and `memory_add` MCP tools (G140, no aliases), and report the save status (`saved`, `queued`, `held`, `failed`) with the item id. Prose only, no code changed.

- SM-RECALL-MANUAL-SCAN-OFF-1 (user-visible, 2026-10-30): fix(recall): hook recall passes `manual_scan=False` on its four `mem.search` calls (relevance, orient recency and semantic, no-query recency), so a prompt with no relevant memory no longer falls into core's full similarity scan (hydrate and re-embed every item, then reject them all again). Other callers (`search`, `get_working_context`, snapshot lookup) keep the default. Needs `smartmemory-core >= 1.5.33`; the 1.5.33 release moves the pin. Test: `tests/unit/test_recall_manual_scan_off.py`, a 4-row table plus one real-core Lite row.
- SM-DAEMON-CWD-1 (user-visible, 2026-10-30): fix(daemon): the daemon and its worker no longer depend on the directory they were launched from. Both detached spawns in `daemon.py` (`start_daemon`, `_start_workers`) now run with `cwd=<data dir>` and python `-P` (3.11+, the package floor), so a launch dir that is later deleted (a removed git worktree, a temp dir) can no longer make every core `get_config()` raise `FileNotFoundError` from `os.getcwd()`, and the launch dir can no longer shadow site-packages. Before this, on 2026-10-30 a daemon started from a worktree lost its cwd when the worktree was removed, `/memory/vector/stats` returned 500 and every hook job dead-lettered. Not changed: the hook-queue drainer spawn in `capture_queue.py`. Test: `tests/integration/test_daemon_cwd.py` (a 2-row spawn argv and cwd table, and a real daemon started from a temp dir that is then deleted).
- SM-SPILL-ADOPT-CLASSIFY-1 (security-adjacent, 2026-10-30): fix(hooks): observe payloads adopted from the hook spill folder now pass the same remote-skip classifier the ops observe hook runs (OBSERVE-SPILL-SKIP-REMOTE-1). Spill files written before the hook had that check, and adopted spill jobs requeued from `dead/` with `sm lifecycle requeue-hooks`, went straight into the hook queue, so a remote Bash call or an infra MCP call could be stored as a recallable memory. New `smartmemory_app/observe_classify.py` is a line-for-line port of the hook's two stages (remote-token precheck, then a provably-local allowlist for shell-family tools); `capture_queue._adopt_one` and `requeue_dead_hooks` run it for `observe` spills and move a reject to `hook-spill/quarantine/` (the folder ops `observe_drain.py` already uses) with a WARNING naming the file and reject class only, never the payload. A classifier error is a reject (fail closed); learn/distill spills and malformed spills are unchanged. `requeue-hooks` prints a new `quarantined` action and count. Test: `tests/unit/test_spill_adopt_classify.py`, a 10-row table over both entry points; `tests/contract/test_observe_classify_parity.py` pins the token list and tables to the hook file and runs both classifiers on one 60-row corpus when the ops checkout is present.
- SM-LIFECYCLE-POOL-SPLIT-1 (user-visible, 2026-10-30): fix(daemon): a slow recall no longer blocks every other hook call. Orient and recall now run on their own daemon thread pool (`SMARTMEMORY_LIFECYCLE_READ_THREADS`, default 4); observe, distill, learn and persist keep theirs (`SMARTMEMORY_LIFECYCLE_THREADS`, default 4). Before, all six shared 4 threads, so recalls that ran for minutes held every slot and later recalls, observes and persists queued behind them while their hook clients had long given up (DAEMON-RECALL-STARVE-1). The hook client now stamps `client_deadline` (epoch seconds) on orient/recall; the daemon drops a read whose deadline has passed or whose client disconnected before it starts, and cancels or skips one still queued at its deadline. A read gets a server-side cap (`SMARTMEMORY_LIFECYCLE_RECALL_CAP`, default 4.5 s, under the client's 5 s read timeout, and never past the client's deadline): past it the route answers `{"context": ""}`, the shape the hook already treats as nothing to inject, so no cold in-process fallback starts. A started worker cannot be killed and finishes in the background holding one read slot; the read pool size bounds those. Every drop or cap logs a WARNING with a running count. Responses that finish in time are unchanged. Test: `tests/unit/test_lifecycle_pool_split.py`, a 6-row table plus a client-stamping check.
- SM-HOOK-SYNC-CLOBBER-1 (user-visible, 2026-10-30): fix(cli): `sm setup` and every daemon start no longer overwrite a `~/.claude/hooks/smartmemory-*.sh` the user changed. Both go through `hook_install.install_hooks`, which replaces a hook only when it is missing, already the bundled bytes, the bytes this install last wrote (sha256 in `installed-hooks.json` in the data dir), or a version an earlier release shipped (frozen table of every committed hook version, so installs from before the record still upgrade, applied on the first guarded run only: once a record exists, a hook equal to a released version but not to the recorded sha is kept). Anything else is left in place with a WARNING `hook <name> locally modified, not replaced`. A symlinked hook or hooks dir is judged by the file it names and written through, never replaced; a dangling link is left alone. `sm setup`'s hooks check reports such hooks as ok with a "locally modified, not replaced" note instead of "out of date". Opt out of the daemon's refresh with `SMARTMEMORY_HOOK_SYNC=0` or config `hook_sync = false` (one INFO line). Before this, each daemon start copied the package hooks over hand-maintained ones (twice on a dev Mac, 2026-10-26 and 2026-10-30). Test: `tests/unit/test_hook_sync_clobber.py`, a 13-row table through both callers; `test_setup.py::test_copy_hooks_updates_on_upgrade` now records the v1 bytes it expects to upgrade.
- CLI-SETUP-PORT-IN-USE-FALSE-POSITIVE-1 (user-visible, 2026-10-29): fix(cli): a slow first daemon start is no longer reported as "port N is used by another program". On a loaded machine the first daemon took 68 s or more to answer, and `sm setup` / `sm start --wait` / `sm doctor` then named the CLI's own daemon as a foreign holder. `daemon_diagnosis` now recognises the holder as ours (it is the `daemon.pid` process, or its command line is the daemon's, or it is unnamed while a live daemon pidfile exists) and says "the SmartMemory daemon is still starting (Ns), waiting for it", or after 120 s "the daemon started but is not ready yet" with `sm status`. A write (`sm add`) that times out now says it may still have been saved and to check with `sm search` before adding again, instead of reading as a plain failure. Test: `tests/unit/test_daemon_port_own_daemon.py`, an 8-row holder table and a 2-row timeout table.
- CLI-HOME-SHARED-ACROSS-ENVS-1 (data-continuity, 2026-10-28): feat(cli): `sm` warns once when the store was last used by a different `sm` version. Two conda envs with different `sm` versions both default to `~/.smartmemory` (and daemon port 9014), so they wrote one store. The record is the one per-store version record that already existed, the install-check pass file `.install-check-pass.json` in the data dir: the first command of each run reads its `version` before `first_run_check` rewrites it (`install_check.last_store_version`, `store_version_warning`), then prints one stderr line naming both versions and `SMARTMEMORY_DATA_DIR` / `SMARTMEMORY_DAEMON_PORT`. The next command is silent. Not run for `lifecycle` (hooks), `doctor` or `report`, the same exemptions as the install check. No new metadata file. Test: `tests/cli/test_store_writer_version.py`, a 4-row table (older writer warns once, same version silent, no record silent, first command of a run warns).
- CLI-ADD-IDENTICAL-DEDUPE-1 (release note, 2026-10-28): WONTFIX on 1.x. A second identical `sm add` still stores a second memory. CORE-INGEST-DEDUPE-1 dedupes importer writes by `source_path` only and lists user-typed content (`cli:add`) as a non-goal (identical adds are a valid intent, for example a repeated episodic event), and 2.0 keeps the same rule. The copies the tester saw came from one store shared across conda envs: use `SMARTMEMORY_DATA_DIR` per env (CLI-HOME-SHARED-ACROSS-ENVS-1).
- OPS-REPORT-OUTBOX-SENDING-LEAK-1 (user-visible, 2026-10-27): fix(cli): a short-lived `sm` command no longer leaves a `report-outbox/*.sending` claim behind. Every command flushes the crash/support outbox on a daemon thread (`crash_reporter.flush_in_background`, joined 0.1 s); a hook that exited while the 5 s send was in flight had its thread killed after the claim rename and before the put-back, so a `.sending` with a dead pid sat in `~/.smartmemory/report-outbox/` until the next sender reclaimed it (then the next hook claimed it again). `report_outbox.flush` now records each claim it holds and puts it back as `<fingerprint>.json` in a `finally` (lock timeout, `KeyboardInterrupt`) and from an `atexit` hook (interpreter exit under a live daemon thread). SIGKILL/SIGTERM still rely on the existing dead-pid/lease reclaim on the next send. Test gate: `tests/_report_leak.py` (`SENDING_GRACE_SECONDS` 300) lets `real_home_report_leak_gate` ignore a live sender's young claim and a claim put back unchanged, and report an older claim with its pid's liveness; the snapshot tolerates a file renamed mid-read. Test: `tests/cli/test_report_outbox_sending_leak.py`, one 8-row table (normal-exit and failure-exit leak red on base).
- test, CLI-PERSIST-CMD-FALLBACK-TEST-RED-1: `tests/unit/test_cli.py` `test_persist_cmd_fallback` expects `properties=None` for a plain `sm add` fallback, the value `scope_header.fallback_properties` has returned since CLI-WORKSPACE-UX-1 (`merged or None`).
- CLI-PORT-PROBE-PSUTIL-FLOOR-1 (user-visible, 2026-10-27): fix(cli): `sm start`, `sm setup` and `sm doctor` no longer crash with an `AttributeError` on macOS when psutil is older than 6 and `lsof` cannot name the port holder. `port_probe._psutil_holder` reads `Process.net_connections` and falls back to `Process.connections` (the psutil 5.x name), and an `AttributeError` from a process counts as unreadable. psutil is not declared by the wrapper: it arrives through `smartmemory-core` (`psutil>=5.9`, pinned exactly), so a floor of 6 declared here would force an upgrade on existing installs. Test: `tests/cli/test_port_conflict.py` `test_psutil_holder_without_net_connections`, a 4-row table (5.x finds the holder, finds none, denied, AttributeError from the process).
- test, CLI-SEARCH-FACT-COLLAPSE-TESTS-RED-1: `tests/unit/test_cli.py` `test_search_cmd_fallback` and `test_search_cmd_with_filters` assert the collapse pool the daemon-down fallback requests (`pool_size(5)`), not the old limit 5.
- CLI-CRASH-REPORTER-TEST-GUARD-1 (data-continuity, 2026-10-27): fix(cli): the crash and support reporter and the launch-event emitter are a no-op inside any pytest run, so test traffic (a Mock `TypeError` with blank frames from 10 installs) no longer reaches the live PostHog feed. The check is made at send time (`crash_reporter.under_test()`: `PYTEST_CURRENT_TEST` set or `pytest` imported) in `enabled()` (covers `report_exception`, `report_event`, `send_support_report`, outbox flush), again in the one transport `_post`, and in `launch_metrics.emit`, each with a DEBUG line. The real CLI path is unchanged. A test lifts it with `SMARTMEMORY_CRASH_REPORTS_IN_TESTS=1` / `SMARTMEMORY_LAUNCH_METRICS_IN_TESTS=1` (this suite's conftest sets both, for its stubbed-transport tests). Test: `tests/cli/test_report_test_guard.py`, an 8-row table (4 senders, guarded 0 calls, lifted 1 call).
- CLI-PORT-PROBE-NO-LSOF-1 (user-visible, 2026-10-27): fix(cli): a hung SmartMemory daemon is no longer called "another program" on machines without `lsof` (every Windows install). `port_probe.port_holder` falls back to psutil (the caller's own processes when the OS refuses the system-wide socket list), and `sm doctor` / `daemon_diagnosis` use the same lookup. A listener that does not answer `/health` and cannot be named is a new `unknown` state: `sm setup` leaves the port alone, and `sm start` says the port is held by a process that "may be a hung SmartMemory daemon" with `sm stop`, then `sm start`, instead of "not SmartMemory, change the port". `conflict_message` has a live branch, so a daemon that answers just after the start poll gave up is no longer called "not SmartMemory". The `Daemon port` doctor row says "smartmemory stop, then smartmemory start" for an older (no identity fields) or hung daemon instead of "choose a free SMARTMEMORY_DAEMON_PORT". Test: `tests/cli/test_port_conflict.py` is now an 8-row table (adds foreign answering with no lsof, hung own daemon with no lsof, hung holder nobody can name) that also checks the post-spawn message and the doctor row.
- CLI-HINTS-FUNNEL-1 (user-visible, 2026-10-27): every hint now points one way, toward the account. New `sm login` (logs in to the hosted service, the same flow as `sm setup --mode remote`), and every "no API key / key invalid" hint says `Run: sm login` (RemoteMemory, `sm doctor`, `sm setup` step failures, store diagnostics, the workspace pre-flight, the install troubleshooter, the config warning) instead of `sm setup --mode remote --api-key KEY`. A local-mode user gets a rate-limited trailing line, at most once every 7 days (`.local-hint.json` in the data dir): "Memory is on this machine only. `sm login` shares it across agents and machines." It follows the update-check rules (TTY only, never on `--json`, `recall` or `lifecycle`, off with `SMARTMEMORY_NO_UPDATE_CHECK`). Remote and logged-in users see nothing. The three remote-mode refusals (`--origin`, property filters) no longer tell the user to "use local mode". No hint suggests `sm setup --local`. Wording and rate limit live in `smartmemory_app/hints.py`. Test: `tests/cli/test_hints_funnel.py` (an 8-row site table, a 4-row notice table, the `sm login` wiring and a grep that no hint string suggests local mode). Not changed: a first `sm` on a machine with no config still auto-selects local mode (a separate default), and `sm setup`'s own mode menu.
- CLI-PORT-CONFLICT-1 (user-visible, 2026-10-27): feat(cli): a daemon port held by another program is found, named and avoided. `smartmemory_app/port_probe.py` is the one place that classifies a port as free, a live SmartMemory daemon, a stale one, or foreign. (1) `sm setup` moves to the next free port in 9014-9019 when the configured port is held by a foreign program, saves it in the config file (never a shell export) and prints one line, and leaves a port pinned by `SMARTMEMORY_DAEMON_PORT` alone. (2) `sm start` probes before spawning and names the holder (process id and program) with the fix, instead of the old post-spawn "port is in use" after a crash. (3) Identity is a handshake: `/health` now carries `install_id_present` and `version` (never the id value), a listener that answers `/health` but not as SmartMemory logs a WARNING naming the port, and a daemon without the new fields (older) is reported as not answering normally. (4) `sm doctor --ports` lists every port SmartMemory uses and who holds it, and the `Daemon port` doctor row decides by the handshake instead of matching the command line. Test: `tests/cli/test_port_conflict.py`, one 5-row table (free, foreign, stale, live, env override) plus an identity row.
- test, CLI-TESTS-LIVE-HOST-CONNECTS-1 (2026-10-27): no wrapper test reaches a live host any more. `tests/_host_isolation.py` adds a socket guard (autouse through `host_isolation_guard`): a `connect`/`connect_ex` to a non-loopback address or to 9014/9015, or a `getaddrinfo` of a non-loopback name, fails the test, and proxy discovery (env, `urllib`, httpx, requests) is off so a loopback proxy cannot hide one. The conftest also opts every test out of the core update check and the launch-metrics POST (the producers of the `api.smartmemory.ai` resolve and the 9014 connect). The 7 `test_remote_backend.py` recall tests answer recall's snapshot and decisions requests from a fixture instead of resolving `api.example.com`. `test_work_graph_wrapper.py`'s `lite` fixture gives its bare config the reserved test port instead of 9014 (CLI-PORT-CONFLICT-1's probe connected to the owner's daemon). `cleared_env()` replaces `patch.dict(os.environ, ..., clear=True)` (5 sites) and keeps the conftest switches. Guard tests: `tests/unit/test_live_host_guard.py`.
- CLI-SEARCH-FACT-COLLAPSE-1 (user-visible, 2026-10-27): fix(cli): `sm search` and `sm ask` rank source memories, not rows. A memory and the facts extracted from it came back as separate results, so on a small Lite store one memory's facts could fill 3 to 5 of the 5 slots and push a second memory out (49 of 110 top-5 slots were `[fact]` rows across the tester stores). The daemon now fetches deeper, groups rows under the memory that produced them (`metadata.source_item`, core `CLI-SEARCH-FACT-COLLAPSE-1`), ranks a memory by its best row, returns one row per memory and nests its matching facts (at most 3) under `children`, with a `collapse` block that says whether the memory matched itself, was promoted by a fact, or could not be read. A fact whose memory did not match on its own text promotes that memory, read through the scoped `get`. `--since/--until` drop rows before grouping. A fact with no `source_item` (stored before facts recorded it) stays its own row and logs one WARNING with the count. `sm search` prints each memory once with its facts indented under it, `--json` carries the additive `children` and `collapse` fields, and `POST /search` takes `collapse: "none"` for the old one-row-per-fact layout. `sm ask` evidence is one item per memory with its facts nested, and `--limit` now defaults to 8 (was 5), counted in memories. This does not make `sm ask` retrieve a memory whose wording shares nothing with the question ("who signed off" vs "approved by"): that is a separate retrieval fix.
- test, CLI-SEARCH-FACT-COLLAPSE-1: `tests/cli/test_search_fact_collapse.py`, one row table on a real Lite store with fact edges seeded directly, no LLM (collapse none = today's crowded rows, one row per memory, parent rank, nested cap, since/until, a legacy fact with no `source_item`, `sm search` layout, extractive and LLM-path ask evidence).

## 1.5.31 (2026-10-27)

CLI 1.x cut for the CLI-TESTER-K-1 follow-ups (CLI-1X-RELEASE-1531). Needs `smartmemory-core` 1.5.31 (pinned exactly). Core side: CORE-INGEST-SPLIT-1 (Lite ingest is now prepare then apply, with prepare reading off the writer lock and apply writing in one transaction), plus the search fixes CORE-WEAK-FLAG-LEAK-1 (a weak-hit verdict no longer leaks into later searches) and CORE-FACT-CREATED-AT-1 (fact rows keep their source memory's date, so `--since/--until` windows keep them). Wrapper changes since 1.5.30 are listed below.

- test, CLI-1531-GATE-REDS-1 (2026-10-27): the fake encoder in `tests/unit/test_model_setup_runtime.py::test_setup_pinned_embedder_fetches_transitive_code` now accepts keyword arguments. Core e32bf318 (F3-HOOK-VISIBILITY-TQDM-STDOUT-1) passes `show_progress_bar=False` to `encode`, which the old `lambda text:` rejected with a TypeError (3 rows). A real SentenceTransformer accepts it. Test only.
- test, CLI-1531-GATE-REDS-2 (2026-10-27): the fake runners in `tests/unit/test_keyless_disclosure.py` and `tests/unit/test_setup_steps.py::test_no_local_model_queues_no_llm_extraction` now carry a `stages` list ending `classify, store` and a `run_from`, because core CORE-INGEST-SPLIT-1 makes `save_to_work_graph` read `runner.stages` (`pre_store_stage`) and run the apply half through `run_from`. Both tests still run core's real `save_to_work_graph`, route resolution and deferred-work planning, and stub only the foreground stages (11 serial reds cleared). The keyless test's `patch.dict(os.environ, ..., clear=True)` had also dropped the conftest's `SMARTMEMORY_CRASH_REPORTS=0`, so the CLI crash path POSTed a crash report to `us.i.posthog.com` (5 sends per run through the system proxy). It now sets `SMARTMEMORY_CRASH_REPORTS=0` and `SMARTMEMORY_ENV_CHECK=0` inside the cleared environment. Test-only, no product change.
- MCP-MAIN-USER-TEXT-PUNCTUATION-RED-1 (2026-10-27): fix(text): 22 user-facing string literals added after 86701db lost their em dashes and semicolons (hook queue and consumer warnings in `capture_queue.py` and `hook_consumer.py`, the daemon port and health warnings, the `folder sync` and `lifecycle requeue-hooks` help text, a warmup hint), so `tests/unit/test_user_text_punctuation.py` is green again. Wording only, no logic change.
- WS-ROUTING-4 (user-visible, 2026-10-27; lever 3, needs svc-api WS-ROUTING-4): **`sm workspace switch` (and `sm workspace create --switch`) in remote mode now also saves the pick on the server** with `PUT /memory/routing/session {workspace_id, client_key: "app:cli"}`, so a header-less write from the CLI client lands in the switched workspace until it goes idle (svc-api `ROUTING_SESSION_IDLE_TTL_S`, default 24 h). The local config stays the CLI's source of truth: when the service refuses (not a member, a workspace-bound key) or predates the route (404), the switch still succeeds and stderr says `WARNING: server-side selection not saved (...)`. Tests: `tests/cli/test_workspace_cli.py` remote rows assert the exact PUT body for switch by name, by id and create --switch, no PUT for a refused or plain create, and the 403 / 404 warning rows.

- MCP-INSTALL-LOCAL-MODE-1 (2026-10-26): fix(mcp): `sm mcp install` writes `SMARTMEMORY_MCP_MODE=local` into the entry (the `env` of the JSON clients, an `env` table for Codex) when the saved CLI mode is local. smartmemory-mcp now defaults to its REST backend (MCP-PERF-1), so a Lite user's entry without it got REST and a warning instead of the local store. Remote and unconfigured installs still write an empty env. The saved config file decides, not the shell's `SMARTMEMORY_MODE`, because the client starts the server without the shell's env. Re-run `sm mcp install <client>` to pick it up. Test: `tests/integration/test_mcp_install_mode.py`, a 10-row table (local/remote/hosted/unconfigured x JSON/TOML clients, plus shell-mode rows). Must land before any smartmemory-mcp release that carries MCP-PERF-1.
- HOOK-WRITE-QUEUE-SPILL-REQUEUE-FU-1 (2026-10-26): `sm lifecycle requeue-hooks` now requeues an adopted spill job that reached `dead/`. It skipped every file named `spill-*`, but `_adopt_one` names each valid adopted job `spill-<stamp>-<pid>.<phase>.json`, so those jobs stayed dead after the store came back, through both `--name` and bulk requeue (the command reported "skipped" and exited 0). Requeue now reads the record: a `spill-*` file with a `spill` field and a `payload_path` is a job and requeues like any other (attempt count and error reset, `queued_ns` kept so its order holds); a raw envelope dead-lettered as malformed is still skipped. Table test `tests/unit/test_capture_queue.py::test_requeue_adopted_spill_jobs_table`.
- F3-HOOK-VISIBILITY-TQDM-STDOUT-MAIN-1 (2026-10-26): test(cli): `tests/cli/test_cli_stdout_no_progress_bar.py`, one 6-row table driving `search --json` through the real CLI, real Lite store and real sentence-transformers models (direct and daemon, with and without the cross-encoder, a cold-load row, a wildcard row) and asserting the output parses as JSON and carries no tqdm bar. Spies on `SentenceTransformer.encode` / `CrossEncoder.predict` prove each row reached the model (skips with the reason if the host has no torch or the model is uncached). The bars came from core: the CLI sets the root logger to DEBUG for its file handler, sentence-transformers then draws `Batches:` bars by default, and transformers 5 draws `Loading weights` on every model load; both went to stderr, which click < 8.2 `CliRunner` mixes into `stdout`, so `tests/cli/test_f3_hook_visibility.py` failed under the miniconda interpreter (click 8.1.8) and passed under the workspace venv (click 8.5). Needs core with F3-HOOK-VISIBILITY-TQDM-STDOUT-MAIN-1 (`show_progress_bar=False` at every encode/predict, quiet model construct); against older core five rows fail. The `_configure_cli_logging` comment now says which libraries see the DEBUG root level.
- HOOK-CAPTURE-NO-LLM-LANDED-TEST-FU-1 (2026-10-26): test only. `tests/integration/test_hook_capture_no_llm.py` passes 5/5 under the isolated no-credential, outbound-TCP-denied, ports-pinned-to-1 run. The fixture pins every backend to loopback port 1, stops counting those refused connects as LLM calls (any other TCP connect still counts and fails the row), and drains through `worker_entry.run_configured_worker` so `stage:enrich` boxes finish. No production change.
- HOOK-CAPTURE-NO-LLM-1 (2026-10-25): hook notes (observe, learn, distill) make no LLM call even when a provider key is set. No wrapper code changed: core now selects its costless processing by origin (`hook:*`, `lifecycle:distill`; core `SMARTMEMORY_COSTLESS_ORIGINS`, `off` is the rollback), and transcript capture was already costless by default (MEM-SIZE-1). New `tests/integration/test_hook_capture_no_llm.py` (hook observe, learn, distill, transcript capture, user-source control) traps every LLM entry point and outbound connect with a Groq key present and asserts rules extraction still wrote entities. Requires core with HOOK-CAPTURE-NO-LLM-1. Caveat: transcript captures keep the user-import origin (`import:claude_code`), so an explicit user-run `smartmemory reextract` in LLM mode can still send them to the LLM (core drops only hook and distill origins there); that is a user command, not background ingestion. Fix round 1: the e2e `lite_env` fixture sets `SMARTMEMORY_NO_UPDATE_CHECK=1`, so core's update check cannot dial out through a system proxy and trip the connect trap.
- Docs and a contract test for the workspace env vars (MCP-WORKSPACE-ENV-PRECEDENCE-1). The README env table now lists `SMARTMEMORY_WORKSPACE_ID` and says what it means in each place: the local-mode workspace for the CLI, the remote workspace for the `smartmemory-mcp` server, where it wins over `SMARTMEMORY_TEAM_ID`. `load_config()` behaviour is unchanged: it overlays only `SMARTMEMORY_TEAM_ID` onto `team_id`, and the MCP server now applies its own env rule before reading it (smart-memory-mcp `dispatch.build_backend`). Before, every `pip install smartmemory` MCP session let `SMARTMEMORY_TEAM_ID` beat `SMARTMEMORY_WORKSPACE_ID` silently through this overlay. Tests: `tests/unit/test_config.py` pins the overlay (which variable reaches `team_id`, and that `apply_env=False` is the file value) in one table.
- The observe, learn and distill hooks no longer throw away a payload when too many are already running (HOOK-SPILL-INTERIM-1). Over the concurrency cap (HOOK-LOAD-CAP-1) the hook now writes the payload as one JSON file (`{"v":1,"phase","ts","pid","payload"}`) into `<data dir>/hook-spill/`, written under a `.tmp-` name and renamed so a reader never sees a half file, with sortable names (`<UTC microseconds>-<pid>-<phase>.json`) so a later drain can replay them in arrival order. The folder is capped at 20000 files and 500 MB (`SMARTMEMORY_HOOK_SPILL_MAX_FILES`, `SMARTMEMORY_HOOK_SPILL_MAX_BYTES`); past the cap the payload is dropped with a `spill full: dropped` WARNING in `hooks.log`. A spill failure logs a WARNING and the hook still exits 0. `SMARTMEMORY_HOOK_SPILL=0` restores the old discard and its `skipped` log line. Nothing drains the folder yet (HOOK-WRITE-QUEUE-1 will). Tests: `tests/unit/test_hook_load_cap.py` (spill assertions on the cap table, plus a spill table for order, both caps, non-JSON and empty payloads).

- fix(hooks): no queue file can stop the one consumer (review r1 M2). A spill file with a pattern-valid but impossible timestamp, or any other unexpected per-file error, moves to `hook-queue/dead/spill-<name>` with a WARNING. A claim, requeue, dead-letter or completion write that fails (full disk, permissions) is retried after a backoff (0.5 s doubling to 30 s) and, after `SMARTMEMORY_HOOK_MAX_ATTEMPTS`, the record moves to `dead/` by rename (no new bytes needed); a completed job whose record cannot be removed is left for the next start (a duplicate, never a loss). A failing consumer pass logs and backs off instead of ending the thread, and the daemon's consumer thread restarts `consume` if it ever returns on an error. Persistent spill failures warn once per file and back the adoption pass off (1 s doubling to 60 s) instead of a WARNING every 0.1 s (L1). The hook's shed WARNING names the session and tool that were lost (L4). The hooks count `worker.pid` as a live consumer only when `ps` shows it is the daemon (`smartmemory_app.viewer_server`) or the remote drainer (`lifecycle drain-hooks`), so a pid reused after a crash does not switch the depth cap off (L6). `setup` publishes hook files by temp file + rename, so a hook running at the swap never reads a mix of old and new bytes (L5). Tests: `tests/unit/test_hook_consumer.py` rows for a poison spill name, ENOSPC on claim, EACCES on requeue, a once-only spill WARNING, the shed names and a foreign `worker.pid`; `tests/unit/test_hook_load_cap.py` drops the deleted observe/learn/distill cap and HOOK-SPILL-INTERIM-1 spill rows (those hooks now always queue; recall's load rows stay).

## 1.5.30 (2026-10-22)

CLI 1.x cut for the fixes found in team member K's CLI testing (CLI-TESTER-K-1). Needs `smartmemory-core` 1.5.30 (pinned exactly). Units in this release: CLI-DAEMON-KEY-PRECEDENCE-1, CLI-SETUP-CIRCULAR-EMBED-1, CLI-HYGIENE-K-1, CLI-CLEAR-DAEMON-1, CLI-KEYRING-NULL-GUARD-1, CLI-PROVIDER-ROUTE-1, CLI-TEST-HOST-ISOLATION-1, CLI-SEARCH-EMBED-NULL-1 (core side: weak semantic hits are scored by the reranker instead of dropped) and DAEMON-9014-CRASH-DIAG-1, plus CLI-REPORT-NOISE-1 and the Lite `/memory/vector/projection` route (VEC-TAB-U6).

- `sm setup` and the tests no longer write to the OS keychain when it is switched off (CLI-KEYRING-NULL-GUARD-1). Setting `SMARTMEMORY_NO_KEYRING=1`, or `PYTHON_KEYRING_BACKEND=keyring.backends.null.Keyring`, makes every keychain write (the setup key prompt, the daemon key read-back, the Windows credential write, `set_api_key`) skip it and log one WARNING naming the key and where it stays (the shell profile, or the environment). Before, a setup run under a scratch HOME (tests, CI, scratch jobs) wrote to a login keychain that did not exist, and macOS popped a "Keychain Not Found" dialog. One helper, `smartmemory_app/keyring_guard.py`, is the only caller of `keyring.set_password` for these paths. The test conftest sets the null backend whenever it redirects HOME, and the subprocess test harnesses that build their own HOME do the same. Tests: `tests/unit/test_keyring_null_guard.py` (3 write sites x 2 disable modes, plus a fresh-process row that proves no OS backend module is loaded).
- Tests that patch `keyring.set_password` (launchd plist, `set_api_key`, Windows fallback) now opt in with `keyring_writes_enabled`, and the wizard and worker tests restore provider env vars (CLI-KEYRING-NULL-GUARD-1 fix round 1).
- Crash reports stop counting expected conditions and the daily cap now holds (CLI-REPORT-NOISE-1). A client that hangs up on the daemon (`ClientDisconnect`) and the store write-lock `StoreBusyError` are no longer sent as crashes: one list (`smartmemory_app/expected_exceptions.py`) is consulted inside `report_exception`, so every report path (daemon and viewer handlers, CLI crash notice, install troubleshooter, tour) skips them, including when they are the explicit `raise ... from` cause. The report outbox, its 20-a-day cap and the dedupe state now live beside the install id in the data dir (`SMARTMEMORY_DATA_DIR`) instead of under `$HOME/.smartmemory`: before, processes with different HOMEs and one data dir shared an install id but not the cap (24 sends in a day from two HOMEs in the repro test), and hook-shell reports used a HOME-based id of their own. An outbox left under the old HOME location is still flushed and read. `smartmemory report --send` is now capped at 5 per install per day (`report_outbox.MANUAL_DAILY_CAP`, inside the 20-a-day total) and says so, pointing at the support zip, instead of sending again. Tests: `tests/unit/test_report_noise.py` (a table of expected type by entry point, the two-HOMEs one-data-dir repro, the manual cap).

- The background service now loads only the key of the provider you chose (CLI-DAEMON-KEY-PRECEDENCE-1). Before, it filled every provider key it could find in the keychain or shell profile, so a stale `OPENAI_API_KEY` left from an old test was loaded while `llm_provider` was groq, the boot log said "Loaded OPENAI_API_KEY from keychain", extraction reported "no usable provider configured" and `sm status` still showed groq. Now the order is: the provider you picked (`sm setup`, `sm config llm_provider`, `SMARTMEMORY_LLM_PROVIDER`), then a key already exported in the service's own environment, then the keychain, then the shell profile, and a key for any other provider is never loaded or counted (`llm_key_present`, the `sm ask` key check). Providers with no cloud key (`none`, `claude-agent`, ollama, lmstudio, localai) load no stored key. When the chosen provider's key is in none of those places the daemon log now carries one WARNING naming the provider and the key: a key exported only in the shell where you ran `sm restart` does not reach a launchd-managed service, so run `sm setup` (it stores the key) and then `sm restart`. A provider name SmartMemory does not know keeps the old load-every-key behaviour.

- fix(cli): `sm setup` no longer fails with the circular "Embedding model could not be loaded. Run smartmemory setup to repair the local runtime/model cache." (CLI-SETUP-CIRCULAR-EMBED-1). The embedder warm step keeps the real load error (`Embedding model could not be loaded: <cause>`), drops the run-setup hint where the caller is setup, and adds a way out: on a torch runtime, use the ONNX runtime for the run (`SMARTMEMORY_EMBEDDING_BACKEND=onnx`) or repair torch, otherwise `sm doctor`. `sm warm` keeps its repair hint and now also shows the cause. Needs the core `EmbeddingService.warm(strict=True)` of the same release.
- fix(cli): the hook-failure recovery text in `sm doctor` names Git Bash only on Windows (a Mac with `persist exit 1` was told to fix its Git Bash PATH); other platforms get bin-directory PATH advice (`hook_failures.hint()`).
- test: `tests/cli/test_setup_circular_embed.py` (setup failure x runtime rows, `sm warm`, background-warm WARNING, no-cause row, hook hint per platform), red on base.

- `sm doctor` no longer warns "not in a virtual environment" inside a conda env (CLI-HYGIENE-K-1). A conda env is isolated, but `sys.prefix == sys.base_prefix` there, so the venv test called every conda user unisolated. The row now recognises a conda prefix from its own `conda-meta` directory: a dedicated env passes ("conda env <path>"), the shared conda base still warns with a fix that names `conda create -n`. And while the daemon reports `warming`, `sm status`, `sm start`, `sm doctor` and the daemon diagnosis now say that `sm add` and `sm search` keep working (requests wait for the load, the first ones can be slow) instead of "not ready yet". Tests: `tests/unit/test_cli_hygiene_k.py`.

- `sm clear` now works while the daemon is running (CLI-CLEAR-DAEMON-1): it stops the daemon and its worker, clears the store in process, and restarts what it stopped. Before, it always answered "Store reset refused: live owners: .worker.pid, daemon.pid" because the daemon's own `/memory/clear` refused its own pid files. The refusal text no longer says to stop first when `sm clear` has already done that. `sm doctor` and install summaries no longer print "Daemon port: warning: owner unavailable (AccessDenied)" on macOS without root: when the OS refuses system-wide socket listing, the port row falls back to a loopback connect plus the daemon's `/health` reply.

- fix (CLI-PROVIDER-ROUTE-1): a configured provider now reaches its own model, endpoint and key. `anthropic` pins `claude-haiku-4-5-20251001` and `claude-agent` pins `sonnet`, so neither falls through to `gpt-4o-mini` at api.openai.com under a stale `OPENAI_API_KEY` (an Anthropic user with no key is now told to set `ANTHROPIC_API_KEY`). One table, `config.LLM_PROVIDER_TABLE` (provider -> key env var, default model), now feeds `storage._provider_default_model`, doctor, preflight, setup, the setup TUI and the `sm config llm_provider` values (which gain `gemini`). `llm_errors.route_for` names the Anthropic endpoint for claude models and drops the DeepSeek branch core never had. `sm setup` only accepts a listed provider. An unsupported saved provider (e.g. `deepseek`) logs a WARNING when the model is pinned and `sm doctor` FAILs it. Needs `smartmemory-core` with the Anthropic route (CLI-PROVIDER-ROUTE-1 core). `sm doctor` now names `https://api.anthropic.com/v1/` (not the OpenAI default) for `anthropic` and for `claude-agent` without the Agent SDK, and FAILs `claude-agent` with no SDK and no `ANTHROPIC_API_KEY` with `pip install 'smartmemory-core[claude]'`. Tests: `tests/cli/test_provider_route_table.py`, `tests/unit/test_setup_doctor.py::test_anthropic_family_doctor_row_names_the_anthropic_endpoint`.
- The local daemon answers `GET /memory/vector/projection` (VEC-TAB-U6), the Lite twin of the hosted map-view route: the in-scope vectors projected to 2D or 3D (`dims`, `method` pca by default, `limit` capped at 2000, `collection`), coordinates and ids only, same body as the core facade. Errors follow the other vector routes (400 bad params, 404 unknown collection, 501 umap not enabled or remote-proxy mode, 503 store failure). With a `smartmemory-core` that predates VEC-TAB-U6 the route answers 501 and logs a warning instead of a 500, and the same guard now covers every vector route. `tests/fixtures/vector-contract.json` re-copied from the docs contract (adds `routes.projection`). Tests: `test_local_api_vector.py` gains a one row table on a real USearch store (skipped until core ships `vector_projection`) and an old-core 501 row.

## 1.5.29 (2026-10-21)

Hotfix release. Needs `smartmemory-core` 1.5.29 (pinned exactly).

**Behaviour change, please read:** with the LLM provider set to `none`, SmartMemory no longer uses an `OPENAI_API_KEY` (or any other provider key) that happens to be exported in your shell. If you relied on that, `sm ask` and the tour now give no LLM answers until you run `sm setup` (or `sm config llm_provider <provider>`) and pick a provider. Every LLM failure now prints a plain message that names the provider, the model and the name of the missing key, plus the fix, instead of a raw provider error or a stack trace. Details in the first entry below (CLI-TOUR-LLM-ROUTE-1).

- The local daemon now answers the vector inspection routes the hosted service has (WEB-VECTOR-SEARCH-TAB-1 unit 3): `POST /memory/vector/query`, `GET /memory/vector/stats`, `GET /memory/vector/missing` (paged, exact `total`) and `GET /memory/vector/items/{item_id}`, with the same bodies as the service contract (embeddings are previews, never full vectors). Errors map to 400, 404, 501 (remote-proxy mode too) and 503. `sm doctor` vector rows now take their dimension from the vector backend's own `describe()` over a read-only snapshot, so the doctor and `/vector/stats` cannot disagree and the doctor still writes nothing.
- Provider `none` now means no LLM at all (CLI-TOUR-LLM-ROUTE-1). Before, a provider key exported in your shell (for example `OPENAI_API_KEY`) was used even with `llm_provider none`, so `sm ask` and the tour sent your question to that provider. Now nothing is sent until you run `sm setup` or `sm config llm_provider <provider>`. `sm ask`, `sm tour` and `sm doctor` also give plain messages with a code and the fix (missing key, rejected key, no LLM configured) instead of a raw provider error or a stack trace, and `sm doctor` no longer fails its LLM row with a `step=` TypeError.
- `sm lifecycle requeue --errors [--id ID ...] [--dry-run]` puts failed session captures back in the queue (CAPTURE-REQUEUE-ERRORS-1). Each capture whose status is `error` moves to `queued` once, with one line per job (id, `error -> queued`, the previous error text cut to 200 characters), and the old error is kept on the record as `previous_error`. `--id` (repeatable) limits the move to those capture ids and an id that matches nothing is reported as `unknown` (exit 1, the others still move). Jobs that are `done`, `queued`, `running`, `superseded` or parked `held` are left alone and reported `skipped`. A second run finds the job already `queued` and skips it. `--dry-run` writes nothing. It uses the queue's own ledger lock and starts no worker: follow it with `sm lifecycle drain`.
- `release-held --force` now really gets parked captures captured (CAPTURE-LARGE-RELEASE-NOENQUEUE-1). Before, a forced release put the events back in the queue and reported them released, but the worker then parked them again at once (the size knob, or the hold), so `--large --force` moved nothing and said it had. A forced release now marks each queued event `release_forced`, and the worker captures a marked event past `SMARTMEMORY_CAPTURE_HOLD` and `SMARTMEMORY_CAPTURE_HOLD_OVER_MB` (one WARNING per item, slice continuations and a newer SessionEnd for the same transcript keep the mark). Every mode reports honestly: an event is `released` only when the ledger read-back shows it queued. Without `--force` an event over the size knob is `left` parked (was: the whole `--large` batch refused, or in the default mode released and parked again). An event with a missing transcript, a ledger lock timeout or a failed read-back is `left` or `lost` with one WARNING, its siblings are still released, and the command exits 1. `--dry-run` previews the same actions.
- Session capture is costless by default and stores no raw transcript text (MEM-SIZE-1, needs the matching core). Each captured chunk is stored as an extractive summary plus a pointer to its byte range of the transcript on disk (`metadata.pointer`: source path, range, content hash, fetched-at, refetchable); the raw text is re-read from the transcript on demand. The capture worker builds the `costless` pipeline profile (rules extraction, local embeddings, keyword index, local enrichers, no LLM route) and needs no `GROQ_API_KEY`. Session lessons, an LLM call, are skipped with one WARNING per capture and recorded as `lessons_skipped` in the receipt, not as a degradation. AI on the capture path is a per-source opt-in, default off: `SMARTMEMORY_INGEST_AI_SUMMARY=claude_code_transcript` brings back the Groq-pinned `lite` profile and session lessons (and still fails closed without `GROQ_API_KEY`). The capture fingerprint and the `source_path#chunkN` keys are unchanged, so a transcript already captured is returned from the cache as before.
- Session captures are held by default until the memory size gate is live (CAPTURE-HOLD-ALL-1). With `SMARTMEMORY_CAPTURE_HOLD` on (the default, `0` turns it off), a SessionEnd parks its event in `<data dir>/captures/held-all/` and starts no worker, and a worker that finds pending events parks them there and exits without reading any transcript. One WARNING per event names the session. `SMARTMEMORY_CAPTURE_HOLD_OVER_MB` (default 50, `0` = off) applies when the hold is off: a transcript over it goes to `quarantine-large/` before any byte is read. `sm lifecycle release-held` (also `python -m smartmemory_app.capture_queue release-held`) puts parked events back in the queue once, newest per transcript first, and `--large` and `--dry-run` are supported. It is refused while the hold is on unless `--force`, and starts no worker, so follow it with `sm lifecycle drain`.
- Transcript capture no longer drops any part of a huge transcript, and no longer drops a capture when its worker grows (CAPTURE-HUGE-TRANSCRIPT-1, follow-up). A never-captured transcript over `CAPTURE_MAX_MB` is now captured from its first byte, one slice per queue pass: after each slice the rest is queued again behind the other waiting sessions, so a 500 MB file drains over several passes and never holds more than one slice in memory. `CAPTURE_MAX_RSS_MB` now defaults to 3072 (was 1024, measured peak 2,040 MB on a 610 MB store), and a worker past it hands the queue to a fresh worker instead of marking the item `skipped`. Session ends start at most `SMARTMEMORY_CAPTURE_MAX` capture workers (default 2, `0` = no cap), with one `HOOK-LOAD-CAP-1` line in `hooks.log` when a start is capped.
- Transcript capture no longer chokes on a huge transcript (CAPTURE-HUGE-TRANSCRIPT-1). Each SessionEnd now captures only the bytes the transcript gained since the last capture (a byte offset per transcript, kept under `captures/offsets/`), never the whole file again. A transcript over `CAPTURE_MAX_MB` (default 50) that was never captured is captured from its first byte in slices (see the follow-up entry above). A tail larger than the cap is captured in chunks of at most that size. A transcript that shrinks is captured again from the start with one warning. At most one capture is queued per transcript, a newer SessionEnd replaces the older queued one. A capture worker that finds another worker already running exits at once instead of waiting, and the running worker re-checks the queue before it releases the lock. A worker whose memory passes `CAPTURE_MAX_RSS_MB` hands the queue to a fresh worker (see the follow-up entry above).
- Lifecycle hooks no longer pile up on a busy machine (HOOK-LOAD-CAP-1). The `observe`, `learn` and `distill` hooks skip a run when `SMARTMEMORY_OBSERVE_MAX` (default 3), `SMARTMEMORY_LEARN_MAX` (default 2) or `SMARTMEMORY_DISTILL_MAX` (default 2) runs are already going, and the per-prompt `recall` hook skips when the 1-minute load average is over `SMARTMEMORY_HOOK_LOAD_MAX` (default 48). A skipped run logs one line to `hooks.log`, prints nothing and exits 0. Set any of them to `0` to turn that cap off. Re-run `sm setup` to pick it up.
- `sm folder sync ROOT --preset markdown|logseq|apple_notes [--watch SECONDS]` reads a folder of notes (Markdown, text, PDF) on your machine into the local daemon. Unchanged files are not re-ingested, edited files replace their memory, and a file missing from two complete scans in a row is deleted. Needs the new optional extra `smartmemory[folders]` (`smartmemory-connectors>=0.6.0`, not yet published, and `pypdf`). CONN-LOCAL-FS-1.
## 1.5.28 (2026-10-18)

- Setup no longer shows a provider key on screen while you type it. In 1.5.27 and earlier the key was visible on screen as you typed. Where setup saves the key is unchanged (your shell profile, and the OS keychain when available).

### CLI-POSTLAND-FU-1 (2026-10-18)

- The LLM entry-point guard (test-only) also gives no trusted-applier credit to a name imported inside a `try` whose handler can swallow an ImportError (`ImportError`, `ModuleNotFoundError`, `Exception`, `BaseException`, a bare `except:`, or a tuple holding one). A handler that re-raises stops the command, so it does not count as swallowing (r2, review r1 H2).
- `smartmemory setup` no longer shows a provider API key as you type it, for a new key or a replacement for a stored one. The two prompts in the local questionnaire now hide input like the remote login prompt already did.
- The LLM entry-point guard (`tests/unit/test_llm_entry_points.py`, test-only) credits a trusted config applier only when the called function exists in the scanned sources under its full path. A missing module or missing export earns nothing, so a command that swallows the failed import and then reaches an LLM call is flagged.
- Text a user can read no longer contains an em dash or a semicolon: command help, echoed messages, warnings, log lines that reach stderr and HTTP `detail` strings. The default of `--max-hops`, `--top-k`, `--limit`, `--timeout` and `--batch-size` moves from Click's `[default: N; x>=1]` suffix into the option help. A new test (`tests/unit/test_user_text_punctuation.py`) renders every command's `--help` and scans every string literal in `smartmemory_app/` so a new one fails.

### CLI-TEST-ENV-LEAK-1 (2026-10-18)

- Tests no longer leak provider variables into each other. Session-lesson tests called code that sets `LLM_PROVIDER`, `LLM_API_KEY` and `OPENAI_BASE_URL` straight in the process environment, which made 7 `test_setup_doctor.py` rows read `provider groq (from env LLM_PROVIDER)` when run after them. Those tests now use the new `provider_pin_isolated` fixture, and an autouse guard in `tests/conftest.py` fails any test that leaves a provider, model or key variable changed (names only, never values) and undoes the change. Test-only, no shipped code changed.

### CLI-GUARD-RESOLVE-1 (2026-10-18)

- The LLM entry-point guard (`tests/unit/test_llm_entry_points.py`, test-only, no product code) now refuses instead of resolving wherever a name might not be the trusted applier. A wildcard import in reach of a command makes the command an offender. Module identity is the full dotted path, so `smartmemory_app.untrusted.storage` no longer counts as `smartmemory_app.storage`. Every definition has its own identity, so a name defined twice in one scope earns applier credit only when each definition does. New row table `RESOLVE_ROWS` covers the reviewer's eight r3 variants plus `global`, `nonlocal` and nested-scope rows and the controls.

### SETUP-FRESH-CI-1 (2026-10-17)

- New fresh-install check for the `sm` CLI: `scripts/fresh_install_check.py` and `.github/workflows/fresh-install.yml`. It installs the built wheel into a clean venv with a throwaway `HOME`, then checks a keyless local `sm setup`, `sm doctor`, an add, search and decision round trip, the inherited `SMARTMEMORY_*` detection with poisoned variables, and a remote-mode setup against a local fake server. It prints `STEP <name> PASS|FAIL|SKIP` lines and needs no secrets. No product code changed.

### SETUP-RESUMABLE-1 (2026-10-17)

- `sm setup` now checks every step after it runs and saves its progress in `setup-state.json` next to `config.toml` (names and paths only, never a key). A re-run after an interrupted or failed setup resumes at the first step whose effect is gone (for example a deleted model or a daemon that died) instead of asking every question again. `sm setup --restart` starts over.
- `sm setup` ends with two new steps: it checks that the CLI really runs in the chosen mode (an exported `SMARTMEMORY_MODE` that overrides it is named, with the fix), and it saves, reads back and searches for a test memory through `sm add`, `sm get` and `sm search`, then deletes it. It prints the mode, tenant and workspace it checked against, and one line on how to change the mode later (`sm config mode`, or the env variable for one shell).
- New `sm setup --yes` (`-y`) accepts every default with no prompt (local mode unless `--mode remote`, which then needs `--api-key` or `SMARTMEMORY_API_KEY`).
- Remote setup now runs the same checked steps (login, hooks, mode, save and recall). Every failed step prints one `Fix:` line.

### CLI-FU-SWEEP-1a (2026-10-17)

- `sm report --zip` and `sm report --send` no longer put env-sourced values (team id, LLM provider and model, embedding provider, data directory, workspace id) in the support archive. Every member (doctor, environment, config, both log tails) now prints them as `$NAME (env)`, the same masking `sm doctor` uses. Your own message text is left as you wrote it. (SUPPORT-BUNDLE-REDACT-1)
- The launchd auto-start files (`ai.smartmemory.daemon.plist`, `ai.smartmemory.worker.plist`) no longer contain your Groq key in plain text. The daemon and the worker read it from the OS keychain (or your shell profile) when they start. `sm setup` copies a key that only lives in your shell into the keychain, and says so when it cannot, instead of claiming the worker is enabled. Re-run `sm setup` to rewrite an existing plist without the key. (SETUP-PLIST-PLAINTEXT-KEY-1)
- `sm doctor` now reports WARN, not FAIL, when it could not get an answer for a reason on your side: an unreadable config file, the hosted service not answering (offline), a non-local LLM endpoint not answering, or the local SQLite store being locked by another process. Each row starts with `not checked:`. A definite bad answer (invalid TOML, service reports not ready, local LLM server refusing, corrupt store) is still FAIL. So `sm setup` no longer stops on these. (DOCTOR-CANNOT-CHECK-WARN-1)
- The model download progress lines now show a slow but healthy download as moving. Hugging Face's Xet downloader reports network bytes and written bytes separately, and the CLI used to drop the network count and the speed, so a download could sit at 0 bytes with no new line until the file was rebuilt. The line now follows the larger of the two counts (never their sum) and ends with the speed, for example `, 1.5MB/s`, once the downloader has reported one. (CLI-SETUP-UX-FU-F2)
- `sm setup` no longer copies a proxy login into the launchd auto-start files. A proxy variable such as `HTTPS_PROXY=http://user:pass@host:3128` is written as `http://host:3128`, and setup prints a warning that names the variable (never its value) and says how to give the background service a login-free proxy. (CLI-FU-SWEEP-1a H1, SETUP-PLIST-PLAINTEXT-KEY-1)
- Re-running `sm setup` no longer loses a Groq key that only the old launchd auto-start files held. Setup now reads the key from the installed files, saves it to the OS keychain and checks it reads back, and only then rewrites them without the key. If the keychain cannot take it, the old files are left as they are and setup prints one line saying how to fix it. (CLI-FU-SWEEP-1a H2, SETUP-PLIST-PLAINTEXT-KEY-1)
- The `sm report` support archive now masks the exact secrets and ids this machine supplied, in every member including `message.txt`: provider keys of any length, any env value named like a key, token, secret or password, and team, workspace and tenant ids from the environment and the config, even when the id is purely numeric. It matches the JSON-escaped, repr and URL-quoted forms too, so an id inside a JSON log line no longer survives. `sm doctor` no longer leaves a numeric team id visible either. (CLI-FU-SWEEP-1a H3, SUPPORT-BUNDLE-REDACT-1)
- `sm setup` no longer prints your provider key. When it cannot write your shell profile it now says `export GROQ_API_KEY="<your key>"` instead of the real line, the key prompt shows only the last four characters of a stored key (it used to show the first eight too), and setup errors from the keychain, the launchd load, the shell profile and the remote login are masked by the exact key value, not just by common key shapes. `redact_credentials` takes an optional list of exact secrets to mask. (CLI-FU-SWEEP-1a H4)
- `sm doctor` now reports WARN, not FAIL, when the operating system will not let it read a healthy local store or config: a SQLite file without read permission, a data folder it cannot enter, a directory in the store's place, a read-only volume or an I/O error. The row says `not checked:` and names the file to fix. A store that reports damage (`file is not a database`, `malformed`) is still FAIL. (CLI-FU-SWEEP-1a H5, DOCTOR-CANNOT-CHECK-WARN-1)
- `sm setup` now decides how to copy an env value into the launchd auto-start files from the variable's name, never from what the value looks like. Every `*_PROXY` and `ALL_PROXY` variable (any case) is read as one proxy URL and its login is dropped whatever the password holds (a comma, slash, `@`, colon or `%`-escape, with or without a scheme). Before this, a scheme-less proxy whose password held a comma was copied whole. `NO_PROXY` and `HOME` are copied as they are, and any other variable is refused until it has a rule. (CLI-FU-SWEEP-1a r2 H1)
- Re-running `sm setup` no longer loses the Groq key that old launchd auto-start files hold when this shell also has the key (for example after pressing Enter to keep it) and the OS keychain cannot store it. Setup now checks, right before it rewrites the files and whatever the key's source, that the background service can read a key from the keychain or your shell profile afterwards. If it cannot, both files are left byte-identical and setup prints one line saying how to fix it. (CLI-FU-SWEEP-1a r2 H2)
- The `sm report` support archive now masks every supplied secret and id at any length and in any character class, as a whole token: a one-letter or two-letter team, workspace or tenant id, a short all-letter id that is the whole message, and a provider key, secret or password that is all digits. Before this, a short all-letter id was masked only after a quote or `=`, so a message that was just the id left the machine. Overlapping values are masked whole in one pass. A bare number under a token-budget name (for example `MAX_TOKEN`) still stays visible. (CLI-FU-SWEEP-1a r2 H3)
- The `sm report` support archive now masks a short supplied id or secret that sits right after an escape sequence, in every member. In JSON-escaped text a newline before the id is written as a backslash and the letter `n`, and the letter used to hide the id from the whole-token match, so the id survived in `message.txt` and in JSON log lines. A backslash escape (`\n`, `\t`, `\r`, `\b`, `\f`, `\uXXXX`, `\xXX`) or a URL `%XX` escape now counts as a token boundary, in one matcher shared by `sm doctor` and both archive passes. An id that is part of a longer word (`xabcx`, `abcdef`) still stays visible. (CLI-FU-SWEEP-1a r3 H3)
- `sm doctor` now warns that no model is chosen for a local provider (Ollama or LM Studio) even when `OPENAI_BASE_URL`, a provider key or a pinned provider is set, instead of showing PASS. An explicit endpoint is still probed first.

### CLI-FU-SWEEP-1b (2026-10-17)

- TOUR-ASK-FU-H1: the capture worker is now an explicit exemption in the LLM entry-point guard (`tests/unit/test_llm_entry_points.py`). Its Groq pin is product policy, so it never applies the configured provider. Test-only, no product change.
- TOUR-ASK-FU-M1: the LLM entry-point guard now checks every Click command, not every module. A new command that reaches core's LLM (directly, through a same-module helper or a wrapper helper) without `apply_runtime_config()` fails the guard unless it is listed with a reason. Test-only, no product change.
- WORKSPACE-PROP-BOUNDARY-1 (smart-memory arms): the local daemon's `POST /memory/ingest` and `PATCH /memory/{id}`, and the `sm add` daemon-down fallback, no longer let a caller property choose the workspace. A caller `workspace_id` is dropped with a warning, and the workspace stamped from the request scope still applies. Importing an OKF or JSONL file with `--mode direct` and the MCP `memory_add` tool are not covered: they live in the core and MCP repos.
- WORKSPACE-PROP-BOUNDARY-1 (r1 HIGH-1): the same filter now drops a caller `workspace_id` at every level of the `metadata` chain (`properties.metadata`, `metadata.metadata`, any depth), not only the top level, because core lifts a nested `metadata` onto the node before it writes. `PATCH /memory/{id}` kept the stored workspace only for the flat key, so a nested value could move an item in both merge and replace mode. Covers the daemon ingest, PATCH and daemon-down fallback arms.
- TOUR-ASK-FU-M1 (r1 HIGH-2): the per-command LLM guard credits a config applier only when it is called, not when it is imported, and follows module-qualified wrapper calls (`from smartmemory_app import helper` then `helper.invoke()`, `import smartmemory_app.helper as h`, the dotted form). Names resolve per scope, so a local variable that shares a name with an import no longer counts as that import, and a command's own decorator is not read as a call. Test-only, no product change. Every shipped command still passes.
- TOUR-ASK-FU-M1 (r2 HIGH-2): the per-command LLM guard now credits a config applier only when the called name is bound to the real wrapper function (`storage.apply_runtime_config`, `storage.get_memory`, `worker_entry.run_configured_worker`), not when the call is merely spelled like one. Names resolve scope by scope the way Python does (local imports, `x = a.b` aliases, nested defs, `global`, re-exports from wrapper modules), so `from smartmemory.utils.llm import call_llm as get_memory` then `get_memory()` is a sink call and is flagged. A name with no binding, an attribute on an object, an uncalled nested def or lambda, or a name bound two ways earns no credit. A command decorator imported from Click under any name is now recognized. Test-only, no product change. Every shipped command still passes.

## 1.5.27 — 2026-10-17

- Setup and first-run hardening from the 2026-10-17 demo feedback: pins `smartmemory-core==1.5.27` and `smartmemory-mcp==1.5.23`. Ships the `Unreleased` sections below: CLI-TENANT-1, LOCAL-DAEMON-1, TOUR-ASK-502-1, CLI-WORKSPACE-UX-1, CLI-ENV-DETECT-1, SETUP-DOCTOR-1, CLI-SETUP-UX-1, BENEFITS-WORDING-1, plus the SM-SETUP-BATCH-1 integration glue. The per-unit headings keep their `Unreleased` labels.
## Unreleased - CLI-TENANT-1 (2026-10-17)

- `sm ask` in local mode with no LLM provider key now exits non-zero before any request. The error names the missing key (the configured provider's, or all supported ones), and gives `export <KEY>=...`, `sm restart` and `sm setup`. The keyless excerpt listing moved behind `sm ask --extractive`. A daemon that answers extractively although this shell has a key now says it needs `sm restart`.
- Remote mode: when the workspace the CLI sends (`SMARTMEMORY_TEAM_ID` or the config file) differs from the default workspace of the API key's login (`/auth/me`), every remote command prints, once per run on stderr, both workspaces, the tenant, the API URL and how to switch. An empty search, list or recall result from such a workspace says so instead of reading as "no memories". New module `smartmemory_app/preflight.py`.

## Unreleased - LOCAL-DAEMON-1 (2026-10-17)

- `sm setup` (local) now names what is wrong when the daemon does not come up, with a one-line fix per case: port taken by another program (names the process), daemon crashed and left `daemon.pid`, auto-start pointing at a Python that no longer exists, required model files missing, daemon up but degraded. The raw reason stays in a `Detail:` line. On success it prints `daemon running at http://127.0.0.1:<port>`.
- `daemon.daemon_health()` returns `(ok, detail, fix)` for the doctor's daemon row. It is read-only and never raises. The logic lives in the new `daemon_diagnosis.py`.
- `start_daemon` removes a leftover `daemon.pid` (or `.daemon.stop-<pid>` request) only when its recorded process is gone by exact pid check, and never while a daemon is answering.

## Unreleased - TOUR-ASK-502-1 (2026-10-17)

- `sm ask` (and the tour's ask step) no longer fails with "502 Bad Gateway" when the Claude Agent SDK happens to be installed in the same Python. A `groq` or `openai` setup now pins its own default model (`openai/gpt-oss-120b`, `OPENAI_MODEL` or `gpt-4o-mini`), as `gemini` already did, so core no longer prefers the `claude` CLI, which exits 1 when it is not logged in. `claude-agent` and `none` keep core's default. An explicit `SMARTMEMORY_LLM_MODEL` still wins.
- `sm worker` and `smartmemory worker --loop` now apply the configured provider before running, like the daemon and the background worker already did, so Tier-2 extraction no longer goes to the Claude Agent SDK on a `groq` or `openai` setup. Both worker entry points share one helper (`worker_entry.run_configured_worker`), and a table test covers every entry point that can reach an LLM. `anthropic` and `deepseek` setups stay on core's default: core has no non-SDK route to pin them to.
- Ask failures show their reason. The daemon's 502 detail names the error type. The tour shows `HTTP <code>: <server detail>` instead of the bare status line. The hosted `sm ask` shows the service's 502 detail (503 stays hidden, it names server settings).
- Handled failures are reported (when crash reports are on): every daemon route that answers 5xx through `HTTPException` (except the by-design 501 of remote-proxy mode), the tour's ask failure and empty answer, the tour's "seeded content not returned" degradation, and a tour run that fails.

## Unreleased - CLI-WORKSPACE-UX-1 (2026-10-17)

- New `sm workspace list | create <name> | switch <name|id|auto> | current`, in both modes. Remote: the list is what the web console can select (`/memory/workspaces` minus system teams, names from `/memory/teams`), `switch` writes `team_id`, `current` compares the CLI's workspace with the console's default for the same account (`/auth/me` `default_team_id`, the field the console opens) and says MISMATCH loudly, `--check` exits 1. Local: named workspaces and a pin in `workspaces.toml` next to the config, `sm add` and `sm recall` send the pin, `list` counts the tags in the store.
- Every memory command prints one header line on stderr naming mode, tenant and workspace (`[smartmemory] mode=... tenant=... workspace=...`). Hidden with `sm --quiet`, any `--json` flag, or `SMARTMEMORY_QUIET=1`. Never on `lifecycle` hooks. The remote tenant comes from the identity cached by the last `sm workspace` command, so the header makes no network call.
- Fix (CLI-WORKSPACE-UX-1 round 1): the header and the request now name the same workspace. With `SMARTMEMORY_WORKSPACE_ID` set, `sm add` and `sm recall` used to print that workspace but send none (the daemon is another process and cannot see the CLI's env), so the item was stored untagged. The env var, then the pin, is now sent explicitly on both the daemon path and the daemon-down fallback, from the same resolver the header reads. A workspace you pass as a property can no longer override it: `sm add --prop workspace_id=...` is refused ("Reserved properties"), and the daemon and fallback stamp the request's workspace over any caller property.

- `sm doctor` now starts with a pass/warn/fail table of what the CLI will actually use: Python and venv, config path, active mode and which source won, inherited `SMARTMEMORY_*` variables (names and the file that exports them, never values), API key presence, tenant and workspace against the web identity (`/auth/me`), LLM provider and key presence, daemon or service health and version, and graph backend. Each failing row has a one-line fix. `--json` prints the same rows. Exit code 1 on any FAIL. A check that cannot run is a WARN naming what was not checked.
- `sm setup` runs the table at the end, and `sm tour` runs it before starting. A FAIL stops the tour and prints the fix.
- The table reads this project's `sm env` decisions (CLI-ENV-DETECT-1) and never prints a `SMARTMEMORY_*` value: an env-set URL, workspace, team id or data dir shows as `$NAME`. A stopped daemon is a warning, since commands fall back to running in-process.
- Review fixes (fix round 1): every row asks the resolver the CLI uses instead of re-deriving it. The hosted workspace is the one `RemoteMemory` sends (new `remote_backend.resolve_team_id`), with a WARN when the web console opens a different one. The local workspace names the source `recall_format.derive_workspace_id` used. The LLM row reports provider, model and endpoint from core `provider_pin`, `get_default_model`, the extractor's base URL and `call_llm`'s route order after the CLI's own config translation (`config.set_derived_env`, `storage.pin_llm_model`), probes that endpoint, and covers `LLM_PROVIDER`, `LLM_API_KEY`, `OPENAI_MODEL` and Bedrock. An unreadable keychain or shell profile (new `setup._profile_lookup`) turns the LLM row into a WARN that names it. Every line `sm doctor` prints, text and `--json`, including the older Network and Storage lines, shows env-sourced values as `$NAME (env)`.
- Review fixes (fix round 2): the LLM row now reports what core would actually send. Doctor runs core's real extractor up to the network call, with sockets blocked and the send functions stubbed, and reads the model, endpoint and refusal from that run. A model rewritten by core shows as `sent as <model>`, an `EXTRACTOR_*` env override is named as `$NAME`, and a core config file core could not read turns the row into a WARN. Log records printed while doctor runs (core warnings included) mask env values the same way the table does.
- Tests: an autouse fixture restores `SMARTMEMORY_*` variables and the `env_pin` state after every test, because applied project overrides leaked into later tests.

## Unreleased - CLI-ENV-DETECT-1 (2026-10-17)

- New `smartmemory_app.env_sources.inherited_vars()`: lists every `SMARTMEMORY_*` variable the process inherited, with the shell startup file and line that exported it (`~/.zshrc:42`) and this project's saved decision (`use`, `ignore`, `override` or undecided). Names only, it never reads or returns a value. `SMARTMEMORY_ENV_CHECK=0` is a meta switch and is never listed.
- Every `smartmemory` command (setup and tour included) now checks for undecided inherited `SMARTMEMORY_*` variables. In a terminal it lists them (names and where they were exported, never values) and asks once: use them, ignore them for this project, or override them with a project value. Without a terminal it prints one WARNING line naming them and `smartmemory env`, and never prompts. Hook commands (`lifecycle`) and `doctor` stay quiet. `SMARTMEMORY_ENV_CHECK=0` turns the check off.
- Decisions are stored per project (git top level, else the directory) in the existing user config file under `[projects."<path>"]`. `ignore` removes the variable for that project, `override` replaces it, `use` keeps it. New precedence: flag > project decision > environment > config file > default. Secrets (`*_KEY`, `*_TOKEN`) can be used or ignored but not stored as an override.
- New `smartmemory env` (also `smartmemory config env`): list, `set NAME use|ignore|override [VALUE]`, `reset [NAME]`.
- Fix: `smartmemory config KEY VALUE` and remote login no longer write inherited `SMARTMEMORY_*` values (team id, data dir, API URL) into the config file. `load_config(apply_env=False)` reads the file layer for read-change-save.
- Fix: a config file that exists but cannot be read or parsed is never rewritten. `smartmemory env set/reset`, the first-command prompt, `save_config()` (setup, `config`, login) and first-run auto-config now stop with one line naming the file (`Cannot update <path>: it is not valid TOML (line N). Fix or remove it, then retry.`) instead of replacing the user's settings with defaults. The first-command prompt prints that line and your command still runs. Read-only paths are unchanged.
- Fix: a config file with invalid UTF-8 no longer crashes read-only commands. They read it as empty and log one WARNING naming the file, the same arm as malformed TOML.

## Unreleased - SETUP-DOCTOR-1 (2026-10-17)

- `sm doctor` now starts with a pass/warn/fail table of what the CLI will actually use: Python and venv, config path, active mode and which source won, inherited `SMARTMEMORY_*` variables (names and the file that exports them, never values), API key presence, tenant and workspace against the web identity (`/auth/me`), LLM provider and key presence, daemon or service health and version, and graph backend. Each failing row has a one-line fix. `--json` prints the same rows. Exit code 1 on any FAIL. A check that cannot run is a WARN naming what was not checked.
- `sm setup` runs the table at the end, and `sm tour` runs it before starting. A FAIL stops the tour and prints the fix.

## Unreleased - CLI-SETUP-UX-1 (2026-10-17)

- `smartmemory setup` numbers every step: `[n/N] <step> ... (about <estimate>)` before it runs, then a done or failed line with the elapsed time. Estimates are constants in the new `smartmemory_app/setup_steps.py`, measured in a clean venv with an empty cache (spaCy model about 70 s, embedding model about 2 min, helper models about 5 min). Output is plain lines, so pipes and CI logs get no control characters. On a terminal long steps also show the existing spinner.
- Model downloads in setup now print throttled newline progress lines (`Downloading the local AI model: 12.0 MB of 86.2 MB (14%)`) by reusing `hf_progress.py`. The helper models (search and reranker) are now their own counted step instead of being folded into the embedding step.
- The setup TUI progress screen shows the same counter, estimate and elapsed time per row. The tour title shows `[n/7]`.
- The local model choice (ollama, lmstudio) now defaults to none, in the text prompt and as the first, highlighted row of the TUI model screen, with one line saying what you lose and how to add one later (`sm config llm_model <model name>`). The TUI Skip button is gone because none replaces it.
- Fix: `hf_progress._DownloadBar` lacked the tqdm display methods the Hugging Face Xet reporter calls, which printed an `AttributeError` traceback during downloads.
- Setup choice lists and TUI choice text no longer use em dashes or semicolons.
- Fix round 1: setup prints an estimate only for steps that were measured. The daemon start and daemon stop steps have none (they touch launchd and cannot be timed safely), so they show only the real elapsed time. Choosing no model for ollama or lmstudio now really turns LLM extraction off (`llm_key_present()` is false and no placeholder key is set), and setup ends with the line that says how to turn it on. Setup asks again whether the daemon is running after the downloads, as it did before this unit. `sm tour`, `sm explore`, the setup TUI and the `sm import` progress bar start only when stdin, stdout and stderr are all terminals (`console.interactive_terminal`), so piped output holds no escape codes. Repaired the TUI warm-up message so it keeps the tested wording without a semicolon.
- Fix round 2: a local provider (ollama, lmstudio) with no model now turns LLM extraction off everywhere, not only in the status flag. Setup sets no `OPENAI_BASE_URL` for it (that endpoint alone let core queue extraction on every save), and `apply_runtime_config` holds core's LLM route check off while no model is chosen, so a key already in your environment or the Claude Agent SDK cannot switch it back on. The daemon start line and the save warning say `LLM extraction is off until you pick a model`. `sm worker` now applies the saved provider settings first, as the background worker does, and an ollama `llm_base_url` override applies once a model is set.

## Unreleased - BENEFITS-WORDING-1 (2026-10-15)

- README: removed benefit claims our measurements do not support. The "under 200ms" CLI line now gives the measured warm `sm add` time (about 210 ms, version 1.5.16) and first-add time (about 0.9 s). The "2 minutes" setup time, the "4ms", "740ms" and "96.9% entity F1" figures, "no more re-explaining" and "the same mistake isn't repeated" are gone or reworded as aims. This text reaches PyPI only at the next release.

## Unreleased - HUB-DOCS-LINK-1 (2026-10-15)

- README: Links section now lists the SmartMemory Hub (plugin and integration marketplace, hub.smartmemory.ai).

## 1.5.26 — 2026-10-09

- Hotfix: pins `smartmemory-core==1.5.26`, which bounds `tree-sitter<0.26`. With tree-sitter 0.26.0, `smartmemory code bundle` on a real TypeScript tree crashed with a segfault (exit 139).

## Unreleased - CODE-BUNDLE-CLI-1 (2026-10-08)

- Repo references renamed `smartmemory-*` -> `smart-memory-*` in docs, scripts and config (INFRA-REPO-RENAME-1).

- Final bundle fixes: partial snapshots preserve collection failure paths with colon characters, Unicode names and filename-less errors. CLI regression coverage uses real audit-hook traversal failures. Core validates every declared nested record and reports unavailable membership inputs explicitly.
- `smartmemory code bundle <path> --repo <id> --out <file> [--language ...] [--exclude ...] [--allow-partial] [--fields full|minimal]`: writes a store-free local snapshot of a checkout (entities with `item_id`, relations with `edge_state`, source identity, `resolution_dependencies`, completeness). It never calls `get_memory`, opens no graph, vector store or embedder, and uploads nothing. The file is written atomically (temp file in the `--out` directory, then `os.replace`); a refusal creates no file and leaves an existing `--out` untouched. `--allow-partial` keeps good files when others fail to parse (exit 0, `complete=false`, a `[code:bundle] warning: incomplete` line naming the failed paths). `--out` inside the checkout and not git-ignored prints a warning. There is no `--commit-hash` flag.
- Fix round 1: the snapshot write refuses NaN/Infinity (`allow_nan=False`, prior file kept, no temp left), and `--fields` help names the forge/stratum code-graph consumer (STRAT-CODEGRAPH-1: minimal by default there, full opt-in). The CLI default stays `full`.
- The wrapper now depends on `smartmemory-core[typescript]` (tree-sitter TS/JS grammars moved to that extra).

## Unreleased - CODE-INDEXER-HARDEN-1 U5 (2026-10-08)

- CODE-INDEXER-HARDEN-1 (F25, F28, F29): hosted `prepare_code_index` stamps dirty-aware provenance (`<HEAD>-dirty-<fingerprint>` for uncommitted or untracked changes, with a WARNING) and sends `repo_identity` so the service refuses a repo name owned by a different checkout. The hosted CLI reports the server's `embeddings_generated` instead of always warning that hosted indexes have no embeddings (the warning stays for older services).

## Unreleased - CODE-CALLSITE-COVERAGE-1 build

- Point user-facing links at https://www.smartmemory.ai (the web app had no app.smartmemory.ai DNS until 2026-10-08, and it now only redirects to www). Filed as PLAT-APP-SUBDOMAIN-1.
- CORE-HOLD-RECEIPT-1 round 2: Preserve held receipts through local and hosted storage, daemon, CLI, lifecycle and tour consumers. Describe searches against existing memory when no tour seed was stored.

- Show shared source call-site extraction status and resolved CALLS edges separately in local and hosted code-index summaries.

- Integrated FRAMEWORK with Wave B, preserving scoped liveness and diagnostic evidence.

Notable, **user-facing** changes to the `smartmemory` distribution package. The wrapper is thin — it pins an exact `smartmemory-core` version and the two move in lockstep — so entries here highlight what a release *delivers* (features, fixes, security), not routine version-pin bumps. For full internal detail, see the `CHANGELOG.md` shipped in the `smartmemory-core` distribution. Loosely follows [Keep a Changelog](https://keepachangelog.com); not every patch release gets an entry.

## [Unreleased]

- U5.21: local `search`, filtered widening, the gate-ON wildcard window and `recall` (query, workspace and orient arms) no longer read a short page as exhaustion while core reports its answer partial (`read_gate_scan_budget_spent`, `complete` False and the other coverage entries). Gate ON they keep widening, stop at the gate's scan budget (a fetch of 1000 or more) with one named WARNING, and the wildcard cap refusal says whether core was partial or full. A core refusal that the two optional-context degrade sites (snapshot frame, decision lookup) swallow is recorded in the trace without a second WARNING (`record_hook_degradation(..., logged=)`). Gate OFF output, calls and logs are the legacy ones, and the signatures are unchanged. Not wrapped here: the raw `_graph.search_nodes` decision lookup (C-38) and the intake port binding (the flip unit).
- U5.21 fix round 1: gate ON, every fetch of `search` (filtered loop) and `recall` (first fetch and every doubling) is clamped BEFORE the call to `min(lane_gate.DEFAULT_MAX_SCAN, read_port.MAX_PAGE_LIMIT)` (200), the widest a gated search can ask core, so recall no longer reaches 1536 and the gate-ON stop is said as a partial answer, not "candidates exhausted"; rows a callee returns past the fetch are not used. `search` and `recall` return the same plain list/str with core's partial reasons on it (`PartialRows`/`PartialText`, plus `fetch_bound` when the wrapper's own bound stopped the loop). `record_hook_degradation` loses its `logged` parameter: "already logged" is read from the exception through `smartmemory.refusal_logging`, gate ON only, so the gate OFF log is the base's. A caller-supplied count in a WARNING is rendered bounded.
- U5.21 fix round 2: gate ON, every fetch site (`search` unfiltered and per group, filtered widening, `recall` query/workspace/orient, the orient snapshot lookup) uses core's `gated_fetch_bound`, so no row a callee returns past the fetch is matched or shown. A recall stop at the 200 bound carries `fetch_bound` whether core said partial or the page came back full (it was a plain `''`). A failed snapshot or decision lookup is carried on the answer as `snapshot_lookup_failed` / `decision_lookup_failed` instead of reading as none. OFF unchanged.

- U5.21 landing (tests only): the gate-ON refusal row of `tests/unit/test_gated_output_wrapper.py` opens the Lite intake door (`sm2_intake`) before searching, because core U20.BIND1 binds an empty intake port on every host and a bare host no longer refuses. The row still asserts the typed refusal and one origin WARNING.

- FORWARD-MERGE-2: main forward-merged into 2.0 again (wrapper release 1.5.27: sm doctor, numbered setup steps, inherited `SMARTMEMORY_*` detection, `sm workspace`, the configured-provider fixes for `ask` and the worker). No conflicts. `pyproject.toml` takes main's 1.5.27 and its core pin, because 2.0's version and pins have only ever been main's release commits. Test-only follow-up: main's new `[smartmemory] mode=... workspace=...` stderr header broke CLI output asserts, so six tests (`test_cli`, `test_why`, `test_tui`, `test_save_return_compat`, `test_work_graph_wrapper`) set `SMARTMEMORY_QUIET=1` as main's own tests do, expect `properties=None` for an empty scope, and fake a terminal for the `explore` refusal check. No product code changed.
- FORWARD-MERGE-1: main forward-merged into 2.0 (wrapper releases 1.5.17 to 1.5.26 and the Windows, remote-parity, diagnostics, code-bundle and hold-receipt fixes). Held ingest results and the hidden hook origins on wildcard search keep working beside the U4.32 and U5.22 receipt arms.

- U4.32: prepares the local save return and work status for core's save receipt, with no switch and no change while core still returns an id string. `smartmemory_app.save_return` reads either arm: a legacy id string or dict (queued, held) is returned as it is and nothing is imported, and a receipt (object or wire dict) reads as its subject id, never `str(receipt)`, with a G98 "Saved, extraction skipped" summary. An admission rejection is a typed `SaveRejected` and an unreadable or non-save receipt a typed `SaveReturnRefused`, each with one WARNING, never an id. `storage.ingest` uses it on both return paths, so an async receipt becomes the usual `{item_id, queued, run_id}` dict plus a `receipt` key. `work_graph.get_local_status`, `open_local_status`, `project_local_status` and `local_status_capability` project core's live, retained and expired run status through the actor and workspace gate: an unseen, foreign, hidden or revoked run reads as one uniform unknown, and a core without the status adapter is `LocalStatusUnavailable` (explicit, with one WARNING), never an empty status. Nothing under the legacy save path calls them yet (the adapters lane wires the callers). First status read installs core's additive `wg_*` tables on the local `memory.db`.

- U4.32 review fix: `open_local_status` now checks every core module it opens with (`OPEN_DEPENDENCIES`) at one boundary and refuses a missing one with `LocalStatusUnavailable` and one WARNING, instead of letting a raw `ModuleNotFoundError` out. `resolve_save_return` refuses (typed, one WARNING) a receipt when the core cannot read status badges. No change on the legacy path or while core returns an id string.

- U4.32 review fix 2: every name the local status path takes from core (16 module and symbol pairs in `work_graph.STATUS_IMPORTS`, from which `OPEN_DEPENDENCIES` is now derived) is resolved at one boundary before use. A core module that imports but lacks a needed class or function now refuses with `LocalStatusUnavailable` and one WARNING naming the module, the symbol and what is lost, instead of a raw `ImportError`, and an ImportError raised inside a module's own import is named with its cause rather than reported as an absent module. `get_work_graph` resolves its two names the same way and raises `WorkGraphUnavailable`, an `ImportError`, so its existing callers see the same exception family. The `storage.ingest` consumer census test now resolves every import form and fails on a reference it cannot follow.

- U4.32 review fix 3 (tests only, rule 4): the `storage.ingest` consumer census fails closed on the dynamic-import and module-registry surface. `importlib.import_module` and `__import__` are followed under any alias (`from x import y as z`, `import x as y`, `builtins`, as a call receiver) when the module name is a constant, and anything else raises AssertionError naming file:line: a name read at run time, a relative name, the loader or `importlib`/`sys`/`builtins` held as a value, `sys.modules` used other than by a constant key, a star import of those modules, or the module name as a bare string. The two packages keep copies of the helper, pinned to one hash.

- U5.22: local `sm search "*"` (wildcard) now lists intake-only items and every wildcard row carries the extraction `read_status` when `sm2_search_visibility_gate` is ON (the snapshot scan could not see receipts). Recall lines add an `[extraction_pending]`-style tag only when a status is present. Gate OFF is unchanged. On the gate-ON arm the wildcard now returns core's own merged enumeration (membership, edit and tombstone precedence, origin filters, status on every row) instead of merging onto the graph snapshot; a full window at the cap, or a core page larger than the window it was asked for, raises `WildcardEnumerationOverflowError` with one WARNING. Every storage site that serializes a core result (search, grouped search, filtered search, get, wildcard) checks the carrier first (`_result_dict`), so a malformed `read_status` is a typed `MalformedReadStatusError` with one WARNING, never `to_dict()`'s raw error or a copied stateless dict.

- U4.42: adds `smartmemory_app.save_caller`, the caller seam for a receipt save, with no switch and no change to `add` or `ingest`. `build_save_call` makes one frozen `SaveCall` carrying a stable retry key (a supplied `idempotency_key` verbatim, or a minted `<seam>:<uuid4 hex>` when none is given), an explicit `wait` (`stored`, `extracted` or omitted) and the caller's own producer namespace; submitting the same call again sends the same key and request. `storage.save(call)` submits it to `SmartMemory.save` under the same write lock as `ingest` and reads the receipt with `save_return`. It never falls back to `add` or `ingest`: core's `SaveNotEnabled`, `SaveRequestError` and `IncompatibleWait` pass through unchanged, a memory with no `save`, a legacy return from `save`, and hosted mode are each one typed `SaveCallRefused` with one WARNING. Nothing on the legacy save path imports it, so there is no change until core's common-receipt facade is enabled.

- U4.42 review fix (round 2): one rule tells a receipt from a legacy save return (`is_receipt_arm`): a subclass of core's `Receipt`/`ReceiptRefusal`, a lookalike named like one, a receipt from another copy of core and any mapping with `schema_version` are all the receipt arm, and every receipt is read through core's own `Receipt.to_dict` and `decode_receipt`, so a subclass can no longer hide a rejected admission. The retry snapshot is now rebuilt from plain JSON types without calling any copy hook and stored as bytes, so a caller's object can never change what a retry sends; a value that is not plain JSON, an unreadable snapshot and a `submit` of something that is not a `SaveCall` are each one typed, logged refusal. In a core without `smartmemory.refusal_logging` the cause of a refusal is chained, never rendered, so it cannot raise.
- U4.42 review fix: a `SaveCall` now holds a deep, read-only snapshot of its request (`FrozenRequest`), so changing the dict you passed in, or anything nested in it, can no longer change what a retry sends under the same key. Every new failure on the save path is a typed `SaveCallRefused` with one WARNING and a refusal mark, never a raw exception or a second WARNING: the memory cannot be opened, the data directory cannot be resolved, the write lock cannot be taken or is held, and a request that cannot be copied. `save_return` marks its own refusals and admission rejections (`SaveReturnRefused`, `SaveRejected`) at the producer, so the boundary above does not log them again. Still dormant: no switch, no change while core returns an id string.
- U4.42 review fix (round 3): a receipt is now recognised before its shape, so a receipt that also is a string or a mapping is still refused when it carries a rejected admission, and `resolve_save_return` always reads a receipt through core's own export. A failure that core already logged is refused without a second WARNING, and a return that cannot be inspected is refused on the first failure. No switch; nothing reaches this path until core returns a receipt.
- CLI-SEARCH-PROP-ORDER-1: `sm search --project X "query"` (property flags before the query) no longer errors with "Unsupported property option or missing value". Property flags now work in any position on every property-taking command (`add`, `search`) through one shared `PropertyCommand`; `--help` shows the flag-first order.

## [1.5.25] - 2026-10-09

- Pins `smartmemory-core==1.5.25` (now with the `[typescript]` extra, which carries the tree-sitter TS/JS grammars).
- New `smartmemory code bundle <path> --repo <id> --out <file>` writes a store-free local snapshot of a checkout (entities, relations, source identity, `resolution_dependencies`, completeness) without opening a memory store or uploading anything. `--fields minimal` gives the lean form, `--allow-partial` keeps good files when others fail to parse (CODE-BUNDLE-CLI-1).
- Pins `smartmemory-mcp==1.5.21` (latest published MCP).
- Core mirror rework (DIST-LITE-SYNC-1) ships closed by default: nothing changes for ordinary add, ingest or export.

## [1.5.24] - 2026-10-08

- Pins `smartmemory-core==1.5.24`: Lite (SQLite) memory never opens a Redis socket unless one is configured (CORE-LITE-REDIS-PROBE-1), plus the 2026-10-08 core security hotfixes.

- `sm code index` now indexes every supported language present (Python and TypeScript/JavaScript, including `.mjs/.cjs/.mts/.cts`) by default instead of Python only; `--language` (alias `--languages`) narrows it (CODE-INDEXER-HARDEN-1 F32). Under the default, a TS/JS file that fails to extract is skipped with a warning instead of refusing the whole index; passing `--language typescript` makes such a failure refuse.
- Prompt and session-start hooks no longer time out in Claude Code. `smartmemory lifecycle recall` and `lifecycle orient` now stop after 8 seconds (set `SMARTMEMORY_HOOK_DEADLINE` to change it). On overrun they add no context for that prompt, write a warning with per-phase timings to `hooks.log`, send at most one anonymous `hook_deadline_exceeded` event a day (no prompt text, no paths, honours `SMARTMEMORY_CRASH_REPORTS=0`) and exit cleanly. The prompt is still saved first, so the turn is remembered. The hooks also skip the daemon connection when no daemon is running, and wait at most 1.5 s to connect when one is. `smartmemory setup` now gives the SessionStart and UserPromptSubmit hooks a 15 s timeout when none is set, and keeps any timeout you chose.
- Add a real SQLite lifecycle golden through the local API, verifying persisted rows, search, recall, clear and empty storage, with no network allowed. The four lite-mode Redis probes it catches are declared as a strict known gap (CORE-LITE-REDIS-PROBE-1).
- Code index accepts recoverable grammar partials with visible spans and coverage, reports clean/partial/failed counts and publication outcomes, and retains successful file checkpoints for retry (CODE-PARSE-DIAGNOSTICS-1).
- Add sm code effects for deterministic Python boundary evidence without starting a memory store (CODE-EFFECTS-ENGINE-1).
- Verify hosted CLI bundles preserve framework kinds, export evidence and TS TESTS relations through the shared core parser (CODE-FRAMEWORK-SEMANTICS-1).

- Hosted code upload bundles preserve lexical identity, source spans and call confidence, including unresolved source references (CODE-EDGE-CONFIDENCE-1).

- CODE-INGEST-SURFACES-1: hosted code indexing uses core bundle preparation and complete dataclass serialization while preserving language selection and client-side parsing.

- Mirror groundwork (DIST-LITE-SYNC-1): the packaged mirror contract schema now matches the current contract, including the per-item `schema_changed_during_write` report flag.

## [1.5.23] - 2026-10-05

- On Windows, `*` and `?` in arguments such as `sm search "*"` are passed through literally instead of being expanded to file names.

## [1.5.22] - 2026-10-05

- Default local search hides raw hook transcripts. Use --origin PREFIX to inspect a producer in direct or daemon mode. Hosted mode clearly refuses this unsupported filter before connecting.
- Custom local embedding models warm successfully when their configured dimension is unavailable, with an explicit unverified-dimension warning. Runtime names now resolve the correct model files, while known dimension mismatches still fail startup.
- Semantic-hop planner notices use the executing daemon's key status, or local key status for direct search, and appear only after a successful search.
- Doctor treats verified healthy daemon and worker store owners as OK, retains contention and stale-owner warnings, and omits repair hints on healthy keyring and disk checks.
- Doctor records separate probe timings and budgets, reuses a healthy daemon's verified embedding warmup for the configured store, and reports slow cold-start timeouts as incomplete checks.
- Inline add accepts arbitrary property options before or after quoted text, including --key=value, while retaining reserved, duplicate and missing-value validation. Split text prompts users to quote it or use --all - stdin.
- Search prints full IDs, offers --json with complete fields, marks truncated previews, and supports --full bodies. Local read-only get resolves unique ID prefixes of at least six hex characters and lists candidates on ambiguity. Remote get asks for the full ID.
- sm help and sm help COMMAND forward to Click help. Keyless local semantic-hop searches show and log their heuristic-planner fallback.
- Restart prints worker-stop, daemon-stop, start/spawn and ready timings, including partial failures. Detached daemon stdio defaults to UTF-8 while preserving a user-selected encoding.
- Extractive `sm ask --reasoning` displays the returned graph relations using the same format as synthesized answers.
- Local `sm ask` without an LLM key returns clearly labelled extractive memory excerpts with full IDs, types and dates. Empty results exit successfully. Configured LLM failures keep their existing errors.
- Groundwork for Lite → hosted mirroring (DIST-LITE-SYNC-1 U2, no user command yet): a local mirror state store (`mirror.sqlite3`) holds the pairing, frozen pending snapshots, receipts and per-key baselines, refuses deletes after a database replacement or restore until an explicit re-pair, and lets only one mirror apply run at a time. `sm reset` now keeps `okf_namespace.json` and any mirror state.

## [1.5.21] - 2026-10-04

- Remote lifecycle hooks run the in-process engine directly, skipping the local daemon attempt while preserving local daemon acceleration and fail-open behaviour.
- Remote `sm add --prop key=value` delivers user properties through hosted ingest context and refuses reserved producer/scope keys. Remote `sm search '*' --prop key=value` uses one exact list filter, with filtered pagination. Semantic property search and unsupported combinations remain explicit refusals.
- Local `sm status` explains that memories live only on this machine, outside the cloud account, and reports the saved memory count even when the daemon is stopped or warming. `sm status --json` adds explicit local-only disclosure fields while preserving backend status fields.
- Remote `sm start`, `stop` and `restart` disclose their local proxy/viewer scope, configured API and workspace. Proxy health and extraction messages distinguish local readiness from unchecked hosted connectivity and capability, with `sm status` as the hosted access check.
- Remote lifecycle observe, distill and learn now deliver producer origin, requested memory type and properties through hosted ingest. Reserved property keys cannot override producer fields, and the service retains authority over workspace scope.
- Remote `sm search '*'` lists scoped memories with `--top-k` page limits, `--offset` continuation and surfaced service errors.
- Remote `sm code index` parses the checkout locally and uploads code entities and relations to the configured hosted workspace. Repo and request-size caps are explicit, failed replacements report uncertainty, and uploads never delete the previous index first. Incomplete directory traversal refuses replacement and reports failed paths, preserving the prior index. Hosted indexing reports that vector embeddings are unavailable.

### Install troubleshooting

- Handled setup, model warmup, store busy and reset failures use the anonymous crash reporter, shared opt-out and privacy filtering. User cancellations and ordinary usage errors are excluded. Failed setup prints bounded doctor guidance and a report ID or reporting status.
- Hook shells record failed lifecycle commands without launching a reporter. The next CLI consumes each hook and exit code once per install per day. Doctor shows recent hook failures and repair guidance.
- First-run checks validate the package's Python requirement and native vector/embedding imports, then cache successful checks per installed version. Failed native checks retry and report once.
- Doctor inspects SQLite and vector snapshots without repairing them, checks dimensions/counts, detects active or stale locks, tests cached embeddings offline, and checks keyring, Git Bash, disk space and daemon port owners. Expensive probes run in a bounded child process.
- Explicit `smartmemory warm` now returns an actionable failure when a loader fails instead of announcing successful warmup.
- Reports go through a durable outbox: written (already privacy-filtered) before sending, removed only after confirmed delivery, retried at the next interactive command or daemon start, capped in size, with corrupt files quarantined. Opting out deletes queued reports unsent.
- Redaction now also covers private API/proxy hosts (config, environment, OS proxy settings, URLs passed to setup), any user's profile path, and the current username, without altering report field names.
- Lifecycle hooks never run diagnostics, flush the outbox or send reports. All six hooks write failure markers to `~/.smartmemory`, including installs with a custom data directory.
- Doctor never sends, never consumes hook markers, never takes the store write lock, and shows pending hook failures and queued reports read-only.
- Model warmup and setup report a real failure when the embedding or reranker loader fails.

## [1.5.20] - 2026-10-04

- Windows wrapper and standalone MCP environments now use the same canonical credential file and lock. A newer legacy credential migrates before its source is removed, so account rotations survive reads across environments.
- Remote setup honors `--api-url` and the effective configured endpoint for validation and persistence. Unattended setup accepts `SMARTMEMORY_API_KEY`.
- Windows setup and MCP login share one credential fallback. Credential updates lock writers and verify a protected current-SID-only temporary file before writing any key, preserving the previous key on ACL failure. Legacy MCP credentials migrate once and are removed.
- Direct daemon startup retains its absolute lifecycle deadline. Git Bash executable and hook script paths both escape shell expansions.
- Windows Claude hooks use a validated absolute Git Bash path and setup refuses missing or broken Git Bash.
- Direct `get` emits ISO timestamps using the same JSON encoder as the API.
- Direct writes wait up to 30 seconds (configurable), report busy stores clearly, and never replay a write after a dropped daemon response.
- Store reset checks live owners and every file before mutation. Windows deletion holds exclusive handles and reports retained files as failure.
- Windows detached launches request terminal-job breakaway and no console window, with an explicit warning if breakaway is denied.
- Daemon startup rotates an oversized `daemon-output.log` before opening the child output handle (5 MiB default, one previous log).
- Local diagnostics skip the SmartMemory API probe. Remote diagnostics use the effective configured API URL, including support zip.
- Support exports redact raw, slash-separated and JSON-escaped Windows profile paths and omit absolute config paths.
- Include lightweight Requests SOCKS support and document UTF-8 piping for PowerShell 5.1.

## [1.5.19] - 2026-10-03

- Pins smartmemory-core 1.5.19 and smartmemory-mcp 1.5.19 (MCP lists its tools without opening the local store).

- Stop confirms that daemon health has disappeared before clearing its PID marker, and launchd shutdown polling leaves time for worker termination within the lifecycle deadline.
- Windows daemon and legacy-worker liveness checks inspect processes without signalling them.
- Stop verifies daemon and worker identity through portable process inspection and preserves markers when ownership cannot be established.
- Daemon shutdown requests let the HTTP server drain and close storage before bounded termination, with a warning if forced shutdown cannot confirm the final flush.
- Restart and stop retire orphan core workers even when the daemon is absent.
- Session state updates replace existing files safely and serialize concurrent saves on Windows.
- Codex MCP configuration escapes Windows executable paths and validates TOML before writing.
- Clear reports retained storage files as a failure and skips reseeding and success events after a partial reset.
- Piped memories and lifecycle JSON decode as UTF-8 independently of the Windows locale, with explicit invalid-input errors.
- Claude settings and shell profiles use UTF-8 during setup and removal.
- Workspace identity decodes Git repository roots as UTF-8, preserving Unicode paths.
- Background daemon, core worker and capture launches use native Windows detachment flags and redirect stdin.
- Diagnostic logs coordinate rotation across processes and release file handles between records. Daemon console output uses a separate file.
- Windows setup explains that login startup and automatic crash recovery require manual `sm start`.
- Windows API-key setup uses the credential store and provides PowerShell environment instructions, with a warning when persistence fails.
- Doctor provides native Windows virtual-environment repair commands without shell activation.

- Windows lifecycle hooks use quoted forward-slash paths and repair older registrations when setup is rerun. CLI and hook streams use UTF-8 so Unicode memory text and doctor status marks print safely.
- Releases automatically update the exact MCP dependency pin to the latest published version before building, keeping installs reproducible and the MCP server current.

- Remote `sm ask`, add, search, recall, get and status use the hosted service directly. Ask uses hosted LLM credentials, reports API and quota failures clearly, and also works through the remote viewer proxy. Local store maintenance commands explain their local-only scope.
- Windows setup uses text prompts and the guided tour and graph explorer TUIs are skipped until fully tested. Set `SMARTMEMORY_FORCE_TUI=1` to test the TUIs.
- Automatic anonymous crash reports cover CLI failures, daemon process and thread
  failures, HTTP 500 errors and degraded warmup. Reports remove credentials, memory
  bodies and home-directory names, with persistent deduplication and daily limits.
  Disable with `SMARTMEMORY_CRASH_REPORTS=0` or config `crash_reports = false`.
- `smartmemory report [MESSAGE] --send` previews the support upload and asks for
  confirmation (`--yes` skips the prompt). Failed sends save a local support zip.
  CLI crashes show the report ID, and first-run setup discloses automatic reporting.

## [1.5.18] - 2026-10-03

- CLI failures now save redacted tracebacks and command context to `cli-debug.log`
  and show a short support instruction. `SMARTMEMORY_DEBUG=1` restores terminal tracebacks.
- Setup logs model preparation context and gives timeout and mirror recovery guidance.
  Daemon warm-up and uncaught process/thread failures retain redacted tracebacks in `daemon.log`.
- `smartmemory doctor` checks network reachability, proxies, model cache, daemon health
  and storage. `smartmemory report --zip [PATH]` creates one redacted local support file.

## [1.5.17] - 2026-10-03

- Pins `smartmemory-core==1.5.17`: **Windows saves work again.** Every `sm add` on Windows failed with `OSError: [Errno 9] Bad file descriptor` while flushing the vector index (a regression from 2026-09-26).
- `sm tour` no longer crashes with `httpx.ReadTimeout` on a slow first start. It waits for the local server to finish warming up instead of treating the first health reply as ready, and reports a failed warmup in plain words.
- Hook capture and lesson saves no longer try to fsync a directory on Windows, which Windows does not allow.
- Model downloads during setup wait up to 300 s per read (`HF_HUB_DOWNLOAD_TIMEOUT`, was ~10 s) unless you set your own value.

## [1.5.16] - 2026-10-01

- Pins `smartmemory-core==1.5.16` (first- and second-person pronouns resolve to real participants before extraction, so "I now prefer light mode" supersedes "I prefer dark mode" while stored text stays verbatim; the supersession judge no longer retires current-state notes or silently rewrites its verdicts; Lite wildcard and typed listing return stored memories again; extracted FalkorDB entities get canonical ownership; an opt-in FalkorDB duplicate-vector guard, off by default).
- Daemon-backed `sm add` now warns on stderr when no usable LLM provider is configured, while keeping the memory UUID on stdout. The response and startup banner disclose that LLM entity/relation extraction is unavailable while ruler extraction and local enrichers still run, using core's effective route resolution.
- On macOS, stopping SmartMemory now waits for launchd to finish removing its job before a restart can begin. Status correctly reports a deliberate stop, and stop/restart also handle an unresponsive daemon. Startup, shutdown and restart share an absolute deadline, allow individual health probes to time out, and reserve time to force-stop resistant workers and verify their exit. They also tolerate workers already removed by launchd and support unmanaged shutdown without a GUI login. Startup failures show the underlying error and daemon log details with credential values, including provider API keys, redacted while preserving diagnostic file paths.

## [1.5.15] - 2026-10-01

- Pins `smartmemory-core==1.5.15` (Lite recency recall returns the newest memories; Lite recall no longer returns raw entity nodes; a failed spaCy model download raises `MissingModelError` instead of exiting the process; OKF export/import round-trips edges; newly ingested structured documents are searchable).
- CLI launch-funnel events now reach the daemon at `/memory/launch/event` and persist locally (or forward in remote mode). The emitter previously missed the daemon's `/memory` mount and silently returned false.
- Local `sm setup` now exits non-zero for failed or degraded daemon startup, with the failure reason, daemon log path, and `sm doctor` / `sm start --wait` recovery steps. Failed TUI setup also propagates the error to the command exit status. A daemon verified to be responding and still warming at the wait deadline stays running; setup exits zero without claiming readiness, defers additional worker startup, and warns to check `sm status` and run `sm start --wait` once warmup finishes. Its `setup.complete` event includes `warming: true`.
- Generated macOS daemon and worker launchd plists preserve the setup-time `HOME`, so custom homes keep their config and model caches after login startup.

## [1.5.13] - 2026-09-30

- A fresh install's first `sm add` no longer crashes with a `MissingModelError` traceback (LITE-FIRSTRUN-SPACY-1). When the daemon is not running, `sm add`, `sm search` and `sm get` download a missing spaCy model (the configured one plus `en_core_web_sm`) and the default local embedding model once, in a terminal or not, using the same downloaders as `sm setup`. Before each download they print one line naming the model, its size and "one time only", and after it one line saying it is done. These messages go to stderr, so scripts reading stdout are unaffected. `sm setup` now uses the same messages. If a download fails, the command prints one line naming what failed and asking you to run `smartmemory setup`, and logs a WARNING with the cause. A non-default embedding model that runs code from its model repository is only installed by `smartmemory setup`, and the message says so. `sm recall` and the hook `lifecycle` commands never download: they print the one-line setup instruction instead of a traceback. Set `SMARTMEMORY_AUTO_DOWNLOAD_MODELS=0` to turn off the download. The daemon, MCP server, viewer and background worker still never download. The "First run: loading local models" notice now prints only after the models are present.

## [1.5.12] - 2026-09-30

- `sm setup` now also prefetches the models that load lazily on first use (the MiniLM embedder shared by the domain/type classifiers and hybrid retrieval, and the MiniLM cross-encoder reranker), including when embeddings run on ONNX, so first queries no longer stall on a download. Setup no longer asks for remote code when preloading the embedder; approval now follows core's model registry.
- The Claude Code plugin manifest starts the MCP server from `smartmemory_mcp.server` (the old `smartmemory_app.server` entry point no longer exists).
- Dev tooling pins ruff 0.11.4 (`dev` extra, `required-version`) to match CI formatting.
- Claude Code auto-recall now dates every recalled memory (CORE-RECALL-FRESHNESS-1). Each non-decision line carries `[YYYY-MM-DD]`, the date the fact became true (reference time, then valid-from, then session date, then write time), so a months-old memory no longer looks as current as yesterday's conflicting one. Decisions keep their `[session:…]` tag. A memory with no usable date shows `[date?]` and logs a warning. Costs about 8 tokens per recalled memory.

## [1.4.118] - 2026-09-24

- Pins `smartmemory-core==1.4.118` (proof trees show evidence and supersede history; relation aliases that changed a fact's meaning removed).

## [1.4.117] - 2026-09-24

- Pins `smartmemory-core==1.4.117` (extraction no longer turns CFO/CTO/COO/president into CEO; titles link to people; name fragments fold into full names).

## [1.4.116] - 2026-09-24

- Pins `smartmemory-core==1.4.116` (decision listings keep `context_snapshot`: supersede/retract reason).

## Unreleased

- Show unknown for hosted code counts and outcomes absent from the server response, including transport failures (CODE-PARSE-DIAGNOSTICS-1).

- Retain hosted code-index failure bodies and print clean, partial and failed counts with the server publication outcome on CLI failures (CODE-PARSE-DIAGNOSTICS-1).

### Fixed

- `sm setup` also installs `en_core_web_sm` alongside the selected spaCy model so background workers can drain deferred work.
- Local startup checks model files on disk without downloading. `sm setup` prepares the configured local embedding backend's model files and transitive remote code for pinned torch models. The selected spaCy sm/md/lg model persists in config and is required at startup. Missing models return their setup instructions through the viewer API (HTTP 503) and daemon-backed CLI.
- Inference-time loaders still honor explicit `SMARTMEMORY_HF_ALLOW_DOWNLOAD=true` as an operator opt-in, including image builds.

- Lite daemon: `GET /memory/{id}/neighbors` now returns each neighbor's `content` (its
  human-readable label, falling back to the item ID). Without it the Obsidian plugin, which
  reads that field for entity names, wrote an empty entity list to every note and left
  entity chips and auto-link with nothing to work with in local mode. Neighbor labels are
  resolved once per request under a single lock.
- Lesson lifecycle first extracts explicit session rule changes, then matches stored
  rules to verified changes, including implementation findings of the same old rule.
  Matching now selects a verified change ID without asking the model to label the
  relation; the product derives supersession or retraction from that change's kind.
  Failed proof claims warn and appear in capture receipts; unverified claims never
  retire rules. Matching is skipped without verified changes. Duplicate/refines
  annotations are deferred. Malformed rows remain isolated and conflicts guarded.

- Lesson supersession can retire differently worded copies of one old rule, including
  its implementation findings, when explicit per-pair evidence identifies the same
  replaced rule; unrelated targets and conflicting actions remain guarded.
- Session lesson extraction keeps standing user policies as separate constraints, including
  forward-looking asides when the assistant also implements part of the rule, and
  preserves their attribution without treating current-task requirements as policies.
  Tagged, attributed standing rules remain constraints when the classifier calls them
  findings; stored attribution punctuation is normalized for consistent recall.

- Local ingest warns when caller properties contain reserved keys that are dropped,
  naming the keys while preserving producer-controlled provenance.

- Fresh Lite installs verify the spaCy model in the running Python environment. `sm status` and degraded startup explain when missing model files prevent queued work from draining.

- Async lifecycle hooks remove captured payload files after the CLI exits, including
  failures, and purge stale hook payload files from existing installations.

- Recall and confidence integration checks now use producer-supplied origins and
  verify stored provenance, tier filtering, and confidence markers. Lite async
  coverage expects a durable work-graph run ID when deferred work is queued and
  isolates special-character entity extraction from Tier 1 deduplication.

- Isolate wrapper tests from inherited data directories and sandbox-restricted
  port binding; update Click and doctor assertions to the current interfaces.

- Lite saves work without an LLM key, with deferred work owned by one core worker.
  `sm status` shows pending/running/dead work counts and a re-extraction offer.
  `sm admin reextract` queues work with `--yes`, `--all`, `--ruler`, or `--decline`;
  `sm worker requeue-dead` retries dead and skipped work. Daemon and launchd workers
  now use the durable core work graph; the legacy queue modules remain for migration.
  Upgrades retire legacy workers and reload old launchd agents, recover in-flight
  jobs only after confirmed consumer exit, and block replacement when process
  inspection or launchd retirement is uncertain. All persistent
  workers load the same provider configuration as saves; stop/restart also stops
  on-demand workers through the core worker lock.

- SessionStart injects a separately budgeted rules card of active workspace constraints,
  newest first. A dedicated classifier identifies external constraints, with separately
  reported usage and prefix-only fallback on failure. `smartmemory lifecycle reclassify`
  migrates active workspace lessons in batches (supports `--dry-run`); superseded
  lessons disappear and card IDs are excluded from subsequent prompt recall.
  Configure `rules_card_enabled` and `rules_card_budget` (default 2000 tokens).
  Legacy classification, budget loss, and unavailable remote cards emit warnings.

- Session lessons keep every stated rule. Extraction now files each rule,
  constraint, limit or required format as its own lesson, and a rule the model
  still labels as background ("must", "exactly", "rejected", an error code)
  is kept rather than discarded. Previously a bank rule could be extracted and
  then silently dropped.

- Prompt recall no longer lets loosely related lessons crowd out relevant
  memories. A lesson must share at least two meaningful words with the prompt
  (one for a one-word prompt), lessons are ranked by overlap, and words under
  three letters no longer count ("Stripe's" used to match every lesson
  containing an apostrophe).

- Session lessons now retire outdated ones. When a new session explicitly
  replaces or withdraws an earlier lesson (verbatim evidence required), the old
  lesson is marked superseded or retracted and drops out of Orient/Recall.
  Several new lessons may replace one old rule; one is kept as its successor of
  record. Declined transitions carry a downgrade reason in the capture receipt.

- Session capture receipts now record the lesson-extraction LLM usage (provider,
  model, prompt/completion tokens) and its cost from the core price table, with
  provenance. Retries and cached tokens are reported as unmeasured, never estimated.

- Session capture now stores up to eight durable lessons per Claude Code session
  (core reasoning → decision path, origin `import:claude_code:lesson`, linked to
  the transcript chunks). Hooks inject active lessons first, drop graph-only
  entity/relation/pattern nodes, and excerpt oversized memories by query
  relevance instead of head-truncating them.

- Fix async Observe, Learn, and Distill hooks, which never received their stdin
  payloads. Capture payloads before backgrounding and remove temporary files
  after processing, including large tool responses.

- Capture SessionEnd transcripts through the existing Claude Code importer with a
  durable capture ledger and detached worker; `smartmemory lifecycle drain`
  acknowledges completion, errors, or timeout.
- Fix topic-change recall embeddings and distinguish non-fatal trace degradations
  from failed injections.

- Hooks retain complete recalled memories within phase budgets, label injected items with stable IDs, and record final payloads and failures in the recall trace. Hook stderr is retained in `hooks.log`.
- Learn, Distill, Persist, and Observe captures retain workspace metadata; Learn, Distill, and Persist now preserve their explicit origins.

## [1.4.115] - 2026-09-24

- **Fixed:** pins `smartmemory-core==1.4.115`. A slow Wikidata no longer fails or stalls a save: grounding makes one
  attempt under a 10 s budget (`SMARTMEMORY_SYNC_GROUND_BUDGET_SECONDS`), unfinished entities are flagged on the item
  for later re-grounding, and money/number entities are no longer looked up. Also carries CORE-BG-2e (flags default OFF).

## [1.4.114] - 2026-09-23

- **Changed:** pins `smartmemory-core==1.4.114`. Core adds the CORE-BG-2b evolve-ownership flag (default OFF) and
  structured per-evolver outcomes; lite behaviour is unchanged (see core's CHANGELOG).

## [1.4.113] - 2026-09-23

- **Changed:** pins `smartmemory-core==1.4.113`. Core ships the CORE-BG-2a collaborator seam and
  the CORE-BG-2c enrich/ground worker offload, both behind a default-OFF flag; lite mode
  behaviour is unchanged (see core's CHANGELOG).

## [1.4.112] - 2026-09-21

- **Fixed:** pins `smartmemory-core==1.4.112` — `sm admin import` still failed after
  1.4.111's crash fix because exported bundles included internal entity graph nodes as
  unimportable `type: entity` pages (see core's CHANGELOG, TC-LITE-384).

## [1.4.111] - 2026-09-21

- **Added:** `sm update` — checks PyPI for a newer `smartmemory` release, installs it via
  `pip`, verifies the install, and restarts the daemon immediately if it was already running
  (a stopped daemon stays stopped).
- **Fixed:** pins `smartmemory-core==1.4.111` — `sm admin import` could crash with
  `TypeError: object of type 'NoneType' has no len()` while reporting item preflight errors
  in lite/local mode (see core's CHANGELOG, TC-LITE-384).

## [1.4.109] - 2026-09-21

- **Fixed:** `POST /memory/reextract` always 500'd — `local_api.py` imported a
  `_get_memory` helper that no longer exists in `storage.py`. Now uses the public
  `storage.get_memory()` accessor.
- **Fixed:** `sm add` could still fire live Wikipedia grounding HTTP calls even with
  grounding disabled, because a core-side policy override reset the wrapper's disable
  flags back to their defaults on every Tier-1 foreground ingest. Requires
  `smartmemory-core`'s matching fix (see its CHANGELOG). The daemon's Tier-2 dispatch
  no longer wastes a Redis connection attempt on every `add` either — lite mode now
  tells core to skip straight to the wrapper's own SQLite `enrichment_queue.py`.

## [1.4.108] - 2026-09-21

### Fixed — grounding could still hang on proxied networks after 1.4.106/1.4.107

- On macOS, `smartmemory setup` installs the daemon/worker as launchd jobs, which
  do not inherit the shell's environment — only the small env-var set baked into
  the plist. That set never included `HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY`/
  `NO_PROXY`, so a daemon on a network that requires a proxy for internet egress
  (e.g. via sing-box) would attempt direct connections to Wikipedia and hang
  until the per-request timeout. Proxy variables present at `setup` time are now
  captured into the launchd plist, matching the existing non-launchd daemon path.
- `sm doctor`'s SOCKS proxy check only verified `socksio` (used by the daemon's
  own local API calls over httpx). It never checked PySocks, which is what the
  Wikipedia grounder's HTTP client (`requests`/`wikipediaapi`) actually needs for
  a SOCKS proxy — so `doctor` could report a clean bill of health while grounding
  still couldn't reach a SOCKS-only proxy. Now reports both packages separately.
- No `smartmemory-core` functional change; pins `smartmemory-core==1.4.108`, a
  version-only bump required to keep the wrapper/core release lockstep.

### Changed — `sm uninstall` also removes the config file

- Previously only removed hooks, skills, and (unless `--keep-data`) the data
  directory. Now also removes the config file; `--keep-data` still preserves the
  data directory but no longer preserves the config file.

## [1.4.107] - 2026-09-21

- Pins `smartmemory-core==1.4.107`, which lowers the grounding lookup time budget
  introduced in 1.4.106 from 15s to 3s.

## [1.4.106] - 2026-09-21

### Fixed — `sm add` daemon timeout under Wikipedia grounding

- Local ingest no longer makes live Wikidata/Wikipedia network calls for entity
  grounding by default. Previously every `add`/`ingest` could make one live HTTP
  call per extracted entity with no time budget, which under rate-limiting could
  accumulate past the daemon's own 120s request timeout and cause a live daemon
  to be falsely reported as unresponsive. Pins `smartmemory-core==1.4.106`, which
  also bounds this network call to a 15s wall-clock budget regardless of caller.

## [1.4.105] - 2026-09-20

### Added — local CLI bug report formatting

- The CLI now keeps a silent, rotating DEBUG log in the configured local data
  directory (`~/.smartmemory/cli-debug.log` by default) without changing console
  verbosity or requiring `SMARTMEMORY_LOG_LEVEL=DEBUG`.
- `sm report [TEST_ID] MESSAGE` prints a structured, ready-to-paste tracker report
  with runtime/version context, the local debug-log path, and a bounded log preview.
  The tester pastes it into the tracker's Bug Report dialog and attaches the log
  manually. Direct submission was removed because the live API requires real user
  authentication that a standalone CLI cannot obtain.

### Fixed — daemon reloads immediately after pip upgrades

- The local daemon now checks installed wrapper and core versions on every
  request, so launchd restarts stale pre-upgrade code on the first request after
  a pip upgrade instead of waiting for a request-count milestone.

## [1.4.104] - 2026-09-20

### Fixed — search returned unrelated memories instead of empty results

- `sm search "<query>"` (and `SmartMemory.search()`) could return unrelated
  memories for a query with no real matches, because MiniLM's local embedder
  scores some unrelated short queries as high as 0.301 cosine similarity,
  clearing the existing recall floor. Core now additionally requires shared
  query/content words for weak hits. See `smartmemory-core` CHANGELOG for detail.

## [1.4.103] - 2026-09-20

### Fixed — search kwargs silently dropped since core added them

- `metadata_filter`, `reranker`, `include_reference`, and `memory_types` now
  actually reach the core search engine. They were valid parameters on
  `SmartMemory.search()` but missing from this wrapper's kwarg allowlist, so
  every caller setting one got a silent no-op instead of the intended search
  behavior (same failure class as CORE-RETRACTED-RECALL-1). `include_reference`
  had a second, narrower instance of the same bug: it only ever reached core on
  the unfiltered-search path, so a call combining it with a property filter
  dropped it too. `limit` is deliberately not exposed — this wrapper's `top_k`
  is already the one result-count knob.

### Added (2026-09-20) — one-switch CLI diagnostics

- `SMARTMEMORY_LOG_LEVEL=DEBUG` now records one startup environment summary,
  daemon request/response wire previews with status and latency, retry decisions,
  and every daemon-to-in-process fallback. Diagnostics stay on stderr, payloads
  are bounded, and `Authorization`, API keys, tokens, and other
  credential-shaped fields are redacted.

### Fixed (2026-09-20) — Wikipedia grounding works out of the box

- Default installs now include `wikipedia-api`, which the pipeline's default
  Wikipedia grounder requires. Existing incomplete installs no longer log an
  ERROR-level traceback on every ingest; the missing dependency is reported as
  one actionable WARNING and grounding skips the affected item cleanly.

### Changed
- **`smartmemory-mcp` pin bumped 1.4.96 → 1.4.100.** The wrapper installs the current MCP server again (release.sh had been warning about the drift).

### Fixed (2026-09-18) — install the compatible-provider SDK

- Default installs now include the `openai` Python SDK used by `sm ask` for Groq
  and other OpenAI-compatible providers, without adding `litellm` or requiring an
  OpenAI API key. Missing-SDK errors distinguish the dependency from credentials
  and explain how to reinstall/upgrade the wrapper or install the core LLM extra.

### Fixed (2026-09-17) — adaptive recall allocation

- Local recall preserves its recency-first blend while allowing either channel to
  fill unused slots, widening candidate windows in the app when necessary. Dedup
  precedes the final cap; exhausted eligible results produce a shortfall warning.
- Recall filtering and formatting now warn with item identifiers and discard
  reasons. Content dedup compares full lowercased content within a memory type,
  replacing the unsafe 120-character prefix comparison shared by local and remote
  formatting. Distinct memories sharing a prefix are retained.

### Fixed (2026-09-17) — readable recovery from stale installs

- Daemon startup now checks the spaCy and embedding-model prerequisites in
  parallel. Both steps are announced as in flight, each completion keeps its own
  elapsed time, and failures are collected so one failed check cannot hide the
  other.
- `/health` now reports an observed `warming` state while the daemon loads its
  backend. `sm start` returns as soon as that response is reachable, `sm status`
  distinguishes warming from a broken background process, and `sm start --wait`
  retains the ready-blocking behavior used by setup and programmatic callers.
- Startup now reports each timed model/backend step, shows throttled newline-only
  model-download progress, and uses an elapsed spinner only on interactive terminals.
  The setup TUI shows the same live startup state. `sm start` and `sm restart` now
  report the verified `/health` result: healthy, degraded with its reason and `sm
  doctor`, or failed when nothing responds. `sm status` distinguishes a stopped
  install from a configured background process that has stopped responding.
- `sm doctor` now detects a configured SOCKS proxy without the optional httpx
  transport, exits unsuccessfully, and gives the exact install command. `smartmemory
  setup` reports the same problem but continues so cached-model and offline recovery
  remain available. Hook-fed and ordinary memory commands stay silent.
- `smartmemory setup` now runs the same Python and `smartmemory-core` compatibility check as `sm doctor` before doing any setup work. An old or incomplete install stops with copy-paste recovery commands instead of reaching daemon startup and exposing a traceback. Hook-fed commands remain unchanged and silent.
- Subprocess daemon startup failures now include the recent daemon log output when available. A missing or unreadable log leaves the original startup error intact.
- macOS background jobs now switch themselves off if a bare `pip uninstall smartmemory` removes the package first. This stops macOS from restarting a permanently broken job and filling the daemon log forever; rerunning `smartmemory setup` after upgrading replaces older background jobs with the protected versions.
- `sm status` now explains why a daemon is degraded and gives the copy-paste next step `sm doctor`. The `/health` response and daemon warning log carry the same short, redacted reason without exposing a traceback, credentials, or local file paths.

### Fixed (2026-09-15) — 1.4.101: hardened Lite update check (DIST-LITE-UPDATE-CHECK-1)

- `smartmemory-core` 1.4.101 pin. The anonymous update check now takes an OS advisory lock so concurrent processes sharing one `SMARTMEMORY_HOME` send exactly one request, validates the on-disk install id (foreign-owned or unreadable ids disable the check, owned ids are secured to mode `0600`), and treats unknown cache states and malformed responses as a backoff rather than a retry. The server side has been live since core 1.4.100; this release brings the client up to the reviewed behaviour.

### Added (2026-09-15) — 1.4.100: Lite vector backend hygiene (DIST-LITE-VECTOR-HYGIENE-1)

- `smartmemory-core` 1.4.100 pin (first publish since 1.4.96, so this release also carries core 1.4.97 through 1.4.99). Lite's usearch vector backend gains a public `close()` (also reachable through `SmartMemory.close()` / `with SmartMemory(...)`), one `<collection>.fts.db` per collection with an automatic migration off the shared `fts.db`, and `SMARTMEMORY_LICENSE_KEY` is pinned by test as read only by the update check.
- `smartmemory-mcp` pin moved to the latest published 1.4.96.

### Added (2026-09-11) — DIST-BYOC-1 diagnostics download

- `sm doctor --bundle --url --out` downloads the authenticated, allowlisted metadata-only diagnostics bundle for support.

### Changed: CORE-LEXICAL-INDEX-1 consumer cutover

- Use one `lexical` channel with default weight 0.8. Removed channel names fail validation, explicit zero is preserved, and unavailable required lexical search fails without partial success.
- Coordinated service, common, Python, JS, MCP and lite contracts cover migration and recovery. See [migration guidance](https://github.com/smartmemory/smart-memory-docs/blob/main/docs/features/CORE-LEXICAL-INDEX-1/migration.md) and the [canonical contract](https://github.com/smartmemory/smart-memory-docs/blob/main/docs/features/CORE-LEXICAL-INDEX-1/lexical-contract.json).
- Release remains pending maintainer review of measured write cost and final verification. No version bump.

## [1.4.94] - 2026-09-10

- Core 1.4.94: Lite update check with anonymous install ping and redistribution license keys (DIST-LITE-UPDATE-CHECK-1). Opt out with `SMARTMEMORY_NO_UPDATE_CHECK=1` or `DO_NOT_TRACK=1`.

### Added (2026-09-06) — search windows and hop flags on the CLI (SEARCH-TIME-RANGE-1, SEARCH-HOP-STRATEGY-SURFACE-1)

- `sm search` gains `--since`/`--until` creation windows and `--multi-hop`, `--max-hops`,
  `--hop-strategy`, forwarded through the daemon, local and remote paths. A strategy without
  `--multi-hop` is rejected rather than silently ignored.

### Fixed (2026-09-06) — the kwargs allowlist dropped real search options

- `smartmemory_app/storage.py` filtered forwarded kwargs against an allowlist that omitted
  `hop_strategy`, `cleanup`, `origin`, `exclude_origins`, `include_archived` and
  `consolidation_first`. It is the only path from the MCP local backend and the CLI fallback
  into core, so those keys were dropped with no error — its own comment recorded having done
  this to four params for months. The allowlist now enumerates every explicit core search
  parameter and a guard test fails when a new one is added without being forwarded.


### Changed
- **`smartmemory-mcp` pin bumped 1.4.67 → 1.4.91.** The wrapper installs the current MCP server again (release.sh had been warning about the drift).
- **License.** `smartmemory` now ships under the SmartMemory Lite Runtime License instead of AGPL: free for personal, internal, evaluation, and non-commercial use; shipping it inside a commercial product needs a Lite Redistribution Agreement (free during early access). See LICENSE.
- **Lite is light (DIST-LITE-HARDEN-1, core 1.4.91).** `pip install smartmemory` no longer pulls torch. The same all-MiniLM-L6-v2 model now runs on ONNX Runtime by default (about 150 MB, sub-second cold start, identical vectors); `pip install "smartmemory-core[gpu]"` restores the torch stack and uses CUDA automatically. Local memory storage moved to format v2 (metadata in SQLite, vectors only in the index, atomic saves); existing stores migrate on first open. `sm` keeps downloading models on first run; library callers get a hermetic `MissingModelError` instead.

### Added
- **`smartmemory doctor` knows the real floor (DIST-INSTALL-RESOLVE-1).** Every `smartmemory` and `smartmemory-core` release below 1.4.39 is yanked on PyPI, so a fresh `pip install smartmemory` can no longer backtrack onto a wrapper that pins a core from the retired `/auth/me` API. `doctor` now checks the installed core against that same 1.4.39 floor (was 1.0.0) and a new integration test asks pip, in an empty venv, what it would install and fails if the resolved core is not the lockstep partner of the resolved wrapper. Install docs already recommend a clean venv and warn against the Anaconda `base` environment.
- **`sm` tells you when a newer release is out (DIST-UPDATE-HINT-1).** Any command can end with one dim line, `smartmemory 1.4.87 available — pip install -U smartmemory`. The version is read from PyPI at most once every 24 hours with a 2 second timeout, cached in the data directory, and a failed lookup is silent and backs off for a day, so the check never delays or breaks a command. Nothing is printed when output is not a terminal, when `--json` was asked for, on the hook commands that feed a model prompt (`sm recall`, `sm lifecycle`), or when `SMARTMEMORY_NO_UPDATE_CHECK=1` is set.
- **First run and upgrades now point at the tour.** A first `smartmemory setup` ends with `All done. Run 'sm tour' if this is your first time.` After an upgrade, the next command prints `Updated to <version>` once, and adds `Run 'sm tour' to see what's new` only when the tour gained a step, so a routine patch release does not re-advertise a tour you have already seen.
- **The tour has an `sm ask` step.** Between cross-session recall and the closing cheat sheet, the tour asks a question in plain language and shows the grounded answer, so the capability shipped alongside search is visible on the first run.
- **`sm explore` browses the knowledge graph from the terminal (DIST-LITE-10).** A memory in
  focus, its relations grouped by type, and a walk: up and down to move, Enter to follow a
  relation, Backspace to go back, `/` to search, `?` to ask, `q` to quit, with a breadcrumb
  showing the path taken. A live pane tails the daemon's event stream, one line per event, and
  flashes when an event touches the memory in focus. Deliberately not a drawn graph, because a
  terminal cannot lay one out legibly past a few dozen nodes, and the browser viewer already
  does that well. It adds no new endpoint, reads the daemon that is already running, and
  refuses with a clear message naming `sm start` when that daemon is not healthy. Structural
  edges are filtered out the way `sm ask` filters them, and the semantic edges of a memory's
  entities are walked in their place so a memory is never a dead end.

## [1.4.86] - 2026-09-04

### Removed
- **The lite WebSocket events server on `:9015` is gone (PLAT-PUSH-SSE-1).** No browser client had read it since the graph package moved to Server-Sent Events, and it was the second transport for a stream already published over SSE. The `websockets` dependency and the hidden `events-server` CLI command went with it. Real-time updates now reach the local viewer only over `GET /memory/progress/stream` on the daemon port.

### Added
- **`POST /memory/ask` relations now carry `source_id` and `target_id`.** Labels are what a reader sees; ids are what a UI focuses. `AskPanel` in `@smartmemory/graph` addresses the edge as `${source_id}->${target_id}:${type}`, and a pair of display labels cannot address a graph element. Additive — the existing `source` / `type` / `target` fields are unchanged. Contract: `docs/features/DIST-LITE-9/ask-contract.json`.
- **`sm ask "QUESTION"` answers from lite-mode memory evidence and graph relations.** It semantically retrieves the matching memories, follows their entity neighbors to collect the relevant relation edges, and makes one configured LLM call for a direct, grounded answer. The CLI prints only the direct answer by default (with a hint); `--reasoning` adds the model's reasoning, the exact evidence memory IDs, and the relations used. The endpoint returns `answer` and `reasoning` as separate fields. It refuses with a clear 503 when no supported LLM key is configured; it never fabricates a fallback answer.

### Fixed
- **The local graph viewer went silent whenever port 9015 was busy (PLAT-PUSH-SSE-1).** The loop that drained pipeline events lived *inside* the WebSocket server block, so a bind failure logged one warning about animations and then delivered nothing at all over SSE either. The drain loop is now the top-level task and binds no port, so there is no longer any way for a port conflict to stop event delivery.
- **A delete in lite mode drew as an add.** Lite frames carried no action field, so the viewer's classifier defaulted every graph-node event to "added" and deleted nodes stayed on screen. Every graph mutation the pipeline emits (adds, updates, node and edge deletes, clears) now maps to the right event kind and carries an explicit action, matching the hosted stream.
- **The lite stream now survives a reconnect without losing events.** Frames carry an event id, the daemon keeps a bounded replay window, and a client reconnecting with `Last-Event-ID` gets the events it missed. The sequence number is persisted, so a daemon restart no longer reissues numbers a client has already seen and had it discard fresh events as duplicates.
- **The lite stream no longer ignores query parameters it does not support.** Resume and replay requests (`since`, `run_id` with `from_seq`) are honoured; an invalid combination is refused with the same 400 and 404 responses the hosted route gives, instead of being silently dropped into a plain live stream.
- **Worker-side deletes reach the viewer.** The loopback bridge the background enrichment worker posts to accepted node and edge additions only, so a delete or a clear done by the worker never reached the graph and the picture drifted out of step with the store.
- **A slow viewer no longer loses events without saying so.** When a client's queue is full the daemon logs a warning naming the dropped frame and how to recover it, instead of discarding it silently.
- **Lifecycle hooks now use the warm daemon instead of cold-starting a model every time.** `DIST-DAEMON-1` promised every memory command tries the daemon HTTP API first and falls back to direct storage, but the `lifecycle` group was never wired up. Each of the six hooks (orient, recall, observe, distill, learn, persist) spawned a fresh interpreter and paid the embedder cold start on every single fire — and `observe` fires on every tool call. Measured over 120 real prompts, recall ran a 4.9s median with a 15.2s p90 and a 28.4s max, against Claude Code's 30s hook kill line, so under load `UserPromptSubmit` failed visibly and discarded its output. All six now POST to the daemon and fall back in-process unchanged when it is not running. Warm recall measures 0.34s against 5.3s cold on an idle machine, and the loaded-machine tail disappears because no model is loaded on the hook path at all.
- **The daemon's `/lifecycle/recall` dropped `cwd`, undoing the workspace scoping fix below.** The CLI passed it and the HTTP endpoint did not, so recall through the daemon searched the config team instead of the session's workspace — the same leak that put a demo fixture corpus into unrelated coding sessions. The endpoint now forwards `cwd` like the CLI always did.
- **The daemon's `/lifecycle/observe` and `/lifecycle/learn` took `tool_response` raw.** Claude Code sends that field as a JSON object, and the phases slice it, so a dict raised `KeyError: slice(...)` before the phases' own error handling could log anything — the crash that left `hook:observe` and `hook:learn` items absent from the graph entirely. The CLI already coerced via a private `_as_text`; that helper is now `lifecycle.as_text` and both entry points share it, so the two sides cannot drift apart again.
- **One-shot `search` now returns ranked results.** When the daemon is not running, the CLI falls back to an in-process search whose reranker loaded "in the background" — but a one-shot process exits before that finishes, so every result came back in fusion order with an UNRANKED warning. The fallback now opts into the synchronous load (`SMARTMEMORY_RERANK_BLOCK=1`), costing about a quarter second on top of the embed load the path already blocks on. The daemon path is unchanged and still warms at boot.
- **`retag` dry run pointed at an option that does not exist.** It printed "pass `--no-dry-run`", but the command declares a plain `--dry-run` flag, so the suggested follow-up failed with `No such option`. Anyone following the hint saw a dry run that listed items and a real run that silently did nothing. The hint now says to re-run without `--dry-run`, and a test asserts the command's messages only name declared options.
- **Session-start orient now scopes by workspace too.** `orient()` looked up "patterns conventions decisions" via `storage.search`, which takes no cwd and so had the same remote-mode leak as the recall hook: it returned the config team's memories for every project. It now uses the workspace-scoped `storage.recall(cwd, query=...)` path.
- **Recall hook now scopes by workspace in remote mode.** `smartmemory lifecycle recall` called `storage.search` with no cwd, which in remote mode sent only the config `team_id`, so every Claude Code session (any project) recalled from the shared team's memories. With a demo tenant configured, its fixture corpus was injected into unrelated coding sessions. The hook now routes through the workspace-scoped `storage.recall(cwd, query=...)` path, and the recall trace (`hook-recall.jsonl`) finally records what was actually emitted.
- **`smartmemory-mcp` pin advanced 1.4.51 -> 1.4.67.** The pin had drifted 16 releases behind because `smartmemory-mcp` is not part of the core release sync chain, and nothing checked it. The comment claiming it "moves in lockstep with the wrapper" was wrong and has been corrected: it tracks the latest published `smartmemory-mcp`, and `smartmemory-mcp` does not depend on `smartmemory-core`, so the two pins cannot conflict.
- **`scripts/release.sh` now checks the mcp pin.** It fails closed if the pinned version is not published on PyPI (an uninstallable wheel), and warns when a newer one exists, so a deliberate hold-back stays possible but a silent drift does not.

## [1.4.71] - 2026-08-25

Version-only release to carry core 1.4.71. No wrapper code changed.

Core 1.4.71 closes CORE-ASYNC-STAGE-DIVERGENCE-1. **Async ingest used to accept content
and silently discard it**: `mode=async` wrote one queue message nobody consumed and
answered `queued`. It now returns 503 unless a live consumer is draining every stage,
and the new `async_preferred` mode falls back to synchronous processing and says so in
the response. Accepted runs get a deadline and a terminal `abandoned` status instead of
vanishing after an hour. A poison queue message that used to retry forever is now
dead-lettered. The pipeline's stage list lives in one import-free catalog
(`smartmemory.pipeline.stage_catalog`) that both the sync and async paths derive from,
and `stage_retry_policies` overlays naming a stage that does not exist are rejected
instead of silently ignored. Full detail in the core changelog.

## [1.4.70] - 2026-08-23

Version-only release to carry core 1.4.70. No wrapper code changed.

Core 1.4.70 fixes a search-ranking bug with a user-visible symptom: **the same query
against the same data could return a different top-5.** Item ids are random UUIDs, and
ranking broke ties on them, so re-ingesting identical content reshuffled which of two
equally-scored memories took the last slot. Ties now break on a digest of the item's
content, which is stable across ingests. Retrieval quality is unchanged — the fix only
reorders items already tied on score — but results are now reproducible. See the core
changelog for the measurement and the full list of affected ranking paths.

## [1.4.69] - 2026-08-22

Version-only release to carry core 1.4.69. No wrapper code changed.

Core 1.4.69 fixes a crash in Studio workflow mode (a real evolution workflow raised
`AttributeError` on every run) and completes the retirement of the never-functional
CORE-EVO-LIVE-1 incremental evolution layer. See the core changelog for detail,
including the corrected scope note: the service sleep daemon schedules only a named
subset of evolvers, not the full auto-run set.

## [1.4.68] - 2026-08-22

### Fixed — automatic memory lifecycle silently recorded nothing

The `observe` and `learn` phases of the automatic lifecycle never wrote a memory.
Claude Code sends a tool's result as a JSON object, and both phases built their text by
slicing that value as if it were a string, which raised an error. The error escaped
before the surrounding failure handler could catch it, and the hook script discards its
own errors and always reports success, so nothing surfaced anywhere: no warning, no
failed hook, no items. Tool observations and error captures were absent from every
install for months while the feature reported itself as enabled.

Result payloads are now converted to text where the hook input is first read, so both
phases keep working whatever shape the payload arrives in. Regression tests cover the
object payload end to end for both phases.

## [1.4.66] - 2026-08-15

### Fixed — extraction stopped working when Groq retired its Llama models

Groq shut down `llama-3.3-70b-versatile` and `llama-3.1-8b-instant` on 2026-08-16.
Those were the defaults SmartMemory picked whenever a `GROQ_API_KEY` was present, so
on that date extraction would have started failing for anyone relying on them. The
defaults are now `openai/gpt-oss-120b` (Groq's recommended replacement, and cheaper at
$0.15/$0.60 per million tokens against the retired model's $0.59/$0.79) and
`openai/gpt-oss-20b` for the fast tier.

Provider detection was rebuilt around an explicit model table rather than guessing from
the model name. The replacement models are vendor-namespaced (`openai/gpt-oss-120b`), so
name-based guessing would have read them as OpenAI models and sent them to OpenAI with
the wrong key.

### Fixed — a configured OpenAI key could break calls to other providers

When you pointed SmartMemory at an OpenAI-compatible endpoint (via `OPENAI_BASE_URL` or
an explicit `api_base`), it used `OPENAI_API_KEY` before checking which provider the
endpoint actually belonged to. If that key was set but not valid for the destination,
every such call failed with `Invalid API Key`, even though the correct provider key was
configured. Keys are now matched to the endpoint first, falling back to `OPENAI_API_KEY`.
Local servers such as Ollama and LM Studio are unaffected.


## [1.4.62] - 2026-08-08

### Fixed — local extraction could silently learn nothing

If you had `OPENAI_BASE_URL` pointed at an OpenAI-compatible provider (Groq and similar)
**and** the Claude Agent SDK installed, SmartMemory picked a model name that endpoint
could not serve and sent it anyway. Extraction then produced **no entities and no
relations, with no error** — memory appeared to work while learning nothing from your
text. Hosted endpoints also failed to pick up their own API key (`GROQ_API_KEY`), falling
back to a local placeholder and returning 401.

Both are fixed: model selection now honours your configured endpoint, and a hosted
endpoint resolves the matching provider key. Local servers (Ollama, LM Studio, vLLM) are
unaffected. If you worked around this by setting `SMARTMEMORY_LLM_MODEL`, that still takes
precedence and needs no change.

### Fixed — relationship extraction missed common phrases

Nearly half of the built-in relationship patterns could never match, including everyday
structural phrasing such as "depends on", "part of", "is a type of", and "causes". Those
now work. This affects the opt-in rule-based relation extractor, so no default behaviour
changes.

### Changed (2026-08-07) — README: remove open-source framing and dead repo links

The README renders publicly on the PyPI project page. GitHub is blocking the org from
publishing any repository, so every repo URL in it 404s for outside readers, and the
open-source claim was unverifiable.

- License section no longer says "dual-licensed ... for both open-source and commercial
  use"; it points at the bundled LICENSE file without characterizing the terms. **The
  LICENSE file itself is unchanged.**
- Links: GitHub, Issue Tracker, Obsidian plugin, and Web capture repo URLs replaced with
  a support address (all four 404 publicly, verified).
- Obsidian section: the plugin repo link is unlinked, and the BRAT install instructions
  are replaced with a support contact — BRAT installs by repo slug, so those steps could
  not work while the repo is private.
- This file's header no longer links to core's CHANGELOG on GitHub.

## [1.4.60] - 2026-08-06

### Fixed — local-mode search silently ignored four documented params (CORE-RETRACTED-RECALL-1)

`smartmemory_app.storage.search()` forwards kwargs to core through an allowlist, and an
unknown key is **dropped rather than rejected**. Four params callers can legitimately set
were missing from that list, so in local mode they silently meant nothing:

- `as_of_date` / `as_of_strict` and `include_superseded` — missing since
  PLAT-AUDITABLE-MEMORY-1, whose MCP changelog stated they were "forwarded through both
  backends". They were not: this function is the MCP **local** backend's only path to core.
  A local-mode agent asking for an as-of audit answer received plain present-day search
  results, with nothing indicating the request had been ignored.
- `include_retracted` — new in core 1.4.60, would have been the fourth.

All four are now forwarded, with a regression test. Remote mode was unaffected (it builds
the POST body separately). **If you add a parameter to `SmartMemory.search()` that callers
can set, add it to this allowlist in the same change** — the drop-don't-raise design means
nothing will tell you it is missing.


## [1.4.59] - 2026-08-04

### Added (via core) — auditable memory (PLAT-AUDITABLE-MEMORY-1)
Core 1.4.59 delivers the auditable-memory surface: `explain()` single-call provenance, hash-chained version audit with supersession lineage, and as-of (transaction-time) recall. No wrapper-specific changes.

## [1.4.58] - 2026-08-04
### Fixed (via core) — background sweeps, write-path serialization, hidden profiler memories
- Decay and compaction sweeps now enumerate items through a scoped graph reader instead of a
  wildcard search, so they work on lightweight (CRUD-only) memory handles and no longer skip
  the corpus silently.
- Compaction treats an item with no activation telemetry as "no signal yet" and skips it,
  instead of reading it as maximally cold and tombstoning it.
- Metadata containing sub-dicts keyed by non-identifier strings (UUIDs, entity names) no
  longer makes an item permanently unwritable: both the sync and async graph write paths keep
  such subtrees whole instead of flattening them into invalid property names.
- Trait memories written by the Maya psychology profiler (`profiler:*` origins) are now
  registered as recall-visible; previously they fell through to the hidden infrastructure
  tier and the feature was a silent no-op.
- Also via core 1.4.58: vector rows now carry workspace scoping on write, the vector
  relevance floor is calibrated per embedding model, stale vector indexes are detected
  instead of silently disabling semantic recall, and the DSPy dependency is gone.

## [1.4.57] - 2026-07-30
### Fixed (via core) — scoped vector search silently returned too few results
- On a shared vector index, a search scoped to one workspace fetched a fixed number of
  candidates, threw away everything belonging to other workspaces, and returned whatever
  survived. A workspace owning a small slice of the index got a short answer, or no answer at
  all, with nothing in the logs to say so. Measured against a real backend, only 4 of 10
  available matches came back (recall@10 of 0.400).
- Fixed in smartmemory-core 1.4.57: the search now widens its candidate window when a page
  comes back under-filled, and stops only when the backend itself confirms the index has been
  read in full or a configurable ceiling is reached (`VECTOR_MAX_SEARCH_CANDIDATES`, default
  512). The same query now returns all 10 of 10 matches (recall@10 of 1.000). Unscoped and
  global reads are unaffected, as are collections smaller than a single fetch.
- Under-filled pages now log a warning once per collection and workspace instead of degrading
  in silence, and a `top_k` larger than the ceiling warns rather than truncating quietly.
- Behaviour change: the FalkorDB backend's text search now honors its `top_k` argument
  exactly. It previously requested twice that internally, an undocumented doubling the other
  backend never had.

## [1.4.56] - 2026-07-21
### Fixed (via core) — local llama/mixtral-named models on ollama/lmstudio no longer misroute
- Follow-up to 1.4.55: a local model whose name starts with `llama`/`mixtral`/`gemini`/`claude`
  was still routed to the matching cloud provider and 500'd (e.g. `ollama run llama3.2` — the
  most common Ollama model). Fixed in smartmemory-core 1.4.56: `call_llm` now honors an explicit
  OpenAI-compatible endpoint (`OPENAI_BASE_URL`, set by `llm_provider=ollama`) over guessing the
  provider from the model name. Every local model now works, not just non-cloud-named ones.

## [1.4.55] - 2026-07-21
### Added — Local LLM extraction via OpenAI-compatible servers (Ollama, LM Studio, LocalAI)
- Setting `llm_provider = ollama` (or `lmstudio` / `localai`) now actually runs local LLM
  extraction. An OpenAI-compatible URL *is* the OpenAI path, so no provider-specific client
  code was needed: the wrapper translates the provider into the env vars the extraction path
  already consumes — `OPENAI_BASE_URL` (localhost default, override via `llm_base_url`),
  a placeholder `OPENAI_API_KEY` (local servers ignore auth; this also flips extraction on so
  the daemon runs Tier-2 instead of the keyless Tier-1 downgrade), and `SMARTMEMORY_LLM_MODEL`
  from `llm_model`. Never clobbers keys/URLs the user set explicitly.
- New config field `llm_base_url` (+ `SMARTMEMORY_LLM_BASE_URL` / `SMARTMEMORY_LLM_MODEL` env)
  for non-default hosts/ports (e.g. a remote GPU box running Ollama).
- Note: extraction *quality* on a small local model may be weaker than a cloud model (messier
  JSON) — a quality tradeoff, not a failure. Also, `OPENAI_BASE_URL` is process-wide, so a
  config mixing `llm_provider=ollama` with `embedding_provider=openai` is not supported.

## [1.4.54] - 2026-07-21
### Fixed — Keyless lite ingest 500 on a fresh install
- Local `/ingest` with no LLM API key ran the full core pipeline (including `llm_extract`),
  which hard-requires a cloud LLM key. On a fresh lite install with no key, every
  `smartmemory add` returned HTTP 500 (`ValueError: No API key found` →
  `RuntimeError: Stage 'llm_extract' failed after 3 attempts`). Keyless ingest now runs
  Tier-1 (spaCy + EntityRuler) only, as it always claimed to. Invisible on dev machines
  because they carry cloud keys and take the working two-tier path.
- Note: this does **not** wire a local Ollama model into extraction — `llm_provider=ollama`
  still does not enable LLM extraction; that remains a separate, unimplemented gap.
- Released manually (out of CI) because the smart-memory-org publish pipeline is billing-blocked.

### Changed (auto, lockstep) — track smartmemory-core==1.4.51 (1.4.51)
- Version copied from smartmemory-core 1.4.51 release (single-source lockstep).

### Changed (auto, lockstep) — track smartmemory-core==1.4.50 (1.4.50)
- Version copied from smartmemory-core 1.4.50 release (single-source lockstep).

### Changed (auto, lockstep) — track smartmemory-core==1.4.49 (1.4.49)
- Version copied from smartmemory-core 1.4.49 release (single-source lockstep).

### Changed (auto, lockstep) — track smartmemory-core==1.4.48 (1.4.48)
- Version copied from smartmemory-core 1.4.48 release (single-source lockstep).

### Changed (auto, lockstep) — track smartmemory-core==1.4.47 (1.4.47)
- Version copied from smartmemory-core 1.4.47 release (single-source lockstep).

### Changed (auto, lockstep) — track smartmemory-core==1.4.46 (1.4.46)
- Version copied from smartmemory-core 1.4.46 release (single-source lockstep).

### Fixed
- Remote mode `sm search` always printed "No results": `RemoteMemory.search()` predated the CORE-RECALL-LINEAGE-1 `SearchResponse` envelope (`{"results": [...]}`) and silently degraded every dict response to an empty list. It now unwraps the envelope (bare-array responses from pre-LINEAGE-1 services still work). Found live in DEMO-WALKTHROUGH-4 spike 0.1.
- Local-mode search 500'd whenever `entity_patterns.jsonl` contained a Wikidata-harvest `_comment` header row: `JSONLPatternStore._read_all()` KeyError'd on rows without `name`. Header/metadata rows are now skipped generically (mirroring core `seed_rom.py`); malformed JSON rows are skipped with a WARNING.
- `sm why` rendered evidence memories as "(unknown date)": resolved provenance evidence carries its timestamp in `metadata.created_at` (no top-level `created_at`), which `_why_date` now falls back to (then bi-temporal `transaction_time`).

### Added
- Docs: README now surfaces OKF portability (export and import your whole memory as portable Open Knowledge Format bundles, Google's OKF v0.1, with an Obsidian-native round trip), plus Links pointers to the Obsidian plugin and the web capture browser extension.
- DIST-TOUR-1: `sm tour` now launches a guided onboarding TUI that runs against an isolated local tour store, opens the graph viewer, seeds demo project facts, shows semantic search and cross-session recall, and computes a real `tiktoken` token receipt. `--no-viewer`, `--keep`, `--port`, and the stubbed `--code` branch are wired through the CLI.

### Changed
- DIST-WHY-1: `sm why "QUESTION"` is a read-only decision/provenance query: service mode finds the closest hosted decision and renders its rationale, supersession chain, and evidence (or raw JSON); local mode visibly explains its capability limit and shows closest-match derivation lineage instead.
- DIST-TOUR-1: the tour TUI now presents each step as the CLI session it teaches — `$ sm add/search/recall` commands (was raw `POST /memory/...` REST strings), command above output (was output-command-output, with the body duplicated into the scroll pane), and a two-phase search step (the command appears, then its results land). The tour box also clamps to the terminal width (`max-width: 100%`) — terminals narrower than 88 columns previously clipped its right edge.

### Changed (auto, lockstep) — track smartmemory-core==1.4.45 (1.4.45)
- Version copied from smartmemory-core 1.4.45 release (single-source lockstep).

### Changed
- README restructured around an accessible quickstart: install-to-working in the first screen, a guided CLI tour (capture, piping notes in, per-project tagging, daemon, viewer), and new "Use it with Claude Code" / "Use it with Obsidian" sections. Full command reference, evolver/plugin catalogs, and the Python API moved into collapsible sections; no information removed. CLI examples validated against a live install.

### Fixed
- `sm tour` now dwells on each guided step so semantic search results and the token receipt
  are readable in the TUI. The human tour path defaults to 4 seconds per step and can be
  overridden with `SMARTMEMORY_TOUR_STEP_DWELL`; direct `TourArcDriver` callers still default
  to no dwell.
- README command reference showed `smartmemory mcp install claude`; the actual client argument is `claude-code` (choices: `claude-code`, `cursor`, `codex`).
- DIST-CLI-QUIET-1: the CLI now installs a root logging policy (default WARNING, `SMARTMEMORY_LOG_LEVEL` to override), so cold-start adds stop printing walls of pipeline INFO chatter. Installing the root handler up front also neutralizes import-time `logging.basicConfig()` in dependencies (fastcoref). `sm worker` keeps its INFO progress lines. Pairs with smartmemory-core's DIST-LITE-QUIET-3 fixes.

### Changed (auto, lockstep) — track smartmemory-core==1.4.44 (1.4.44)
- Version copied from smartmemory-core 1.4.44 release (single-source lockstep).

### Changed (auto, lockstep) — track smartmemory-core==1.4.44 (1.4.44)
- Version copied from smartmemory-core 1.4.44 release (single-source lockstep).

### Changed (auto, lockstep) — track smartmemory-core==1.4.43 (1.4.43)
- Version copied from smartmemory-core 1.4.43 release (single-source lockstep).

### Changed (auto, lockstep) — track smartmemory-core==1.4.42 (1.4.42)
- Version copied from smartmemory-core 1.4.42 release (single-source lockstep).

### Changed (auto, lockstep) — track smartmemory-core==1.4.40 (1.4.40)
- Version copied from smartmemory-core 1.4.40 release (single-source lockstep).

### Changed (auto, lockstep) — track smartmemory-core==1.4.39 (1.4.39)
- Version copied from smartmemory-core 1.4.39 release (single-source lockstep).


### Fixed — Deleted memories left orphaned vector embeddings behind (CORE-VEC-DELETE-1)
- `sm`'s local/lite mode never actually removed a deleted memory's embedding from disk —
  `smartmemory-core`'s usearch backend had no single-item delete, so the vector index kept
  serving stale hits for item IDs that no longer existed in the graph. Fixed upstream in
  `smartmemory-core` (see its CHANGELOG); also fixes a related shutdown-time warning
  (`'CollectionAwareVectorBackend' object has no attribute '_save'`) that fired on every
  daemon/CLI exit in local mode — harmless (embeddings already persist on every write) but noisy.

### Changed (auto, lockstep) — track smartmemory-core==1.4.38 (1.4.38)
- Version copied from smartmemory-core 1.4.38 release (single-source lockstep).

### Changed (auto, lockstep) — track smartmemory-core==1.4.37 (1.4.37)
- Version copied from smartmemory-core 1.4.37 release (single-source lockstep).

### Fixed — Proxy immunity + friendly CLI errors for daemon calls (FIX-C / L1 + L4)
- **`trust_env=False` on all local daemon httpx calls.** `_daemon_request`, `is_running`,
  `stop_daemon`, and `get_status` now construct `httpx.Client(trust_env=False)` so proxy
  env vars (`ALL_PROXY`, `HTTP_PROXY`, `HTTPS_PROXY`, SOCKS) never route health-checks
  through a proxy — fixing `sm start`/`sm status` falsely reporting the daemon as down under
  a SOCKS proxy (L4).
- **Friendly CLI errors for transport failures.** Connection refused/timeout now raises a
  `ClickException("SmartMemory daemon is not running. Run \`sm start\` …")` instead of silently
  returning `None`. HTTP 5xx responses now append a `(check ~/.smartmemory/daemon.log)` hint.
  `ReadTimeout` likewise surfaces a message with the log pointer. No raw tracebacks for either
  class (L1).
- **Port-conflict message.** When `sm start` opens a port but the health check fails (another
  process is already using the port), the error message now reads "Port N is in use (possibly
  another SmartMemory daemon or process); check \`sm status\` after fixing."

### Added — `--version` flag (FIX-C / L2)
- Both `sm` and `smartmemory` entry points now accept `--version` to print the package version
  (`smartmemory x.y.z`) and exit.

### Fixed — Launch telemetry now reaches the hosted funnel in remote mode (LAUNCH-METRICS-1)
- **Daemon `/launch/event` forwards to the hosted service in remote mode** (authenticated with
  your API key), so CLI funnel events actually land in the hosted `launch_events` store. The
  CLI docstring claimed this proxying existed; it did not — events silently stayed on-disk. A
  failed forward falls back to the local `launch_events.jsonl` (never discarded, logged at
  WARNING). Local mode is unchanged: events stay local. Opt-out remains
  `SMARTMEMORY_DISABLE_LAUNCH_METRICS=1`. New `tests/unit/test_launch_emission.py` covers the
  emitter contract, JSONL append, remote forward, and the fallback (9 tests).

### Added — Code-authorship capture (CORE-CODE-PROVENANCE-1 Phase 2a)
- **Trace code back to the conversation that wrote it.** The PostToolUse hook now persists full-payload code-authorship evidence for Edit/Write/MultiEdit (alongside the existing reflection, never replacing it), anchored to a `:Session` graph node. A new `smartmemory provenance import-codex` command imports Codex `apply_patch` authorship from `~/.codex/sessions`. Capture is failure-isolated (a provenance error never blocks the normal hook) and serializes across concurrent detached hooks via the cross-process write lock.
- **Fixed: hook captures stored `origin="unknown"`.** `observe`/`distill`/`learn`/`persist` passed `origin` via `properties`, a reserved key that gets stripped — so those items were mis-attributed as `unknown` (tier 4) instead of their intended tags. The re-routed `observe` capture is corrected to `origin="hook:observe"` (tier 3); the `distill`/`learn`/`persist` siblings are flagged for a follow-up.

### Changed (auto, lockstep) — track smartmemory-core==1.4.36 (1.4.36)
- Version copied from smartmemory-core 1.4.36 release (single-source lockstep).

### Added (lockstep) — track smartmemory-core==1.4.33 (1.4.33)
- **Cold-start entity-typing parity for server mode.** Bundles the seed-pattern ROM so a fresh workspace gets deterministic dictionary entity-typing from request #1, matching Lite (CORE-RELATION-RULER-1).

### Fixed
- **No-LLM ingestion is no longer silent.** When no LLM provider key is configured, the daemon degraded to Tier-1 (spaCy) extraction without telling anyone — `add` returned a normal item id, the boot banner said nothing, and `status` showed the configured provider as if it were active. Now: the daemon boot prints an explicit `LLM extraction: DISABLED …` line, the worker-start gate logs a WARNING instead of returning silently, `/memory/ingest` returns a `warning` field that `smartmemory add` surfaces (`⚠ …`), and `smartmemory status` shows `LLM: <provider> (no API key — extraction disabled)`.
- **Anthropic/DeepSeek keys are now recognised for Tier-2.** The worker-start and ingest paths previously hardcoded a `GROQ_API_KEY || OPENAI_API_KEY` check, so a user configured only with Anthropic or DeepSeek silently got no entity extraction despite a valid key. All four providers now share one source of truth (`config.llm_key_present()`).

### Changed (auto, lockstep) — track smartmemory-core==1.4.32 (1.4.32)
- Version copied from smartmemory-core 1.4.32 release (single-source lockstep).

### Changed (auto, lockstep) — track smartmemory-core==1.4.28 (1.4.28)
- Version copied from smartmemory-core 1.4.28 release (single-source lockstep).

### Changed (auto, lockstep) — track smartmemory-core==1.4.27 (1.4.27)
- Version copied from smartmemory-core 1.4.27 release (single-source lockstep).

### Changed — quiet, correctly-attributed FREE/local first run (DIST-LITE-QUIET-1)
- The `"No API key found"` warning now appears **only in remote mode** — a local-mode
  default needs no key, so the warning was misleading first-run noise on the zero-account path.
- The `smartmemory add` CLI now declares its producer (`cli:add`) to the local daemon, so
  CLI-ingested memories are attributed as tier-1 user content instead of `origin='unknown'`.
- The local daemon `/memory/ingest` endpoint is **producer-neutral** (it no longer blanket-labels
  every caller as `cli:add`); each producer declares its own origin via request context.
- `JSONLPatternStore` (the local pattern store) declares `quiet_missing_capabilities`, so its
  expected missing-capability notes log at DEBUG instead of WARNING on the FREE tier.
- **Security:** `origin` is now a reserved ingest key — user-supplied properties can no longer
  override the producer-declared origin (which drives tier visibility and precedence guards).

### Added — `smartmemory warm` + background model warming (DIST-LITE-WARMSTART-1)
- New `smartmemory warm` CLI command pre-loads the local embedder (and reranker) so the
  first `add`/`search` is instant instead of paying a cold model load (~12s, or ~38s the
  first time the model downloads). Run once after install or before a demo. `--no-reranker`
  warms the embedder only.
- The local backend now **warms the embedder in the background at construction** (daemon
  thread) so the user's first `add()` overlaps the model load instead of paying it inline.
  Opt out with `SMARTMEMORY_NO_WARM=1`.
- Direct (no-daemon) CLI ops (`add`, `recall`) now print a one-time "First run: loading
  local models…" notice before a cold load, so first-run isn't a silent hang. (The daemon
  path already prints "loading models" at `start`.)
- Paired with the core reranker fix (non-blocking model load), this removes the
  multi-second first-run hang from the local FREE path.

### Changed (auto, lockstep) — track smartmemory-core==1.4.26 (1.4.26)
- Version copied from smartmemory-core 1.4.26 release (single-source lockstep).

### Added — lite daemon graph parity (DIST-OBSIDIAN-LITE-PARITY-1)
- Local daemon (`viewer_server` + `local_api`) now serves `GET /memory/{id}/lineage`
  (walks the `derived_from` chain, mirroring the hosted service) and
  `GET /memory/{id}/links` (incident edges in `{source_id, target_id, link_type}`
  shape). Previously missing, so the Obsidian lineage panel and graph link
  fallback 404'd against the daemon. `/health` capabilities now advertise
  `lineage`/`links` (true) and `decisions` (false, hosted-only).

### Fixed
- `reextract` logged via an undefined `logger` (NameError on failure) → use `log`;
  dropped an unused import.

### Changed (auto, lockstep) — track smartmemory-core==1.4.25 (1.4.25)
- Version copied from smartmemory-core 1.4.25 release (single-source lockstep).

### Changed (auto, lockstep) — pin smartmemory-core==0.9.48 (1.4.24)
- Automated lockstep sync triggered by smartmemory-core 0.9.48 release.


## [1.4.23] - 2026-06-04

### Security
- **Tenant-scope ingest-time alias resolution.** The opt-in `alias_resolve` stage scanned entities across the shared graph with no workspace filter, so when enabled a surface could resolve to another tenant's entity. Now workspace-scoped (core 0.9.46).

## [1.4.13 – 1.4.22] - 2026-06-02 → 2026-06-03

A run of entity-resolution and graph-quality releases (core 0.9.32–0.9.45). Highlights — not a per-bump log:

### Security
- **Search-result cache cross-tenant leak fixed.** The process-global Redis search cache now keys on tenant/workspace, closing a path where workspace A's cached results were served to workspace B for the same query (1.4.13 / core 0.9.32, SEC-CACHE-1).
- **Graph-maintenance ops no longer run cross-tenant.** `rename_entity_type` / `delete_by_run_id` silently ran UNSCOPED across every workspace (auto-scoping swallowed by a bare `except`); now scoped via `get_isolation_filters()` and fail-closed (1.4.17 / core 0.9.40, CORE-GRAPH-SCOPE-LEAK-1).

### Added
- **Cross-encoder rerank in semantic code search** (1.4.15 / core 0.9.36, CODE-RERANK-1).
- **`SmartMemory.resolve_aliases()`** — graph-maintenance op that merges unambiguous single-token aliases ("Hudson") into their multi-token canonical ("Rock Hudson"), abstaining on collisions; with opt-in collision disambiguation (1.4.14–1.4.18 / core 0.9.33–0.9.41).

### Changed
- Internal extraction-accuracy work: cross-extractor entity-node dedup, write-time entity-type coarsening, async-path canonical-key dedup, and a hierarchical, domain-tagged entity-type ontology (1.4.19–1.4.22 / core 0.9.42–0.9.45).

### Fixed
- `ontology_constrain` null-confidence crash that aborted ingests, and an empty-basis evaluation cycle overwriting a legitimate prior score with 0.0 (1.4.15 / core 0.9.34–0.9.36).

## [1.4.6] - 2026-05-28

### Fixed
- **MCP `memory_search` completely broken in local mode.** `storage.search()` rejected the `memory_type`, `enable_hybrid`, `decompose_query`, `multi_hop`, `max_hops`, and `budget_ms` kwargs the MCP server passes — every local-mode `memory_search` raised `TypeError`. Now accepts `memory_type` (post-filter) and an allowlisted `**search_kwargs`; unknown keys are dropped instead of raising. (2026-05-18.)
- **`smartmemory search` CLI crash** (`AttributeError: 'str' object has no attribute 'get'`). The daemon returns the `{"items": [...]}` contract shape but the CLI iterated the dict directly, so `r.get("content")` threw on the key string. Now unwraps `results["items"]` vs a bare list. (DEMO-WALKTHROUGH-1, 2026-05-17.)

## [1.4.3] - 2026-05-17

### Added
- **Bitemporal accuracy, attention fusion, vault sync, and recall citations** reach `pip install smartmemory` (core 0.9.8): CORE-BITEMPORAL-1 transaction-time activation, CORE-ATTENTION-FUSION-1 Phase 1, APP-VAULT-SYNC-1 Phase 0, RECALL-CITATIONS-1.

### Fixed (DEMO-WALKTHROUGH-1, lite-mode graph viewer SSE, 2026-05-17)

- **Lite daemon now serves `GET /memory/progress/stream` (SSE).** `smart-memory-graph`'s `useGraphStream` migrated WS→SSE; the lite daemon only exposed the legacy `sm.v1` WebSocket on `:9015`, so the local graph viewer never connected ("Not connected to event stream", 0 nodes).
  - `smartmemory_app/events_server.py`: SSE subscriber registry + `_to_progress_event()` reshaping raw sink items into ProgressEvent contract frames (`kind: graph.node|graph.edge`) + `_fanout_sse()` at the **single** existing `sink._q` drain point. The `ws://:9015` broadcast is byte-for-byte unchanged (SSE is an additional broadcast target, not a second queue consumer — preserves existing WS clients incl. the recorder). Cross-loop hand-off via `call_soon_threadsafe` (same bridge as `InProcessQueueSink.emit`).
  - `smartmemory_app/local_api.py`: `GET /memory/progress/stream` `StreamingResponse` (per-connection queue, 15s keepalive, disconnect cleanup), declared before `/{memory_id}` routes.
  - Verified: one ingest yields 6 `graph.node` + 10 `graph.edge` contract frames with `payload.data.memory_id`+`label`; legacy WS path unaffected.
- **Events server port now tracks the API port.** `smartmemory_app/viewer_server.py` starts the events WS on `port + 1` instead of a hardcoded `9015`. Default `9014 → 9015` is unchanged; a non-default daemon (e.g. an isolated demo on `9114`) now gets its own events server (`9115`) instead of colliding with the dev daemon's `:9015`. Enables running an isolated demo daemon alongside the launchd dev daemon.

### Added (LAUNCH-METRICS-1, Wave 2 Stream I, 2026-05-10)

- **`smartmemory_app.launch_metrics`** module — best-effort `emit(event_type, props)` POSTing to the daemon HTTP API at `/launch/event`. Honors `SMARTMEMORY_DISABLE_LAUNCH_METRICS=1` opt-out. Failures log WARNING; never raises into a CLI command path.
- Funnel emission wired into the three Stream A entry points:
  - `sm setup` / `sm init` -> `setup.complete` with `{mode: local|remote}`
  - `sm code index` -> `index.start` and `index.complete` with `{repo, files, entities, edges, elapsed_s}`
  - `sm mcp install <client>` -> `mcp.install` with `{client, dry_run}`
- **Daemon-side ingest** at `POST /launch/event` in `local_api.py`. Local mode appends to `launch_events.jsonl` in the data dir.

Contract: `smart-memory-docs/docs/features/LAUNCH-METRICS-1/launch-event-contract.json`.

## [1.4.2] — 2026-05-10

### Added (Launch Sprint Wave 1, Stream A)

- **`sm init`** — alias for `sm setup`. Same Click command registered under a second name; option/flag parity is automatic.
- **`sm code index <path>`** — wraps `SmartMemory.ingest_code()` from the core library to index Python (and optionally TypeScript) repos into the local knowledge graph. Streams structured progress to stdout (`[code:index] phase=start|done …`). Default exclusions cover `node_modules`, virtualenvs, build artifacts, and VCS dirs. Every entity is tagged with `origin = code:index` (Tier 1 user content per `smartmemory/origin_policy.py`) — set by the indexer itself, not the wrapper. Flags: `--repo`, `--language` (repeatable, `python|typescript`), `--exclude` (repeatable), `--commit-hash`.
- **`sm mcp install <client>`** — writes MCP config for `claude-code` (→ `~/.claude.json`), `cursor` (→ `~/.cursor/mcp.json`), or `codex` (→ `~/.codex/config.toml`). Pointer-only wrapper around the already-shipped `smartmemory-mcp` PyPI package — no new server logic. Flags: `--dry-run` prints the would-be config without touching disk; `--path` overrides the destination. Existing config files are merged (JSON) or section-replaced (TOML); malformed configs raise loudly rather than being clobbered.

### Changed (CORE-EXPERTISE-1 Phase 4b, 2026-05-08)

- **README "Memory Types" listing extended** with `Constraint Memory` and `Learned Memory` entries plus a new "Expertise vs knowledge" callout that explains the knowledge / expertise cohort split, points to the canonical 1-pager at `docs.smartmemory.ai/smartmemory/concepts/expertise-vs-knowledge`, and surfaces `mem.search(query, expertise=True)` for partitioned recall. No code change.

## [1.4.0] — 2026-05-04

### Fixed

- **HOOK-RECALL-RELEVANCE-1 (COMPLETE): Claude Code session-start and per-prompt hook recall payloads.** Empty `[type]` lines, duplicate concept lines, tier-4 hook noise, and unscoped recall all eliminated. **G1 (formatter primitives):** new `smartmemory_app/recall_format.py` provides `format_recall_lines()` (dedup by item_id then content, empty-content suppression, top_k cap), `derive_workspace_id()` (env-var → realpath(git-toplevel) → sha1[:12]), and `_trace()` (JSONL append at `~/.smartmemory/hook-recall.jsonl`). **G2 (recall paths):** both `storage.recall()` and `RemoteMemory.recall()` rewritten to share the formatter, apply `origin_policy.filter_by_tiers` (excludes tier 4 by default), and post-filter by `metadata.workspace_id`. **G3 (workspace propagation + retag):** daemon `/ingest` auto-derives `workspace_id` from request `cwd` and stamps it on `metadata.workspace_id`; new `--strict` recall flag (and `SMARTMEMORY_RECALL_STRICT` env var) drops legacy items with no `workspace_id` to kill cross-workspace leak; new `smartmemory retag --content X --origin seed:demo` CLI moves seed/fixture data to tier 4 in one shot (verified: 38 Alice/Atlas/Acme items retagged in dev DB). **G4 (hook scripts):** `~/.claude/hooks/smartmemory-session-start.sh` passes `workspace_id` + `include_snapshot=true`; `~/.claude/hooks/smartmemory-prompt-recall.sh` rewritten to route through the local daemon (single fix surface); `UserPromptSubmit` wired in `~/.claude/settings.json` for the first time. **G5 (integration tests):** 10 new tests in `tests/integration/test_hook_recall.py` covering no-empty-buckets, dedup, tier filter, workspace isolation, strict mode (param + env), failure-mode-empty, query mode, JSONL trace, seed origin filter — all green. 20 new unit tests + pre-existing recall_confidence + recall_flow suites green. Report: [`smart-memory-docs/docs/features/HOOK-RECALL-RELEVANCE-1/report.md`](../smart-memory-docs/docs/features/HOOK-RECALL-RELEVANCE-1/report.md).
- **`test_shutdown_calls_save_and_close` updated** to assert `SmartMemory.close()` (current code path) instead of stale `_graph.backend.close()`.

### Changed — BREAKING

- **CORE-MEMORY-DYNAMICS-1 M1b: `working` → `pending` rename (wrapper).** `smartmemory_app/lifecycle.py` distill path now writes `memory_type="pending"` (was `"working"`; the core validator rejects the old value post-rename). `smartmemory_app/cli.py` `_VALID_MEMORY_TYPES` set rebuilt with `"pending"`. `smartmemory_app/local_api.py` user_types tuple in SELECT-by-type query updated. Test fixture in `tests/integration/test_local_api_integration.py::test_node_fields_correct` updated. README evolver listing removed `WorkingToEpisodicEvolver` / `WorkingToProceduralEvolver` (retired in core M1b); "Working Memory" type description replaced with "Pending Memory".


### Added

- **CORE-PROPS-1 Phase 1b: Confidence surface wiring.** Recall excludes items below configurable confidence floor (default 0.3, `SMARTMEMORY_RECALL_FLOOR` env var). Low-confidence items (< 0.5) show `~` prefix in both CLI search and recall output. Remote recall path has parity with local path.
- **CORE-PROPS-1 Phase 2: Staleness wiring.** Stale items show `⚠` prefix in CLI search, recall, and remote recall. Wildcard search (`*`) now includes `confidence` and `stale` fields in results.
- **CORE-PROPS-1 Phase 6: Reference data filtering.** Recall always excludes `reference=True` items. Search excludes by default with `--include-reference` CLI flag. Wildcard search promotes `reference` to top-level key.

### Changed

- **DIST-QA-2: CLI cleanup.** `persist` renamed to `add`. Admin commands (`export`, `import`, `mine`, `convert-rebel`, `list-packs`, `install-pack`, `reindex`) moved under `smartmemory admin` subgroup.
- **Input validation.** `smartmemory add` rejects invalid `--type` values and empty content with clear error messages.
- **Wildcard search.** `smartmemory search "*"` returns all memory nodes (excludes entity/relation/pattern nodes from enrichment).
- **Admin reindex guard.** `smartmemory admin reindex` rejects with clear error in remote mode (local-only operation).
- **Auto-sync hooks on daemon start.** Hook scripts are recopied from the package to `~/.claude/hooks/` on every daemon start, so pip upgrades that change hook content take effect without re-running `smartmemory setup`.
- **`ingest` command removed.** `add` is now the single entry point — `ingest` was identical (both called `/memory/ingest`).

### Fixed

- **SQLite enrichment queue replaces in-memory threading.** New `enrichment_queue.py` persists Tier 2 jobs to SQLite. Separate `smartmemory worker` process drains queue — no threading, no `_drain_running` import bug, survives daemon restarts. Queue stats visible via `smartmemory status` and `/health`.
- **Daemon no longer crashes after ingest.** Disabled evolution worker in daemon pipeline profile — evolvers crash with missing typed configs (EpisodicDecayEvolver, ExponentialDecayEvolver datetime serialization). Evolution re-enabled when configs are wired properly.
- **Launchd plist has GROQ_API_KEY.** Daemon managed by launchd didn't inherit shell env vars — LLM enrichment was silently disabled.
- **Async enrichment no longer drops nodes on SQLite.** Tier 2 LLM entities used deterministic SHA256[:16] item_ids that could collide with existing nodes via SQLite's `ON CONFLICT DO UPDATE`. Entity IDs are now stripped before persist on backends without dual-node support.
- **Recall works with few memories.** Recency sort key returned `""` for `None` created_at, pushing items with missing timestamps to the end. Fixed to use `"0000-00-00"` fallback.

## [1.1.9] — 2026-03-27

### Changed

- **TUI is now a default dependency.** `textual` moved from the `[tui]` optional extra to the base install so the first-run setup TUI works out of the box. `smartmemory[tui]` still works for backward compat (no-op).

## [1.1.5] — 2026-03-24

### Fixed

- **Real-time graph viewer updates work.** The lite WebSocket events server now negotiates the `sm.v1` subprotocol; per RFC 6455 the browser closes the connection when the server doesn't echo back a requested subprotocol, so the viewer showed "disconnected" and node animations never fired.

## [1.0.10] — 2026-03-21

### Fixed

- **Search returns only matching results.** Lite mode search no longer returns unrelated memories. Text-first fallback chain (substring + keyword) replaces unreliable vector search on small corpora.
- **Add no longer drops nodes with LLM key.** Batch evolution disabled in Tier 1 config — destructive evolvers were deleting nodes during rapid sequential ingests.
- **Recall endpoint works.** `/recall` route moved before `/{memory_id}` wildcard to prevent 404 capture.
- **Recall returns results.** Recency sort and empty-query handling fixed in search fallback.

### Added

- **`smartmemory get <item_id>`** — retrieve a memory by ID via CLI.
- **Auto-restart on pip upgrade.** Daemon middleware checks installed package version every 10th request. Version mismatch triggers clean exit; launchd restarts with new code.
- **CLI retry on daemon restart.** `_daemon_request` retries once with 2s wait on connection drop for seamless upgrades.
- **Arbitrary properties.** `smartmemory add "text" --project atlas --domain legal` passes extra properties.

## [1.0.5] — 2026-03-19

### Added

#### DIST-SETUP-TUI-1 — Interactive Setup TUI (COMPLETE)

- **Textual TUI for `smartmemory setup`**: Arrow-key selection for mode, LLM provider, embedding provider. 6 screens: Welcome, LLM, Model Discovery, Embedding, Summary, Progress.
- **Live model discovery**: `@work` async worker fetches available models from ollama/lmstudio with loading indicator and graceful failure.
- **Summary screen**: Edit data directory, toggle coreference, review all choices before confirming.
- **Progress screen**: Per-step checklist with indeterminate spinner for daemon startup.
- **Graceful fallback**: Non-interactive environments (pipes, CI, `TERM=dumb`, missing textual) fall back to existing click prompts automatically.
- **Optional dependency**: `pip install smartmemory[tui]` adds Textual. Base install falls back to click.
- **`SetupResult` dataclass**: Clean contract between TUI and business logic.
- **`_can_run_tui()`**: Detects interactive terminal availability.
- **`_apply_setup_result()`**: Shared post-config logic with `on_step` callback for per-step progress updates.

### Fixed

- **`_seed_data_dir()`**: Now accepts explicit `data_dir` parameter with `expanduser()`. Previously ignored user-selected directory from setup.

## [1.0.4] — 2026-03-19

### Added

#### DIST-DAEMON-1 — Async Background Enrichment (COMPLETE)

- **Two-tier ingest pipeline**: When LLM API key is available, `POST /memory/ingest` runs Tier 1 (spaCy + EntityRuler, ~4ms) synchronously and returns immediately. Tier 2 (LLM extraction via `process_extract_job()`) runs in a background drain thread, progressively improving extraction quality from 96.9% to 100% E-F1.
- **`AsyncEnrichmentQueue`**: Thread-safe bounded deque (`maxlen=10_000`) with enqueue/dequeue_all/wait/clear/stats. Overflow drops oldest items and tracks `total_dropped`.
- **Background drain thread**: Daemon thread in `viewer_server.py` processes queued items one at a time, acquiring `_rw_lock` to serialize with API endpoints. Graceful shutdown via `_stop_event`. Re-fetches SmartMemory singleton per item to handle `/clear` invalidation.
- **Health endpoint enrichment stats**: `/health` now includes `async_enrichment` object with `enabled`, `pending`, `total_enqueued`, `total_processed`, `total_failed`, `total_dropped`.
- **`smartmemory status` enrichment display**: Shows enrichment queue stats when drain thread is active.
- **Thread safety hardened**: All read endpoints (`/graph/full`, `/graph/edges`, `/list`, `/{id}/neighbors`, `/{id}`) and `/health` now acquire `_rw_lock` for backend access.

### Changed

- **`storage.ingest()`**: Now accepts `sync` parameter. Passes `memory_type` via `context={"memory_type": ...}` instead of loose kwarg (fixes memory_type not being preserved for raw string inputs).
- **`SmartMemory.ingest(sync=False)`**: Now returns `entity_ids` in result dict alongside `item_id` and `queued`.

## [1.0.3] — 2026-03-16

### Fixed

- **Hook safety**: Namespaced hook files (`smartmemory-session-start.sh` etc.) so `smartmemory setup` never clobbers other apps' hooks. Migrates legacy registrations in `settings.json`.
- **Hook registration format**: Updated to current Claude Code hooks API format (`{matcher, hooks: [{type, command}]}`).
- **Wheel packaging**: Added `hooks/*.sh` and `skills/*.md` to `pyproject.toml` includes — were missing from built wheels.

### Added

- **`smartmemory server`** command — starts MCP server (with events-server in background).
- **`smartmemory clear`** command — deletes all local memories and resets vector index.
- **Pinned embedding provider**: `embedding_provider` config field (`local`/`openai`/`ollama`) prevents env var changes from silently switching providers and causing dimension mismatches.

### Changed

- **Default to local**: Setup question 1 defaults to local mode.
- **`events-server`** command hidden from help (still accessible for debugging).

## [1.0.2] — 2026-03-05

### Changed

- Bumped `smartmemory-core[lite]` minimum to `>=0.5.4` (DIST-QA-1: fixes Version node duplication in search results, adds `get()` to usearch backend for embedding retrieval).

#### CORE-EXT-2 — Unified PatternManager Backend (COMPLETE)

- **`LitePatternManager` deleted** from `smartmemory_app/patterns.py`. Replaced by `JSONLPatternStore`, a `PatternStore`-protocol-conformant class with atomic `FileLock`-protected writes and source provenance preservation on update.
- **`storage.py`**: `get_memory()` now constructs `PatternManager(store=JSONLPatternStore(data_path))` instead of `LitePatternManager(data_path)`.
- **`setup.py`**: `_seed_data_dir()` instantiates `JSONLPatternStore(data_dir)` (seeds `entity_patterns.jsonl` on first run via `__init__` side-effect).
- **`JSONLPatternStore.save()`**: source field is written on CREATE only — not overwritten on frequency increment updates. Matches FalkorDB `ON MATCH SET` provenance semantics.
- 108 unit tests + 5 integration tests green; zero `LitePatternManager` references remain in source or test files.

---

## [1.0.1] - 2026-03-01

### Fixed

- Bumped `smartmemory-core[lite]` minimum to `>=0.5.3` (fixes pymongo lazy import, VectorStore lazy init, and no-op VersionTracker for SQLiteBackend).

## [1.0.0] - 2026-03-01

### Breaking Changes

- **Python 3.11+ required.** Dropped Python 3.10 support (intentional product decision — `tomllib` stdlib, `asyncio.TaskGroup` alignment).
- **Package renamed** from `smartmemory-cc` to `smartmemory`. CLI entry point renamed from `smartmemory-cc` to `smartmemory`.
- **Core library renamed** from `smartmemory` (PyPI) to `smartmemory-core`. Python import name (`import smartmemory`) is unchanged.

### Added

#### DIST-LITE-5 — Setup, Config & Dual-Mode Backend

- `config.py` — XDG-aware config at `~/.config/smartmemory/config.toml`. `SmartMemoryConfig` dataclass, `load_config()` / `save_config()` (UTF-8 explicit), env var overlay, `UnconfiguredError`, `get_api_key()` / `set_api_key()` with OS keychain via `keyring`, `_detect_and_migrate()` for upgrade path. Mode validation: invalid `mode=` in config file warns and returns unconfigured; invalid `SMARTMEMORY_MODE` env var raises `ValueError` immediately.
- `remote_backend.py` — `RemoteMemory` class: httpx client wrapping the hosted API. Same MCP tool interface as local storage (`ingest`, `search`, `get`, `recall`), plus graph methods for the viewer (`get_graph_full`, `get_edges_bulk`, `get_neighbors`). `_request()` never raises. `get_neighbors()` normalises response to always include `edges` key (service omits it). `recall()` deduplicates on both `item_id` and `id` field names. `login()` persists `team_id` to config after successful auth.
- `storage.py` — dual-mode dispatch: `get_memory()` returns local `SmartMemory` or `RemoteMemory` based on config. Unconfigured state raises `UnconfiguredError` (upgrade auto-migration attempted first). All four operations (`ingest`, `search`, `get`, `recall`) have explicit remote branches — no duck-typing across asymmetric return types (`MemoryItem` vs `dict`, `sort_by` support). `filelock` imported lazily inside `ingest()` only (not available in base install).
- `local_api.py` — `_get_mem()` wrapper: `UnconfiguredError` → HTTP 503 with setup instructions; `ValueError` (invalid mode) → HTTP 400. `_get_backend()` routes through `_get_mem()` so all local paths share the 503 guard. All viewer endpoints dispatch to `RemoteMemory` graph methods in remote mode.
- `setup.py` — `smartmemory setup` questionnaire: choose local or remote mode, install `[local]` deps on demand (uv or pip), ask pipeline questions (coreference, LLM provider, data dir), write config, wire Claude Code hooks (local mode) or validate API key + store in keychain (remote mode).
- `server.py` — `login`, `whoami`, `switch_team` MCP tools (delegate to `RemoteMemory` in remote mode; no-op in local).
- `pyproject.toml` — `[local]` extra: `smartmemory-core[lite]>=0.3.1` + `filelock>=3.12`. Base install adds `httpx`, `keyring`, `tomli-w`. `requires-python` raised to `>=3.11` (intentional — `tomllib` stdlib).
- Tests — 102 unit tests (was 78): `test_config.py` (21), `test_remote_backend.py` (13 new), plus coverage for 503/400 error paths, remote dispatch branches, singleton isolation, and auth tool delegation.

### Added

#### DIST-LITE-4 — Loginless Pip-Bundled Graph Viewer

- `local_api.py` — FastAPI sub-app mounted at `/memory`; `GET /graph/full`, `POST /graph/edges`, `GET /list`, `GET /{id}/neighbors`, `GET /{id}`. `_flatten_node()` promotes `node_category`, `entity_type`, and other viewer fields from SQLite's nested `properties` blob to top-level. Route ordering ensures `/{id}/neighbors` resolves before `/{id}`.
- `viewer_server.py` — module-level `app = _build_app()` (side-effect-free); mounts `local_api` at `/memory` and serves built static assets via `StaticFiles(html=True)`. `main()` calls `start_background()` (idempotent) then `uvicorn.run()`.
- `static/index.html` — built viewer bundle (replaced placeholder by `make build-viewer`); hatchling picks it up via `smartmemory_cc/static/**/*` in `[tool.hatch.build.targets.wheel].include`.
- `cli.py` — `viewer [--port N] [--no-browser]` command with lazy import matching the `events-server` pattern.
- `pyproject.toml` — added `fastapi>=0.110`, `uvicorn>=0.29` dependencies; added static asset glob to wheel include list.
- Option B delete endpoints (`DELETE /{id}` and `DELETE /graph/nodes/{id}` → 405) added because `GraphExplorer` has no `readOnly` prop.

#### DIST-LITE-3 — Lite Mode Graph Viewer Animations (Phase 2 — plugin)

- `event_sink.py` — process-singleton `get_event_sink()` with double-checked locking; safe for concurrent calls from main thread (`get_memory()`) and daemon thread (`_serve()`).
- `events_server.py` — asyncio WebSocket broadcaster on port 9004. `start_background()` spawns a daemon thread; `_server_thread_lock` makes it idempotent under concurrent callers. Loop captured inside `_serve()` after `asyncio.run()` starts it; `sink.attach_loop(None)` called in `finally` regardless of exit path. `asyncio.wait_for(timeout=1.0)` allows `stop_event` check on idle queue. `return_exceptions=True` in `asyncio.gather` so a broken client never kills the broadcast loop. `OSError` on bind logged as warning, not raised.
- `_to_viewer_message()` — reshapes raw sink queue items to the `new_event` schema expected by `classifyEvent.js`: `type`, `component`, `operation`, `name` at top level; node/edge payload nested in `data`.
- `storage.py` — `get_memory()` now passes `event_sink=get_event_sink()` to `create_lite_memory()`.
- `server.py` — `main()` calls `start_background()` before `mcp.run()`; wrapped in `try/except` so MCP always starts even if the port is unavailable.
- `cli.py` — `smartmemory-cc events-server [--port N]` command for standalone debug use.
- `pyproject.toml` — `websockets>=12.0` added to dependencies.

## [0.1.0] — 2026-02-23

### Added

- **LitePatternManager** (`smartmemory_cc/patterns.py`) — JSONL-backed entity pattern store
  duck-typing `PatternManager.get_patterns()` for `EntityRulerStage`. Bundled seed patterns,
  frequency gate (≥2), atomic rewrite via `.tmp`. Graceful degradation when seed file absent.

- **Storage singleton** (`smartmemory_cc/storage.py`) — double-checked-locked `get_memory()`,
  filelock-protected `ingest()`, `_data_path` module var so lock and singleton always share the
  same directory. `_shutdown()` logs warnings on save failure (never silent data loss).

- **FastMCP server** (`smartmemory_cc/server.py`) — `memory_ingest`, `memory_search`,
  `memory_recall`, `memory_get` tools; all error-safe (return strings, never raise).

- **CLI** (`smartmemory_cc/cli.py`) — `persist`, `ingest`, `recall`, `setup`, `uninstall`
  commands. Entry point: `smartmemory-cc`.

- **Setup/teardown** (`smartmemory_cc/setup.py`) — idempotent hook registration via
  `_get_hook_registrations()` (lazy, patchable in tests), skill copy with no-overwrite,
  `SMARTMEMORY_DATA_DIR` env var honoured throughout.

- **Session hooks** — `session-start.sh` (recall on session open), `session-end.sh`
  (persist last assistant message), `post-tool-failure.sh` (ingest tool errors, skips interrupts).
  All hooks exit 0 and redirect stderr to `~/.smartmemory/hooks.log`.

- **Skills** — `/remember`, `/search`, `/ingest`, `/orient`.

- **Sync stub** (`smartmemory_cc/sync.py`) — raises `NotImplementedError` if
  `SMARTMEMORY_SYNC_TOKEN` set, silent no-op otherwise.

- **Test suite** — 31 unit tests + 12 integration tests (real SQLite + usearch, no mocks).
