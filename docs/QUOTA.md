# Reading remaining usage

The hub shows what is left and keeps a history. It knows nothing about any provider. Each member gets a small command, a reader, that prints JSON.

## Ask first

Ask for each member, program or API, whether the user wants to see its remaining usage. Explain the details only after a yes. If they don't want it, record that and stop:

```json
"quota": {"skip": true}
```

## Then find out whether it is possible

For each member the user said yes to, in this order:

1. **Look for a documented way.** A command, a local interface of the program, or an official usage endpoint for API keys.
2. **Read the provider's terms** on automated use of that way.
3. **Test it by hand** and compare the numbers with the tool's own usage screen.
4. If any step fails, tell the user, record the reason in their language and stop:

```json
"quota": {"unsupported": "The provider has no permitted way to read this."}
```

Not acceptable: opening login files, copying tokens or cookies, scraping a web page behind a login, calling hidden endpoints, or guessing from the number of messages sent.

## What a reader prints

```json
{
  "windows": [
    {"name": "5 hours", "left_percent": 62, "resets_at": "2026-01-31T18:00:00+00:00"}
  ],
  "balances": [
    {"name": "Credit", "amount": 12.5, "currency": "USD"}
  ],
  "as_of": "2026-01-31T15:20:00+00:00",
  "plan": "plus",
  "complete": true
}
```

- Use `windows` for limits that reset and `balances` for money or credits. One of them is enough.
- `plan` and `complete` are optional. `plan` is the short name of the plan, so the hub can ask when it changes. `complete` says that these windows are all this account has. If it doesn't know the plan, the hub then asks when one appears or disappears.
- End the name of a limit with its length, such as `5 hours`, `7 days`, `1 week` or `Gemini: 30 days`. The forecast and some of the questions about unusual changes need it.
- `left_percent` is what is **left**, from 0 to 100. Many tools report what is used, so check.
- `resets_at` and `as_of` are optional and need a time zone. Use `as_of` when the numbers are older than the call.
- On failure, print a short reason to standard error and end with a code other than 0. Don't print old or invented numbers.

```json
"quota": {"command": ["{python}", "{local}/adapters/quota_mytool.py"]}
```

If the reader needs a key from `local/.env`, add its name next to `command`: `"env": ["MY_KEY"]`. It gets no other key of the hub.

```
python hub.py quota mytool
```

The hub runs readers while it is open, and only for connected members: when it starts, on a schedule and shortly before a limit resets, so that the last bit of use is counted. If the hub is opened in the last minute before a reset, it reads right away. If a reading fails, it tries again.

The user can change these settings on the tracking page. They are saved in `local/settings.json`:

```json
{"quota_auto": true, "quota_minutes": 10, "quota_low": 20, "quota_basis": 0}
```

| Setting | Meaning |
| --- | --- |
| `quota_auto` | `false` reads only when the user asks |
| `quota_minutes` | Time between readings in minutes, 10 unless you change it. The page accepts integers from 5 to 240. Older settings files can still use up to 1440 |
| `quota_low` | The percentage at which a low usage notice goes out. The page also warns you before you send a task to an assistant at or below it |
| `quota_basis` | How many recent hours the forecast looks at. `0` means the whole period |

## Separate account histories

Disabling an assistant pauses its readings and keeps its history. When the usage changes unexpectedly, the hub puts the new readings on hold and asks what happened. For a plan it offers a reset card or another reset, a plan change, a different account, and an ordinary fluctuation. When the names or units are different, the reader may have to be adapted. The page then gives the user a text for their coding AI, which finds the steps in [AGENTS.md](../AGENTS.md#when-the-form-of-a-plan-changes). It asks when

| What changes | When it asks |
| --- | --- |
| A limit goes up too early | By 10 points or more, over five minutes before the planned reset. A limit without a reset time counts when it begins again twice within one period |
| A reset time moves | By 15 minutes if the value changes by 3 points or more, by an hour if it changes by 1 or 2, and otherwise by an hour and a tenth of the period. After a planned reset, when the new period ends too early to have begun then |
| A long limit falls quickly | By more than 30 points from one reading to the next, for a limit of a week or longer. Also when that much is gone within two hours of a planned reset |
| The plan or the list of limits | The reader reports another plan, one name is replaced by a new one, a unit changes, or a limit comes or goes. The last one needs a reader that says `complete`, and only counts while the plan is unknown |

It doesn't ask about a balance that goes up or down. The history shows the difference between two readings. It also doesn't ask when a limit begins again as planned, when a five hour limit is used up quickly, or when a reset time moves along with the clock, because the period hasn't begun or the limit is a rolling one. None of the signs proves that the account changed. Two accounts with the same plan, the same reset time and similar values look alike.

The question opens by itself, once for each change and at most five times a day. It waits while you write, while another window is open, such as the news about models, and while the hub isn't in front. It doesn't open by itself for a disabled assistant. If you close it, **To confirm** stays next to **Models and usage**, and you can answer there or on the tracking page. Until then the new readings aren't in the history. A second change gets a question of its own. After each answer, the hub looks at the readings that are still on hold again, compared with the account and plan you named. The difference across a reset or a plan change doesn't count as use. If a unit changes, the values in the old one stay as a series of their own, such as `Credit (USD)`.

For a different account, choose an existing label or a short new one. Leave out names, email addresses and credentials. Choosing a history in the chart only changes the view and CSV export. Sign in to the provider's program yourself to change the actual account.

Subscription limits and balances have a chart each. Every assistant keeps its color. With all periods shown, short limits are dashed, or lighter in the daily view. Balances in different currencies are never converted. The most common currency has its scale on the left, the others on the right. "Cumulative decreases" adds up what a balance lost and ignores deposits. Click a name in the legend to hide or show its line, and click the chart to find a reading in the table. The table shows the same period as the chart, and the CSV export always has everything. The daily view compares the use that was recorded on each local calendar day. Confirmed resets, possible resets, failed readings and gaps have their own markers. A rise outside the planned reset counts as a possible reset if the limit is full again after a rise of more than one point, or if it rose by ten points or more and its reset time isn't known or moved by at least 15 minutes. Other rises are taken for fluctuations of the provider and get no marker. A gap is worked out from the time between readings, so the hub can't tell exactly when the computer was asleep.

## What the tracking page counts

Token counts come from the assistants. The hub keeps the latest cumulative reading for each invocation. If an assistant asks a question or requests permission, the next invocation adds to the same reply. A `≥` means some usage was missing. The fraction on the member card counts completed replies with full token data out of all completed replies in active conversations.

Hover over a token count to see input, the part of it that came from the cache, and output. Every total includes cached input. Antigravity reports cached input separately, so the hub adds it, also to replies from before this change. If an assistant doesn't report cached input, that line is left out. It reads the remaining plan allowance separately and never infers it from tokens. Older replies may be missing usage from before a question. Those readings cannot be recovered from a saved total.

- **Used** is the sum of all drops between two readings. After a reset it starts again, so seven days can add up to more than 100%. Use between the last reading and a reset, or while the hub was closed, may be missing. The page says so when it is.
- **The forecast** goes on at the pace of the readings so far and compares the end with the next reset. Running out more than 24 hours early is shown as "Running out early", more than 72 hours as "Critical". While more than half is left, both show only as "Keep an eye on it".
- **A balance** that goes up is listed separately, because it may be a top-up or a refund.
- **∞** means that a limit was reported before but not this time. A longer limit may still apply.

The history stays in the database in `local/`. The page can export it as CSV.

## What we know

Checked on December 22, 2026. The three readers that come with the hub are set up like this, with `quota_codex.py`, `quota_claude.py` or `quota_agy.py`:

```json
"quota": {"command": ["{python}", "{hub}/adapters/quota_codex.py"]}
```

| Tool | Result |
| --- | --- |
| **Codex** with a ChatGPT plan | Works. [adapters/quota_codex.py](../adapters/quota_codex.py) asks Codex's own [app-server](https://learn.chatgpt.com/docs/app-server) with `account/rateLimits/read`. It finds the copy inside the Codex desktop app too. If Codex is somewhere else, add its full path as the last item of the command |
| **Claude Code** with a plan | Works through the [status line](https://code.claude.com/docs/en/statusline), see below. The numbers are as old as the last answer in an interactive session |
| **Antigravity** with a Google account | Works. [adapters/quota_agy.py](../adapters/quota_agy.py) runs `agy usage --json`, which the [documentation](https://antigravity.google/docs/cli/commands/usage) offers for scripts from version 1.5.22 on. Each group of models has its own limits. Not available with a Gemini API key |
| **API keys** | Depends on the provider. Look for an official balance or usage endpoint. If there is none, say so and use `unsupported` |
| **Local models** | `unsupported`, because there is no limit |

### Claude Code

Claude Code hands its status line command the used percentage of the 5 hour and 7 day windows. [adapters/quota_claude.py](../adapters/quota_claude.py) keeps those two numbers and their reset times, nothing else.

This changes the user's Claude Code settings in `~/.claude/settings.json`, so ask first, unless they already said yes during setup. If they already have a `statusLine`, don't replace it. Show them both and let them choose.

```json
{
  "statusLine": {
    "type": "command",
    "command": "python \"/full/path/to/ai-collaborator-and-usage-tracker/adapters/quota_claude.py\" --statusline"
  }
}
```

After the next answer in an interactive session, `python hub.py quota claude` shows the numbers.
