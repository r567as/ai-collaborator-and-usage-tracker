# Notifications

The hub can tell the user when a task ends, needs them or fails, and when usage runs low. A question from an assistant is told at once. A low limit is told once until it resets or recovers. There are two ways, and each has its own settings under **Settings**: whether it is on, which events it tells about, and whether it shows the task's title. A change to one never changes the other.

| | Pop-ups on this computer | Chat apps |
| --- | --- | --- |
| Good for | Working in another window | Being away from the computer |
| Setup | One switch. On a Mac, allow Script Editor once | The user's assistant writes a small script |
| Where the text goes | It stays on the computer | To the service |

## Pop-ups on this computer

They are off until the user turns them on, on the page or with your help:

```
python hub.py popup on
python hub.py popup test
```

- They use the system's own notifications. Nothing is installed.
- There is no pop-up about a task while the user looks at the hub. Low usage is always shown.
- A pop-up stays in the notification centre. On Windows, a click opens the task until this run of the hub ends. If its window is closed, the hub waits two minutes after a pop-up before it closes, so that a click still works.
- On a locked screen, Windows may hide the text, depending on its settings. With Do Not Disturb, pop-ups go to the notification centre without appearing.
- Windows only shows pop-ups from programs it knows. So the hub adds an entry with its name and icon for this user, under `HKEY_CURRENT_USER\Software\Classes\AppUserModelId\AICollaborator.Hub`. This needs no administrator rights and nothing from the user. You can delete the entry when you remove the hub.
- macOS uses `osascript` and Linux uses `notify-send`. Neither has been tested yet, and a click does nothing there. On Linux the task's title is never shown, because other accounts on the computer could read it.
- If one doesn't appear, see [AGENTS.md](../AGENTS.md#if-a-pop-up-doesnt-appear). The page shows the main point under the switch.

The page saves the choices in `local/settings.json` as `popup`, `popup_events` and `popup_title`.

## Chat apps

No service is connected out of the box, so the user's assistant writes a small script for the app they use.

`local/notify.json`:

```json
{
  "channels": [
    {
      "name": "slack",
      "command": ["{python}", "{local}/notifiers/slack.py"],
      "env": ["SLACK_WEBHOOK_URL"],
      "events": ["done", "needs_you", "failed", "quota_low"]
    }
  ]
}
```

For each event the hub runs the command once and passes JSON on standard input:

```json
{"event": "done", "title": "AI Collaborator", "text": "Codex finished a task", "url": "http://127.0.0.1:8765/#0123456789ab"}
```

- Webhook addresses and tokens belong in `local/.env`, typed by the user. `env` names the ones this script gets as environment variables. It gets no other key of the hub.
- Exit code 0 means sent. Otherwise print a short reason to standard error, without the address or token.
- The text is in the computer's language if the hub has it, otherwise in English. `"language": "ko"` in `local/settings.json` sets it (`auto`, `en`, `zh`, `ko` or `ja`). The page has its own menu.
- The page changes `enabled`, `events` and `include_title` for the user and leaves the rest of the entry alone.
- Give every channel its own name. The page can't change two with the same one.
- There is no retry, so a message can't arrive twice. If the last one failed, the page shows the reason under the switch.
- The text never contains the task or the answer. Add `"include_title": true` to a channel to include the task's title, at first its first 70 characters. That text then goes to the service, so ask the user.
- The link shows the task only in a browser where this run of the hub is already open. Otherwise the page says how to open the hub.

[examples/notify_webhook.py](../examples/notify_webhook.py) works for Slack as it is. For most other services, copy it and change `ADDRESS` and `body()`.

### Setting one up

1. Ask the user which app, and check the official page below. Services change.
2. Tell the user what to create and which line to add to `local/.env`. Don't ask them to paste it in chat.
3. Write the script in `local/notifiers/` and the entry in `local/notify.json`, with the variable's name in `env`.
4. Ask before testing, then run `python hub.py notify-test <name>`. Ask whether the message really arrived. Some services answer "ok" for messages they drop.

## Which apps are easy

Checked on December 22, 2026.

### Easy: one address, free to start

| App | What the user creates | What to send | Watch out for |
| --- | --- | --- | --- |
| [Slack](https://docs.slack.dev/messaging/sending-messages-using-incoming-webhooks/) | A Slack app with an incoming webhook | `{"text": "..."}` | One webhook posts to one channel. A workspace admin may have to approve the app |
| [Discord](https://docs.discord.com/developers/resources/webhook) | A webhook in the channel's settings | `{"content": "...", "allowed_mentions": {"parse": []}}` | 2,000 characters at most |
| [Telegram](https://core.telegram.org/bots/api#sendmessage) | A bot from @BotFather | `chat_id` and `text` to `/bot<token>/sendMessage` | The user must write to the bot first. The token is part of the address, so never print the address |
| [WeChat Work 企业微信](https://developer.work.weixin.qq.com/document/path/99110) | A message push (formerly group robot) in a group chat | `{"msgtype": "text", "text": {"content": "..."}}` | 20 messages a minute. Check `errcode` in the answer |
| [Feishu 飞书](https://open.feishu.cn/document/client-docs/bot-v3/add-custom-bot) / [Lark](https://open.larksuite.com/document/client-docs/bot-v3/add-custom-bot) | A custom bot in a group chat | `{"msg_type": "text", "content": {"text": "..."}}` | If the user sets a keyword, it must appear in the text. `AI Collaborator` works if you add it. Check `code` in the answer |
| [DingTalk 钉钉](https://open.dingtalk.com/document/orgapp/custom-robots-send-group-messages) | A custom robot in a group chat | `{"msgtype": "text", "text": {"content": "..."}}` | It needs a keyword, a signature or an IP list. Check `errcode` in the answer |
| [ntfy](https://docs.ntfy.sh/publish/) | Nothing. Pick a topic name and install the app | The text as the request body to `https://ntfy.sh/<topic>` | Anyone who knows the topic can read it. Use a long random name |

### Works, with more setup

| App | What it takes |
| --- | --- |
| [Microsoft Teams](https://learn.microsoft.com/en-us/microsoftteams/platform/webhooks-and-connectors/how-to/add-incoming-webhook) | A webhook made in the Workflows app, which takes an Adaptive Card. The old connector webhooks were retired in May 2026, so ignore older guides |
| [Pushover](https://pushover.net/api) | An account, the app and an application token. Send `token`, `user` and `message` |
| Email | Python's `smtplib` and an app password from the mail provider. Some providers no longer allow app passwords |

### Difficult

**WhatsApp.** There is an [official API](https://developers.facebook.com/documentation/business-messaging/whatsapp/pricing), but it is for businesses. It needs a Meta business account and a phone number for it. Free text can only be sent within 24 hours after the user's last message. Outside that window, only an approved template can be sent, and Meta charges for each one. If the user only wants a notice on their phone, suggest ntfy or Telegram. Don't use tools that automate WhatsApp Web. They can get the account blocked.

**Personal WeChat 个人微信.** We found no official webhook for sending notices to a personal account.
- WeChat Work is the simplest official choice.
- [ServerChan Server酱](https://sct.ftqq.com/) is a third-party service that delivers to WeChat. The text passes through its servers, so the user has to accept that. Check its current price and limits.
- WeChat's ClawBot can talk to an AI from a personal account. Community reports say it can only write within about 24 hours of the user's last message, so it isn't reliable for notices. We didn't find an official page that confirms the limits.
- Don't use tools that take over a personal WeChat login. They can get the account blocked.

## Replies

Notices go one way. To take tasks from a chat app, a bot would have to receive messages, check who sent them and call the hub's [local API](BUILD.md#the-local-api). Anyone who gets past that check can use the user's assistants, so don't build it unless the user asks. Never open the hub's port to the internet.
