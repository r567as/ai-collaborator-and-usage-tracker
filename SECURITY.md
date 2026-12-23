# Security

AI Collaborator and Usage Tracker ("the hub") starts programs that can read your files and, if you allow it, change them.

## What the hub does

- Listens on `127.0.0.1` only and refuses requests from other websites.
- Makes a new key at each start. Only the hub's own window and commands run under your account get it, so other accounts on the computer can't use your hub. Keep the hub in your own user folder: on Windows, other accounts may be able to read folders outside it.
- Starts programs directly, without a shell, so text in a task can't run as a command.
- Checks the project folder before it starts a local program. On Windows it also checks the account Codex uses for its sandbox, if it recognizes the command and that account. It only reads permissions and never changes them. If it finds a problem, it lists the folders, and you can cancel or continue once. Continuing may use your quota even if the program can't get into the project. A missing inheritance flag alone doesn't prove that access is denied. Permissions on single files, limits while a program runs and changes after the check can still cause failures.
- Keeps assistants read-only until you pick one that passed the file change test, a way of working that allows edits and a project or task folder. That assistant may then change files and run commands, and its own safety review decides about risky steps. Resuming an editing task and assigning fixes need a new yes from you. An assistant may ask to change files while it works. Only the **Can edit** button on its card or the setting next to the folder allows it. In Assign, Do + review, Parallel and Custom, that leave stays for the conversation. A reviewer, or an assistant that compares, discusses, summarizes or answers a quote, gets it for itself and the current message only. Assistants that work at the same time change copies. A typed answer never widens access. The hub refuses whole drives, your home folder and its own private folder.
- Gives each worker a copy of the project when several change files at the same time. `.env` files are left out of the copies, and nothing reaches your project until you pick the changes. If the reviewer is an API, the changes are sent to it as text.
- Lets nobody else work in a folder while one task may change files in it. When a task ends, programs it left running are ended too.
- Gives each program only the keys named for it. The keys the hub uses are left out of everything else it starts.
- Keeps connections, keys, tasks and usage in `local/`, which Git ignores. When the hub recognizes a key, it hides it in error messages, in notes and in earlier answers it passes on. It also looks for keys it recognizes in the prompts it sends. Files on disk stay as they are, so keep secrets out of tasks and attachments.
- Calls the providers, readers and notification channels you configure. Assistants can go online by default, including during read-only tasks. Queries and URLs may reach search services and websites. The hub has no list of allowed websites and doesn't ask before each search. See [web access](docs/CONNECT.md#web-access).
- Accepts uploads, file downloads, ZIP archives and requests to show a file only from its own address and with the key of this run. The page asks for a task's saved file by id, and a path in an answer never gives access by itself. Links, hard links, private environment files and unsafe paths are left out of snapshots. For generated images the hub uses the program's session folder. If there is no session record, it can recover a linked image from the folder where that member normally saves images. Before it saves a copy, it checks the session folder name, the reply time, the image signature and the path. Downloads always come from the saved copy.
- Displays replies as text. Web links open only when you click them, and the page shows the site they lead to. The page decodes PNG, JPEG, GIF and WebP images on a canvas. Small text files open as plain text. HTML and SVG can be downloaded but cannot run in the page.
- Runs a project test only after confirmation. Choose an existing, unchanged Python or JavaScript file by relative path. The test runs in a copy **with your account's permissions**. Review the script and all code it can import. The script can change other files and use the network.

## What it can't do

- **It is not a sandbox.** Read-only mode, folder limits and the review of risky commands come from each assistant's own options. A command that an assistant runs can reach whatever your account can reach, unless the assistant has its own sandbox. The check looks for one obvious failure, a file written in read-only mode. It doesn't prove there is no other way.
- **A read-only assistant can still read.** It may open other files your account can open and send them to its provider.
- **Files and web pages can contain instructions aimed at an AI.** The hub tells assistants to ignore them, but that isn't a guarantee.
- **Any program running under your account can use the hub's API,** just as it could start your AI tools itself. It can read the key in `local/run.json`.
- **`local/` isn't encrypted.** It includes uploaded files, saved results, transcripts and interrupted project copies. Unsent drafts and display settings use browser storage. The draft filter skips common credential patterns and attachments. It cannot detect every secret.
- **Visibility depends on the task.** Programs receive a transcript path. Comparison follow-ups omit other proposals. Anonymous discussions omit notes and use aliases, but writing style, file contents and tools can reveal identities. These rules govern what the hub sends. They cannot isolate programs that run under the same operating system account.
- **Deleting for good covers what the hub stored.** It removes the task, its notes and its files from `local/`, and rewrites the database file so that no text is left in unused parts. The window's own browser history is cleared the next time the hub opens it. Claude Code, Codex, Antigravity and API providers may keep their own records of a conversation, and the hub doesn't touch those.
- **Restoring a task doesn't undo edits.** Trash keeps the task, notes, file copies and attachments. Projects can change while a task runs. The hub rechecks selected paths before writing, but another process could swap a file or directory between checks. Use Git or a copy of your project before you let an assistant change files.
- **Never put the hub on the internet or a shared network.** The key is not meant for that.

## Reporting a problem

Please use GitHub's private vulnerability reporting on this repository instead of a public issue.
