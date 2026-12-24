# The shared browser

A browser for the assistants, separate from the user's own. The user signs in to the sites the assistants need, and the browser keeps those sign-ins. It is for pages that an assistant's own web tools can't open. It is off until the user turns it on.

## Set it up

It needs Edge, Chrome or another Chromium browser, Node.js 20 or newer, and Playwright MCP in `local/browser`. This shows what is missing and changes nothing:

```
python hub.py browser
```

1. Tell the user what is missing. If they agree, run the command shown as `install`. It downloads about 20 MB from npm into `local/browser` and nothing else. If Node.js is missing, let the user get it from [nodejs.org](https://nodejs.org) or agree to your way of installing it.
2. Explain the risk below. If the user still wants it, they turn it on under **Settings → Shared browser**, or you run `python hub.py browser on` after their yes.
3. The user chooses **Open to sign in**, signs in and closes the window. Never enter a password or code for them. They can also skip this, because an assistant asks when it needs a sign-in.

The version is fixed in `core/browsing.py`, because the hub was tested with that one.

## Who gets it

Two things give it to an assistant, and both are up to the user:

- The **Shared browser** button next to the folder. It counts for the next message only, and for everyone who works on it.
- **Allow** on a request from the assistant. It counts for that assistant and that message. A typed answer never gives it.

It works in Assign, Do + review, Discuss without anonymous mode, and Custom. Compare and Parallel don't offer it, because several assistants work at once there and there is only one browser. Claude Code, Codex and Antigravity can use it, and so can an API with [Codex tools](CONNECT.md#codex-tools-for-an-api).

One assistant uses it at a time and the others wait. It works without a window. When a page needs a sign-in, the assistant asks, and the button on that question opens a window at the page. The hub closes that window after the answer, or when the user stops the task. A window opened in the settings is never closed by the hub. Screenshots the assistant picks are saved with the task.

## The risk

**On a site where the user is signed in, an assistant can do what the user can do there.** The hub tells it to ask before it posts, buys, deletes or changes a setting. Nothing enforces that, and a page may contain text that tries to steer the assistant. So the user should sign in only where that is acceptable, and not to a bank, their main mailbox or a password manager.

The hub does enforce a few things. `core/browser_server.py` stands between the assistant and Playwright MCP. It passes on only the tools for looking at pages and using them, and an assistant can only open `http` and `https` addresses. Where a link or a redirect leads after that is up to the browser. Running code, reading network requests and uploading files are left out. Pages on this computer and in the local network can be opened.

The sign-ins are in `local/browser/profile`. An assistant that may run commands could reach that folder, like any other file of the user's account. **Clear all sign-ins** deletes the whole folder, also with bookmarks, history and settings of that browser. Sites may still list the session until the user signs out there.

For Antigravity the hub normally forbids all MCP servers in read-only work. During a step with the browser it has to lift that, so other servers that the user's own Antigravity settings already allow can be used in that step too.

## If something fails

| What you see | What to do |
| --- | --- |
| The window of the shared browser is still open | Close it, then go on |
| A site signs the user out again | Some sites do this in an automated browser. Leave that site out |
| The button next to the folder is missing | The feature is off, or the assistant or the way of working can't use it |
| An assistant says it has no such tools | Its own settings or your organization may block MCP servers |
