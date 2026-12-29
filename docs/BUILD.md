# Building on it

The hub is plain Python and JavaScript, with no packages and no build step. After you change a file, restart the hub and reload the page.

| File | What it does |
| --- | --- |
| `hub.py` | The command line |
| `core/config.py` | Reads and checks `local/` |
| `core/codex_route.py` | Builds and verifies optional per-invocation Codex settings for an API. The page retains the API identity and billing warning. Only a verified, selected route receives the local tools |
| `core/runner.py` | Runs one program or API call |
| `core/web_access.py` | Enables native web tools for tasks and reads source URLs from API replies |
| `core/browsing.py` | The [shared browser](BROWSER.md): who may use it, one at a time, its window and the options for each program |
| `core/browser_server.py` | Runs as a program of its own between the assistant and Playwright MCP, and passes on only allowed tools and addresses |
| `core/check.py` | The test that unlocks an assistant |
| `core/engine.py` | The ways of working and the prompts |
| `core/turns.py`, `core/activity.py` | Per-step history, questions, recovery, program events and reported usage |
| `core/topics.py` | Lets the assistant that answers say that a message belongs in another conversation, and keeps it until the user picks one |
| `core/pace.py` | Every time limit, the stage report, saving after twelve hours, and how often a failed step is tried again |
| `core/live.py` | Open lines to Claude Code and Codex, so the hub can send a message without interrupting them |
| `core/actions.py` | References, reviews, comparison branches and task management |
| `core/files.py` | Task folders, uploads, output snapshots, image recovery and ZIP downloads |
| `core/preflight.py`, `core/win_access.py` | Checks project folders before dispatch. HTTP 409 lists `folderCheck.root` and `folderCheck.problems`. If `folderCheck.challenge` is present and the user chooses to continue, retry the same `request_id` and body with the challenge in `folder_approval`. The server rechecks the folder and issues. No ACLs are changed |
| `core/integration.py` | Line merging, conflict choices, syntax checks, tests and rework |
| `core/desktop.py` | System folder picker, reveal in folder and performance statistics |
| `core/accounts.py` | Staged readings, account labels and chart events |
| `core/models.py` | Model lists, effort levels and each assistant's default |
| `core/notes.py` | Key facts, handoff card and memory |
| `core/copies.py` | Copies of the project for parallel work, and putting the changes back |
| `core/quota.py` | Usage readings, history, forecasts, low usage notice |
| `core/notify.py` | Notices, and the chat apps they go to |
| `core/popup.py`, `core/toast.py` | Pop-ups on this computer. `toast.py` runs as a program of its own on Windows |
| `core/store.py` | SQLite |
| `core/processes.py` | Keeps a program and everything it starts together, so all of it can be ended |
| `core/words.py` | Notices and system messages in four languages |
| `core/lock.py` | Lets only one hub use a `local/` folder at a time |
| `core/access.py` | The key for each run, so only this user can use the hub |
| `core/window.py` | The hub's own window |
| `core/server.py` | The local page and API |
| `web/` | The page. All wording is in `text.js`, in English, Chinese, Korean and Japanese. `said.js` translates messages from the hub. The round table, relay track and theme change are in `motion.js`, workflows, changes and notes in `work.js`, task controls, downloads, confirmations and the choice for a new topic in `actions.js`, and usage pages in `track.js` |

## Common changes

- **Another assistant, usage reader or notification:** no code here. Use `local/`. See [CONNECT](CONNECT.md), [QUOTA](QUOTA.md) and [NOTIFICATIONS](NOTIFICATIONS.md).
- **Another way of working:** add its name and its range of allowed member counts to `MODES` in `engine.py`, write a method like `review`, then add a button and wording in `web/`. `run.ask()` asks one assistant and saves the answer. `run.attempt()` does the same but lets the others go on if it fails.
- **A fixed order of steps:** no code either. Save it as a workflow under Custom on the page.
- **Different instructions for the assistants:** the texts are in `engine.py`, and those for the notes in `notes.py`.
- **Another language:** copy the `en` part of `web/text.js` and add the language to `LANGUAGES` and `LOCALE` there. The later blocks in that file list one text for each language, in the order of the list below them, so add yours to both. Do the same in `web/said.js`, which translates the hub's own messages for the page, and in `core/words.py`, which holds notices and system messages. Then add the code to `language` in `core/config.py` and to the time zone search in `web/actions.js`. A message that isn't in `said.js` stays in English.

## The local API

It answers only on `127.0.0.1`, port 8765 unless `local/settings.json` says otherwise. If another program has that port, the hub takes one of the next 19. `local/run.json` holds the port in use. Requests and responses use JSON except for uploads and downloads. Except for `GET /api/health` and `POST /api/open`, each call needs the header `X-AI-Hub` with the key of this run, which is in `local/run.json` and changes at each start. The simplest way in is `python hub.py ask`. In Python, `core.access.find()` returns the address and the key after checking that the hub is the one answering.

The page keeps the last response in memory for each of four requests, `state`, `tasks`, `tasks/<id>` and `tasks/<id>/live`. To check for changes, send its `ETag` in `If-None-Match` with the same URL and key. A `304` has no body. Searches and filtered lists always return the full result.

| Call | What it does |
| --- | --- |
| `GET /api/health?challenge=...` | Works without a key. `proof` shows that the hub knows it |
| `POST /api/ticket`, `POST /api/open` | Create a one-time ticket, then redeem it with `{"ticket":"..."}` |
| `GET /api/state` | Assistants, problems, channels |
| `POST /api/check` | `{"member": "codex", "edit": false}`. Sends a test message. For an existing API, add `"codex": true` to test its tool route independently |
| `GET /api/tasks/<id>/live` | State and text so far of the calls that are running, by message id. The page asks for it several times a second |
| `GET /api/tasks`, `GET /api/tasks/<id>` | Pinned and recent tasks. `?q=` searches titles and messages and returns the matching message id in `hit`. Task detail includes `messages`, `files`, `pending`, `queue`, `stats`, `unfinished` and `layouts`. Each stored turn has its own mode, member order and dropped seats |
| `POST /api/tasks` | Starts a task, returns its `id` |
| `POST /api/tasks/<id>/reply` | `{"text": "..."}` continues it. For both reply and queue the page sends the displayed `turn` and `base_edit` from the saved setup. A stale turn or a permission that has since been revoked returns 409 |
| `POST /api/tasks/<id>/topic` | For replies and queued messages sent with `"topic_guard": true` in `solo` or `review`. If the assistant takes one for a new topic, the turn is undone and task detail has its id in `topicDraft`. Send that as `item` to get `text` and `files`. Add `take:true` to claim it, which works once, then send it wherever the user wants. `{"list": true}` returns the titles of the other tasks |
| `POST /api/tasks/<id>/queue` | Send a reply body with the current `turn` to enqueue it. For an existing entry send its `item` id, `turn` and `action` (`guide` prioritizes the next turn, `send` interrupts and sends, `cancel` removes). A stale interrupt cannot stop a later turn. Manual stop and server restart pause queued work. |
| `POST /api/tasks/<id>/stop`, `/delete`, `/restore`, `/purge`, `GET /api/trash` | Stop work, move an idle task to trash, restore a task, delete a task in the trash for good with its files in `local/`, or list trash. The hub purges tasks after 10 days in the trash |
| `POST /api/tasks/<id>/manage` | Send one of `title`, `pinned`, `favorite` or `{"member":"a","drop":true}`. Use false to restore a proposal. `{"abandon":true}` with the `turn` you saw puts an unfinished step aside after an error or a stop, and false takes that back |
| `POST /api/tasks/<id>/act` with `{"action":"fork","source":42}` | Start a read-only branch through a completed message without calling an assistant. The history lists children under `parent`. Add `?favorite=1` to `GET /api/tasks` for saved conversations |
| `POST /api/tasks/<id>/act` | Send `action`, `text`, `source` (message id) and `targets` (member ids) for `reply`, `review` or `existing`. Compare also accepts `pick` with source and optional reason, `mutual` with text, and `synthesize` with text, one target and optional quotes. Use `turn` for earlier comparisons, including when calling `manage` to drop or restore a seat. `pick` uses the source message’s turn |
| `POST /api/tasks/<id>/answer`, `/resume` | Answer a pending question with `id` and ordered `answers`: an option or any text up to 4,000 characters. To resume, send the `turn` you saw and optionally map failed slots to member ids in `replace`. A stale turn returns 409. After a pause, editing requires fresh `confirm:true`. A request for leave to change files (`permission` in the question) needs `grant:true` or `false`, and `answers` may be empty. `scope` in the question says what the leave covers. Settled questions are in `asked` of the task, each with the `message` it belongs to |
| `POST /api/tasks/<id>/access` | Send the current `turn` and a boolean `edit` while an Assign or Do + review turn is running or unfinished. A stale turn returns 409. Changes apply from the next step. Messages already in the queue follow: they lose edit access with read-only and get it back when the user allows changes again. Directed replies and file rework have their own rules |
| `GET /api/page`, `POST /api/page` | What the page remembers: theme, language, time zone, drafts, folded messages and the access choice of each task. Send `{"set": {"theme": "dark"}}` to change entries. An empty text removes one, and unknown names are ignored |
| `POST /api/upload?name=...`, `POST /api/discard` | Upload a raw body with Content-Length and a URL-encoded filename. Discard an unattached upload by `id` |
| `GET /api/tasks/<id>/files/<asset-id>`, `/files/zip` | Download bytes with the same key. For a ZIP of one message, append `?message=<number>` |
| `POST /api/tasks/<id>/file` | Look up a saved file by `id`. Add `show:true` to reveal the saved copy in the file manager |
| `POST /api/folder` | Opens a local folder picker if Tk is available. An empty result means the user cancelled |
| `GET /api/performance`, `POST /api/enable` | Last 30 days of results. Set `member` and boolean `enabled` to pause or resume new work and readings |
| `POST /api/tasks/<id>/accept` | Ends a task that waits for the user's decision after its last review, or for changed files. |
| `POST /api/tasks/<id>/validate`, `/rework` | Validate a selection. To run an existing test, add a relative `script` and fresh `confirm:true`. For rework, send the failed selection with `member` and fresh `confirm:true`. To ask for changes instead, add `notes` (`{"file": "what to change"}`), and list the files already `approved` and `rejected`. The member works on a copy, and everything comes back as a new set of changes |
| `GET /api/tasks/<id>/changes`, `POST /api/tasks/<id>/use` | What parallel work changed. `use` takes the `id` of the changes and `{"picks": {"file": "member"}}` and writes those files into the project. Files listed in `rejected` stay out and can still be picked later |
| `GET`, `POST /api/tasks/<id>/notes` | Key facts and handoff card with older versions. To save, send `kind` (`facts` or `card`), `value` and `after`, the id of the version you saw. To bring back an older version, add its id as `from` |
| `GET`, `POST /api/memory` | The memory for all tasks. `python hub.py memory` shows or replaces it without the page |
| `GET`, `POST /api/flows`, `POST /api/flows/delete` | Saved workflows |
| `POST /api/models/refresh` | `{"kind": "cli"}`, `{"kind": "api"}` or `{"member": "codex"}`. Reads the model lists without sending a message |
| `POST /api/models/daily`, `/seen` | Reads every list once a day, when the page is opened. `news` in `/api/state` holds what changed until the page reports it as seen for `members` |
| `POST /api/models/choose` | An assistant's default `model` and `effort`, or the models to show in `picked`. To switch a verified API, send `member` and `route` together. Use `codex` or `direct` |
| `GET /api/quota?from=...&to=...` | Usage between two times in Unix seconds, up to 366 days. Without them, today. `moods` separates subscription limits from currency balances. The live `totals` summarize recorded replies and reported tokens, excluding copied branch history |
| `GET /api/quota.csv?from=...&to=...` | The readings as CSV |
| `POST /api/quota/refresh`, `/settings` | Reads usage now, changes the settings described in [QUOTA](QUOTA.md) |
| `POST /api/quota/account` | Use the pending `member` and `at`, with `reason` set to `normal`, `reset`, `plan`, `switch` or `form`. `form` means that the reader was adapted, and drops what it printed before. For a switch, supply an `account` label. It settles the readings up to the next change. Both quota GET routes accept `accounts` as a URL-encoded JSON map of member ids to labels |
| `POST /api/quota/prompt` | Claims the next question the page may open by itself, as `member` and `at`, or nothing. `changes` in `/api/state` holds all open questions |
| `POST /api/notify/test` | Send a real test to the channel identified by `name`. Ask the user first |
| `POST /api/notify/set` | The user's choices for the chat app `name`: `on`, `title` and single events, such as `{"events": {"done": false}}` |
| `POST /api/looking` | The page says whether it is in front (`now`), with its own `page` id and a rising number `n`. `went` confirms the `goto` from `/api/state`, which a click on a pop-up sets |
| `POST /api/popup`, `/api/popup/test` | The same choices for pop-ups on this computer, without a name. The test shows a real one |
| `POST /api/browser` | `action` is `on`, `off`, `open` or `clear`. `browser` in `/api/state` says whether it is on and what is `missing` |
| `POST /api/browser/login` | Opens the page named in an open question, given as `task`, `id` and `index` |
| `POST /api/shutdown` | Closes the hub |

For creation, reply, queue, act, resume, answer and rework, reuse one `request_id` for retries of the same request. Choose 12–80 letters, digits, underscores or hyphens. A changed request with that id returns 409. Use a new id for each new intent.

`"browser": true` in a task or reply gives the shared browser for that message only. An answer to a question with `asks` needs `grant`, as `true` or `false`.

A task or reply can include up to six upload ids in `attachments`. A reply can also include up to eight `quotes`, each with an original message `id`, selected `text` and optional `note`. The page exports the displayed history as Markdown locally.

### Example task

```json
{
  "text": "What should be done",
  "mode": "review",
  "members": ["codex", "claude"],
  "rounds": 3,
  "milestones": false,
  "models": {"codex": "a model from its list"},
  "efforts": {"codex": "high"},
  "folder": "C:\\projects\\app",
  "edit": true,
  "summary": ""
}
```

| `mode` | `members` |
| --- | --- |
| `solo` | One |
| `review` | Two: the first does the task, the second reviews it |
| `compare` | Two to six, each answering alone |
| `discuss` | Two to six, taking turns |
| `parallel` | Two to four: the first checks the plan and the result, the others each do their part |
| `custom` | Leave it out. Send `steps` instead, one to ten of `{"who", "task", "model", "effort", "edit", "previous"}` |

`summary` is the id of the assistant that writes the conclusion for `compare` and `discuss`. In `review`, `rounds` is the number of reviews, 1 to 3. With `milestones`, `review` and `parallel` can run up to 100 rounds. The page turns it on for a new Do + review, with 5 rounds. The API and `ask` leave it off unless you send it. `draft_only` defers a regular review. Discussion accepts 1–10 rounds. Both `anonymous` and `early` default to false. Set `previous:false` on a custom step to omit the prior reply from the prompt. For `solo` and `review`, `workspace:true` lets the user choose a task folder for editing without naming a project. `edit` works with `solo`, `review` and `parallel`. In `custom`, each step has its own. A task ends as `done`, `needs_you`, `failed` or `stopped`. While the hub is locked, starting a task returns 423.

## What each assistant gets

Every message starts fresh, whoever answers. The hub puts together the memory, the key facts, what the user wrote earlier (about 6,000 characters), the handoff card, all messages newer than the card and the full last answer. After its answer, the assistant doing the work writes the facts and the card between marks such as `<handoff-3fa9c1>`. The code is new for each message, so an example in an answer is never taken for a note. The hub takes the notes off before it shows the answer. Reviewers, the assistants in `compare` and the workers in `parallel` write none. If the marks are missing or a note can't be used, the old notes stay and the newer messages are sent in full, up to `history_chars` in `local/settings.json`.

Programs get a redacted transcript path. Follow-ups in Compare include only the user's regular messages and that assistant's own answers. Anonymous discussion uses aliases, omits notes and starts its history at the first anonymous turn. A directed reply or review quotes the selected answer. Each call gets a new random marker for questions, notes or ending a discussion. The hub waits ten minutes for an answer before pausing. The assistant is told to save its work before it asks. What it writes before the question is kept and goes to the next try. A reply to a question never grants access.

With `topic_guard`, the first assistant is also asked to compare the message with the conversation. Only the mark `<topic-…/>` with the code of this call, and nothing else in the answer, undoes the turn. Until the first answer the message isn't part of the history. A stop, an error or a restart puts it there as usual, and the hub never sends it again by itself. If files were changed already, the step fails instead, so that nothing gets lost.

### Reviews and fixes

The reviewer starts with one word. `grade` in `core/engine.py` reads it, and anything unclear counts as `CHANGES`. That includes a question such as `APPROVED?` and an approval with `CHANGES` or `BLOCKED` later on the same line. In step-by-step work, `APPROVED` only passes the step.

| Word | Meaning | What happens |
| --- | --- | --- |
| `APPROVED`, `COMPLETE` | Everything is right | The task is done |
| `CONTINUE` | This step is right | The next round begins |
| `CHANGES` | Something must be fixed | One fix per round, two in the final review |
| `BLOCKED` | A serious problem | Up to three fixes, then the work stops |

`LAST` after `CHANGES` or `BLOCKED` says that no steps are left, so the final review begins before the round limit. When the fixes are used up, the reviewer is told that its next reply is the report. The task ends as `needs_you` with `outcome` set to `changes` or `blocked`. The limits are `FIXES` and `SERIOUS` at the top of `core/engine.py`. In `parallel`, a fix is the next round, so the limits count rounds there. Finished answers are replayed when a task is resumed, so any new rule must depend only on their text.

`core/activity.py` keeps the text of a running call too. `write()` takes the next few words and `settle()` the finished piece. `visible()` cuts the marks for the hub, hides keys and holds back the last unfinished word. The page gets the last `SHOWN` characters. Nothing is saved until the call ends. Only `GET /api/tasks/<id>/live` returns the text and the state, so the task detail isn't sent again while nothing else changes. While a task runs, `pulse()` in `web/app.js` updates its clocks and states and leaves the rest of the conversation alone.

`core/activity.py` also counts actions that repeat with the same result. After `HINT` times the page mentions it. After `REPEATS` times the step stops and the task becomes `needs_you`. Commands that wait or poll are left out, and so are file changes. `POST /resume` tries the step again and tells the assistant to find another way. `POST /stop` leaves it there.

### Long work

All limits are in `core/pace.py`. Time asleep and time spent waiting for the user don't count.

| After | What happens |
| --- | --- |
| 2 hours in one call | The hub asks for a stage report. To go on, the assistant ends it with `<more-3fa9c1/>` and the next round starts with that report. The user gets no alert |
| 30 minutes more without a report | The step stops and the task becomes `needs_you` |
| 2 hours in step-by-step work | The assistant is asked to save and hand in for review. It is never stopped for this |
| 12 hours of work in one turn | The assistant is asked to save, then the task becomes `needs_you`. `POST /resume` starts the time again |
| 30 minutes without any output | The step fails. Programs without an event stream and APIs may take as long as their `timeout`, if that is longer |

Claude Code gets such a message through `--input-format stream-json`, and Codex through `turn/steer` of `codex app-server`. The command in `members.json` stays as it is. If the line can't be opened or the command has options that `core/live.py` doesn't know, the normal command runs. Other programs find a file path and a time in their prompt, and the hub writes the message there. A direct API can't be reached during a request.

In step-by-step work and in rounds that go on, a step that fails is tried again up to three times. Errors that another try can't solve, such as a missing key, aren't. `Run.join` passes on up to 30,000 characters of one answer. The transcript has all of it.

### Storage and upgrades

`AI_HUB_LOCAL` overrides `local/`. Keep this directory separate from projects. On startup the hub adds missing columns and creates any missing tables in `hub.db`. It stores step plans, calls, pending questions, request receipts and file references there. An interrupted task can reuse its completed steps. A task from an older database may have only its message history.

Without a project, the working folder is under `tasks/<id>/work/`. Programs receive paths to attachments they can see in this turn. Claude Code gets a temporary directory of copies via `--add-dir`. The hub removes that directory when the call ends. It never adds the shared upload archive to the command. Direct API calls share a 100,000-character budget for UTF-8 text, newest attachments first. Skipped files have a name and reason. Files under `files/<asset-id>/` are snapshots. Replies cannot point the server at arbitrary local paths. For supported image tools, the hub uses a session id from the program's structured output to collect newly generated images. See [Security](../SECURITY.md).

## How parallel work handles files

Each worker gets a project copy under `tasks/<id>/parallel/<turn>/`. These copies stay available after interruption. The hub removes them after the review finishes. Temporary test and rework copies are separate. `.git`, folders such as `node_modules`, `.env` files and other names for them, links and files over 30 MB are left out. A project over 400 MB or 20,000 files is refused. Nothing reaches the project until the user has looked at the changes and picked them. If one of those files was changed in the project in the meantime, the hub writes nothing. It looks again right before it replaces each file. If one was changed in just that moment, it stops there, keeps the user's version and says how many files are already in the project.

A reviewer using the direct API can't open files, so the hub sends it the changes as text. Files that didn't fit, and files from a worker that failed, are marked and never picked beforehand.

The hub merges independent edits to UTF-8 lines without Git. Overlapping edits require a selection. Binary files, large variants and delete conflicts use whole versions. For `validate` and `use`, send the change `id` and a `picks` map with a member id, `@auto` or `@parts` for each filename. For `@parts`, add `pieces` keyed by filename with an ordered list of member ids per conflict, such as `{"a.py":[["a"],["b","a"]]}`. The server reconstructs the file from its own copies.

Syntax checks cover Python, JSON and, if Node is present, JavaScript. A confirmed test runs in a temporary copy with the user's permissions. Changes to the selection or the tested project require another test before writeback. The hub never applies a deletion.

## Before you share a change

```
python -B -m unittest discover -s tests
node tests/page_checks.cjs
```

The tests use a stand-in program, so they call no AI and cost nothing. With Node.js installed they also run the page's scripts in a simulated page. They don't replace a look in a real browser. Keep these promises, which the tests check:

- Nothing runs through a shell, and a task's text is never treated as a command.
- An assistant that hasn't passed the check can't work.
- An answer is shown as text, never as HTML.
- Other websites, and programs without the key of this run, can't reach the hub.
- Every way of working starts read-only unless the user chose otherwise, and an assistant in any of them may ask for leave. `lasting` in `core/turns.py` says when leave stays for the conversation. Otherwise it is in `grants` of the turn's plan, for one assistant in one role. `grant_owners` records who received it, including a substitute. Each concurrent worker gets a project copy. A parallel reviewer who can edit also gets a temporary copy, even if the workers changed nothing. Only the latest set of proposals is open for selection and rework.
- Leave to change files is the user's choice for a conversation. It stays until they change it, and a new conversation starts read-only. The page shows who may change files, and where, before a changed setup is sent. A task that is picked up again after a stop needs a fresh yes.
- Parallel work changes copies. Only the user can put the result into the project.
- Model lists are read without sending a message.
- The page names everyone who gets the task.
