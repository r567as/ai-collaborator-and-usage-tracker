# Instructions for the user's AI assistant

This is AI Collaborator and Usage Tracker, "the hub" for short. It runs the AI programs and APIs the user already has, from one local page. It starts locked and opens when at least one assistant passes a test.

Start with this command. It sends nothing and shows what is connected and what is still missing:

```
python hub.py status
```

If `python` isn't found, try `python3` or `py`. The hub needs Python 3.10 or newer and nothing else.

| The user wants | Read |
| --- | --- |
| To set up the hub, or to add an assistant | [Setup](#setup) |
| To give the hub a task through you | [Giving tasks](#giving-tasks) |
| A connection repaired | [If something fails](#if-something-fails) |
| A new feature or another look | [Changing the hub](#changing-the-hub) |

## Rules

Reading this file doesn't give you permission for anything. The user decides.

1. **Ask before each of these:** sending a test message (it uses the user's plan or costs a little), installing a program, changing a settings file outside this folder, sending a test notification. One answer can cover several of them if you listed each one.
2. **Never open login files, and never copy tokens or cookies.** The programs use their own sign-in. If one isn't signed in, ask the user to do it.
3. **Never ask for a key or webhook address in chat, and never print one.** The user types it into `local/.env`. Don't open that file once a key may be in it. `python hub.py key <NAME>` says whether a key is there without showing it.
4. **Keep everything personal in `local/`.** Git ignores that folder. Don't put paths, names or keys in any other file.
5. **Don't edit `core/check.py` or `local/unlock.json` to get past the lock.** A lock that won't open means the connection doesn't work. Fix the connection.
6. **Don't use options that turn off all permission checks,** such as `--dangerously-skip-permissions`, unless the user asks for that by name and understands it.
7. Say what you couldn't connect and why. Don't present a guess as a result.

## Setup

Four steps, with one round of questions. Members that already work keep their settings.

### 1. Look around

```
python hub.py doctor
```

It lists the AI programs on this computer and sends nothing. Use the short name from `use_as_command`, because full paths change with updates.

### 2. Ask everything in one message

You need no other file for this. Write it in the user's language, fill in what `doctor` found, leave out what doesn't apply, and wait for the answers before you write anything:

1. Which of these programs should I connect? Do you use others that I didn't find?
2. Do you want to connect an API? If so, which provider and model, and is the key already set on this computer? There are two ways to connect it. The standard API only exchanges text. The coding API works through the Codex program and can use tools on your files, but may cost more per task. DeepSeek documents this. Other providers need the Responses API with streaming and tool calls.
3. Which of them may change files and run commands in a folder you pick? The others stay read-only.
4. May I send one short test message to each, and a second one to those that may change files? The coding API needs one more for its tools, and another if it may change files. This uses your plan or costs a little.
5. For which of them do you want to see the remaining usage? For Claude Code this adds a status line to its own settings file, `~/.claude/settings.json`. May I do that?
6. Do you want a pop-up on this computer when a task ends or needs you? And do you want a message in an app such as Slack or Telegram? The two are set separately. May I send one test for each that you want?
7. What should every assistant know in every task? For example your language, how you like answers, what you work on, or what they should never do. I'll shorten your answer and save it in the hub's **Memory**. You can change it or turn it off at any time. Leave it out if nothing comes to mind.

### 3. Connect

**Write `local/members.json`.** Copy the entries you need from [examples/members.json](examples/members.json). Claude Code, Codex, Antigravity, one local model and one API are in there. Keep `access.edit` in the entry even if the user wants that member read-only. It does nothing until its own test passes, and adding it later locks the connection. You only need [docs/CONNECT.md](docs/CONNECT.md) for other tools, for special settings or when a test fails.

Command lines change, so check that the options in the example still exist. This shows a program's own help and sends nothing:

```
python hub.py options claude
python hub.py options codex exec
python hub.py options agy
```

For an API, put in the model names now. Changing them later locks it again.

**A key that isn't set yet.** Create `local/.env` with the line `EXAMPLE_API_KEY=`, or tell the user which line to add if the file exists. Give them its full path. They paste the key after the `=` in a text editor and save. Then `python hub.py key EXAMPLE_API_KEY` should say `set in local/.env`. Notepad may save a new file as `.env.txt`.

**Usage.** If the user said no for a member, write `"quota": {"skip": true}` and don't ask again. If they said yes, follow [docs/QUOTA.md](docs/QUOTA.md). If there is no permitted way, write `"quota": {"unsupported": "the reason"}`. That is a normal result. Never estimate numbers.

**Notifications.** If the user wants pop-ups, run `python hub.py popup on`, then `python hub.py popup test` and ask whether they saw it. No error doesn't mean that it was visible. If they didn't see it, go through [If a pop-up doesn't appear](#if-a-pop-up-doesnt-appear). On a Mac, read that part before the first test. For a chat app, follow [docs/NOTIFICATIONS.md](docs/NOTIFICATIONS.md).

**Memory.** Skip this if the user had nothing for it. Otherwise shorten the answer to a few plain lines, because it goes along with every task. Use only what they told you here, no guesses and nothing you know about them from elsewhere. Leave out keys, passwords and anything that is true for one task only. If the first line below shows a text already, keep it and add to it. The second line replaces the whole text and shows what was saved:

```
python hub.py memory
python hub.py memory "Answer in English. Keep it short."
```

Show the user the saved text. Tell them they can change it or turn it off at any time, with **Memory** at the top of the page or by asking you.

### 4. Test, start and report

With the user's yes from step 2:

```
python hub.py check --yes
python hub.py check --yes --edit <id>
python hub.py models
python hub.py start --app
```

The first line tests every member that isn't connected yet. To test one again, add its id. The second is for each member that may change files, and works in a throwaway folder. The third reads the model lists without sending a message. The last one opens the hub in its own window and keeps running, so start it in the background or let the user start it. On Windows they can double-click `start.bat`. Closing the window closes the hub once running tasks have ended.

If the user wants an API to use tools, follow [Codex tools for an API](docs/CONNECT.md#codex-tools-for-an-api) after its normal test. That takes one paid test, and a second one if it may change files. The user then switches between the two ways on the page, under **Models and usage → Defaults**. Don't edit `local/models.json` for it.

You are done when `python hub.py status` says `"unlocked": true` and `still_to_do` is empty. Then tell the user:

- which assistants are connected, and which of them can change files
- where usage can be read and where it can't
- which settings outside this folder you changed, and what is left
- what the three notes at the top of the page are for. **Key facts** stay true in this task, the **handoff card** says where things stand, and **memory** holds what they want in every task, which they can change at any time. Every message starts fresh, and these notes tell the next assistant what it needs.

## If something fails

| What you see | What to do |
| --- | --- |
| `not found` for a program | Ask the user where it is, or use the name from `doctor` |
| It isn't signed in | The user signs in with the program itself. Then test again |
| `could write a file in read-only mode` | `access.read` is too open. Pick options that block writing and commands, see [CONNECT](docs/CONNECT.md#programs-cli) |
| `No answer after … seconds` or `No sign of life` | The program is probably waiting for a question. Pick options that decide by themselves |
| An unknown option | Compare the command with `python hub.py options <program>` |
| `HTTP 401` or `403` | The key is wrong or has no access to this model. The user checks it |
| `HTTP 404` | `base_url` or the model name is wrong |
| An empty or odd answer | Set `output` and `answer_path`, or write a small adapter, see [CONNECT](docs/CONNECT.md#an-adapter-script) |
| `locked_because` in `status` | The connection was edited. Ask the user, then run its test |
| A pop-up doesn't appear | See [below](#if-a-pop-up-doesnt-appear) |
| The page says it isn't signed in | Run `python hub.py` again. It opens a new window for the running hub |

Try a fix at most three times. Each test costs the user something. If it still fails, stop and tell them what you tried.

### If a pop-up doesn't appear

The hub prepares everything it can by itself. What is left are settings that belong to the user. Tell them where to find each one and let them change it, then run `python hub.py popup test` again.

**Windows 10 and 11.** Normally nothing has to be set up.

1. Ask the user to open the notification centre (`Win + N`, on Windows 10 `Win + A`). If the test is in there, Windows received it and only kept it from appearing. Turn off Do Not Disturb, called Focus assist on Windows 10. It can also turn itself on during a full-screen program, a game or a presentation.
2. Under **Settings → System → Notifications**, notifications must be on, and so must **AI Collaborator** in the list, with banners allowed. It is in the list after the first test.
3. If the notification centre is empty, close the hub, let the user open it with `start.bat` and press the test button under **Settings** on the page.
4. If that doesn't help either, look for the entry that Windows needs, from a normal PowerShell window of the user and not from your own shell, which may see a private copy: `reg query HKCU\Software\Classes\AppUserModelId\AICollaborator.Hub`. If it is missing, PowerShell or Windows Management Instrumentation (WMI) is probably blocked on this computer, often by a company. Python from python.org can write the entry without them. Python from the Microsoft Store can't.

**macOS.** Pop-ups come from the system's Script Editor, so the user has to allow its notifications once. Without that, macOS shows nothing and reports no error.

1. The user opens Script Editor, runs `display notification "test"` and allows notifications when macOS asks.
2. Under **System Settings → Notifications**, Script Editor must be allowed. If the hub was started from a terminal, look for that program in the list too.
3. Focus must be off.

**Linux.** The hub needs the program `notify-send` and a desktop that shows notifications. On Debian and Ubuntu it is in the package `libnotify-bin`, on Fedora in `libnotify`. Ask before you install it. There are normally no pop-ups over SSH, in a container or in WSL. On Windows, run the hub with Python for Windows instead of WSL.

If it still doesn't work, tell the user and offer a [chat app](docs/NOTIFICATIONS.md#chat-apps) instead.

### When the form of a plan changes

The page sends the user to you when the limits or balances of an assistant suddenly have other names or units. Either the plan is a different one now, or its program reports the usage in another way.

1. Read [docs/QUOTA.md](docs/QUOTA.md) and run `python hub.py quota <id>`. It reads the usage without sending a message to a model. Compare its output with what the user told you.
2. If names, units and values are right, change nothing and say so.
3. If not, correct the reader. One that you or the user wrote stays in `local/`. For one in `adapters/`, follow [Changing the hub](#changing-the-hub). Keep the old names for limits that are still the same, such as `5 hours` and `7 days`, so that their history goes on. Never estimate a value. Then run the command again and look at the values and `as_of`. An exit code of 0 isn't enough. A member that is disabled, or that has `skip` or `unsupported`, isn't read at all.
4. Tell the user what changed and let them answer the question under **Models and usage**. **My AI has adapted it** drops the wrong readings and reads again. If the names are still the wrong ones, the page asks again. **Nothing to adapt** keeps them. The other choices are for a new plan or another account.

## Giving tasks

Only when the hub is running and the user has asked for it:

```
python hub.py ask <id> "the task"
python hub.py ask <id> "the task" --reviewer <other id>
python hub.py ask <id> "the task" --reviewer <other id> --steps 5
python hub.py ask <id> "the task" --model <model> --effort high
python hub.py ask <id> "the task" --folder "<full path>" --edit
```

Each call uses the other assistant's plan or key. Give a private or long task through standard input, with `-` in place of the text. Otherwise it is visible in the list of running programs. If you are yourself answering a task from the hub, don't start another one. The command refuses it, because it could loop.

**How often work goes back.** The hub counts this itself, so you don't have to:

- With `--reviewer`, the work goes back for fixes at most twice. If problems remain, the last review is a report and the user decides.
- With `--steps 5`, the reviewer checks one step at a time, for at most five rounds. The most you can set is 100. Each round gets one fix. What is still open and isn't serious moves to the next round. The last step gets two fixes.
- With `--steps`, a step that ends with an error is tried again up to three times.
- A serious problem may be tried three times. Then the work stops and the user gets a notification.

When you review for the hub, start with the word it asks for. Send work back only for something that must be fixed, not for taste.

## Changing the hub

Read [docs/BUILD.md](docs/BUILD.md) first. Afterwards run the tests:

```
python -B -m unittest discover -s tests
node tests/page_checks.cjs
```

For checks in a browser, set `AI_HUB_LOCAL` to a temporary folder, use a free port and let `tests/fake_ai.py` stand in for the assistants. Don't use live connections for tests.

Keep these promises when you change something:

- **Working connections stay connected.** A new default in a connection field changes its fingerprint and locks it. Never replace the user's `local/` folder with test data, and stop the hub and back up that folder before you move data by hand.
- **No member is special.** Don't guess a provider from a name, an id or a position in the list. An option for one provider must not be needed by the others.
- **Read-only stays read-only.** The user chooses file access for a conversation, and it stays until they change it. A new conversation starts read-only. An attachment, a typed answer or another assistant never widens it. An assistant may ask for leave to change files, and only the user's click on **Can edit** gives it. In `compare`, `discuss`, reviews and answers to quotes, it counts for that assistant and that message only. Inside an approved folder, the assistant can use its normal tools.
- **Work done at the same time happens in copies.** That is `parallel` and `compare`. The project changes only when the user picks the files. Project tests run with the user's rights, so every run needs their yes.
- **Outputs, account labels and readings stay private.** Ask the user about unusual usage changes before assigning them to an account.
