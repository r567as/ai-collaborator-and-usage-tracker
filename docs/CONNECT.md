# Connecting an assistant

Connections live in `local/members.json`. Start from [examples/members.json](../examples/members.json).

## Web access

Every assistant can use its network tools during tasks. The hub asks for no extra approval to go online and sets no domain list or search count. Your program, network, provider and account determine what works. A search may use paid tools or add tokens to the answer. File permissions still apply.

The hub asks every assistant to fetch pages in the background and use a headless browser when possible. Task processes get `PLAYWRIGHT_MCP_HEADLESS=true` by default for [Playwright MCP](https://github.com/microsoft/playwright-mcp#configuration). Explicit environment settings take precedence. Sign-in and tools that manage their own windows may still bring a browser to the foreground.

- Claude Code gets WebSearch and WebFetch. Codex gets live search and network access for commands in a writable workspace. Antigravity can read and open URLs. Its browser can download files on editing tasks.
- The hub requests native search for [DeepSeek Flash](https://api-docs.deepseek.com/guides/web_tools/) in either API format and for [Anthropic Messages](https://platform.claude.com/docs/en/agents-and-tools/tool-use/web-search-tool). With Chat Completions it also requests search for [OpenAI search models](https://developers.openai.com/api/docs/guides/tools-web-search), [OpenRouter](https://openrouter.ai/docs/guides/features/server-tools/web-search) and [Qwen on DashScope](https://help.aliyun.com/zh/model-studio/web-search/). Source URLs returned separately appear below the answer.
- Other programs and APIs keep their own network features. If a service explicitly rejects an added search option as unsupported during request validation, the hub tries the same request once without that option. The hub uses the model and service you selected. It does not send your task to a separate search provider or change your saved connection.

For pages that need the user's sign-in there is an optional [shared browser](BROWSER.md). It is off at first.

## Fields for every member

| Field | Meaning |
| --- | --- |
| `id` | Short lowercase name, such as `codex` |
| `name` | The name shown on the page |
| `kind` | `cli` for a program, `api` for a web or local model server |
| `models` | Models that are always offered. The first is the default until the user picks another on the page. Leave it empty for Claude Code, Codex and Antigravity, because the hub can read their lists. An API needs at least one |
| `efforts` | Effort levels, such as `["low", "high"]`. Only needed if the list doesn't include them |
| `timeout` | Only for APIs and for programs whose output can't be read while they work. How many seconds they may stay silent, 10 to 7200. Below 1800 it has no effect on tasks, because every assistant gets half an hour. [All limits](BUILD.md#long-work) |
| `color` | A color such as `#2b62d2` |
| `quota` | See [QUOTA.md](QUOTA.md) |
| `enabled` | `false` hides the member |
| `notes` | Anything you want to remember |

## Programs (`cli`)

| Field | Meaning |
| --- | --- |
| `command` | The program and its arguments as a list. No shell is involved, so quotes, pipes and `&&` don't work |
| `access.read` | Arguments for read-only work |
| `access.edit` | Arguments for working in a folder: changing files and running commands. Leave it out if the assistant should never do that |
| `model_args` | How to choose a model. Default `["--model", "{model}"]` |
| `effort_args` | How to choose an effort level. Default `["--effort", "{effort}"]` |
| `output` | `text` (default), or `json` together with `answer_path`, such as `result` or `data.0.text` |
| `env` | Extra settings for this program. Never keys |
| `env_remove` | Environment variables to hide from this program |
| `env_keep` | Names of keys the hub uses that this program should get too, for example because the project's tests need one |

Inside `command` you can use:

| Mark | Becomes |
| --- | --- |
| `{access}` | The read or edit arguments. Needed if `access` is set |
| `{model}` | The model and effort arguments. Without it, the user can't pick either |
| `{prompt}` | The task as one argument. Without it, the task goes through standard input, which is better |
| `{folder}` | The project folder. The program also starts in it |
| `{python}` `{hub}` `{local}` | This Python, the hub's folder, its `local` folder |

`{prompt}` puts the whole task and conversation on the program's command line, where other programs on this computer may be able to see it. Use standard input when the program can read from it. The Antigravity example does this through [adapters/ask_agy.py](../adapters/ask_agy.py).

Programs get the computer's normal environment, so builds and tests work. Only the keys the hub itself uses are left out: everything in `local/.env` and every name in `key_env` or a list called `env`.

On Windows, a program that is really a `.cmd` or `.bat` file must take the task through standard input. The hub refuses `{prompt}` there because the text could run as a command.

Tasks run without anyone at the keyboard. Pick options that decide by themselves instead of asking, or the task will wait until it times out.

For `access.read`, use options that block writing and commands. A mode called "plan" isn't enough: Antigravity's `--mode plan` only asks for a plan first, and it could still write a file in our test. The example uses its [deny rules](https://antigravity.google/docs/permissions) through `--settings`, which apply to that run only.

For `access.edit`, the examples use each tool's own middle way. The assistant works freely in the folder, and the tool reviews risky steps itself: `--permission-mode auto` for Claude Code, `--approve-for-me` for Codex, `--mode auto` for Antigravity. If the user wants it stricter, use `--permission-mode acceptEdits` for Claude Code, `--sandbox workspace-write` for Codex or `--mode accept-edits` for Antigravity. Commands may then be refused.

When the assistant's program ends, the hub also ends whatever it left running, such as a development server. That way nothing changes files after a task is over.

### Models and effort levels

```
python hub.py models
```

This asks every connected program and API for its models. It sends no message to a model and costs nothing. Assistants that are still locked are left out. To ask one of them during the setup, add its id: `python hub.py models <id>`. On the page, the same thing happens with "Sync program models" and "Get API models".

| Tool | Where the list comes from |
| --- | --- |
| Claude Code | The list it gives to programs that embed it |
| Codex | `model/list` of its [app-server](https://learn.chatgpt.com/docs/app-server) |
| Antigravity | `agy models`. The effort level is part of the model's name there |
| APIs | `GET /models` at `base_url`. Models that only make pictures, video or embeddings are left out. Volcano Ark and MiniMax also list other makers' models. You get those once `models` names one from that maker |
| Other programs | Write `models` and, if there are any, `efforts` and `effort_args` yourself |

A new list doesn't lock an assistant. Changes to `model_args` or `effort_args` do. So does a change to `models` for an API, or to the first entry of `models` for a program.

### An adapter script

Use one when a tool needs more than one step, or prints events instead of a plain answer.

```json
"command": ["{python}", "{local}/adapters/mytool.py", "{access}"]
```

The script reads the task as UTF-8 from standard input, prints only the answer, and ends with exit code 0. On failure it prints a short reason to standard error and ends with another code. Editing the script locks the member until it passes the check again.

## APIs (`api`)

| Field | Meaning |
| --- | --- |
| `style` | `openai-chat` calls `/chat/completions`. `anthropic-messages` calls `/messages` |
| `base_url` | Everything before that path, such as `https://api.example.com/v1`. Only `127.0.0.1` and `localhost` may use plain `http` |
| `key_env` | The name of the variable that holds the key. Leave it out for local models without a key |
| `max_tokens` | Longest answer for `anthropic-messages`. Default 8192 |

First check by name whether the key is already set. This never shows the key:

```
python hub.py key EXAMPLE_API_KEY
```

If it says `set on this computer`, put the name in `key_env` and you are done. Otherwise the user types the key into `local/.env`:

```
EXAMPLE_API_KEY=...
```

The hub reads that file again for every task, so it doesn't need a restart. A variable set on the computer is only seen by programs opened afterwards.

A key in `local/.env` wins over a variable with the same name on the computer.

A request may take half an hour, or longer if `timeout` says so. If a request is stopped or runs out of time, the provider may still finish and bill it.

The standard API receives text, including readable attachment excerpts. To let an API use project tools, see the optional route below.

## Codex tools for an API

With [DeepSeek's Codex integration](https://api-docs.deepseek.com/quick_start/agent_integrations/codex/) or another compatible provider, the hub can run a model through the local Codex CLI. Check first that the model supports streaming Responses requests and tool calls. A Chat Completions endpoint isn't enough. See [Codex provider settings](https://developers.openai.com/codex/config-reference/). Each tool step can send more content to the provider and incur more charges.

1. Connect the ordinary API first. Keep its existing member ID, base address, model list and key variable. For DeepSeek the hub uses `https://api.deepseek.com` for Responses. Other providers must support `/responses` under their configured base URL. Check `python hub.py options codex exec` if you are unsure which CLI is installed.
2. Under **Models and usage → Defaults → Text connection**, choose **Test Codex tools**. After you approve the charge, Codex must read a temporary challenge file, return the correct code and leave the requested output file absent. The check uses the first configured model. Check compatibility separately before choosing another model.
3. Choose **Coding API** after the test passes. If the user wants edits, run the separate file change check in the same panel. It uses a temporary folder and requires a second approval. Give access to a project when sending a task. You can return to **Standard API** in the same menu.

For an API, the hub switches off what you gave to Codex itself: its memory of you, connectors such as mail and cloud storage, hooks, and control of your computer. Codex as a member of its own keeps all of them. This also makes requests much smaller, because the descriptions of the connectors alone can add 400,000 characters to each one. Your global `AGENTS.md` and the names of your Codex skills are still sent. A model with read access can also open other files on your computer, so this isn't a lock on the memory files.

The setup assistant can also run these commands from the hub folder. Replace `deepseek` with the configured member ID. The first command only previews the setup. Each of the next two sends a separate paid test and needs permission.

```sh
python hub.py check --codex deepseek
python hub.py check --codex --yes deepseek
python hub.py check --codex --yes --edit deepseek
```

The commands don't switch the member to the other route. Codex gets the provider settings for that one run, and the key through its named environment variable. It stays one member with one balance and one history. The chosen route is saved in `local/models.json`, and each route has its own test. You don't need a global Codex setup script or a change to `members.json`. If the tool check fails, keep using **Standard API** and verify model support, the endpoint and the installed CLI.

## What the providers allow

Checked on December 22, 2026. Terms change, so read the current page before connecting.

- **Claude Code:** users may sign in to the unmodified program with their own subscription. Other software may not offer Claude login, or collect or pass on its tokens. [Legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)
- **Codex:** `codex exec` is the documented way to run it from scripts. We found no page that states rules for hubs like this one. [Non-interactive mode](https://developers.openai.com/codex/noninteractive)
- **Antigravity:** the terms allow running the unmodified program from another interface or tool. They forbid using its login tokens elsewhere and sharing one account between people. [Terms](https://antigravity.google/terms)

For all three, the hub starts the user's own program on the user's own computer. It doesn't sign in, read login files or share an account.

If `ANTHROPIC_API_KEY`, `OPENAI_API_KEY` or a similar variable is set on this computer, a program may bill that key instead of using the plan. If the user wants the plan, list the variable in `env_remove`.
