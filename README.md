# AI Collaborator and Usage Tracker

[English](#english) · [简体中文](#简体中文) · [한국어](#한국어) · [日本語](#日本語)

![AI Collaborator and Usage Tracker: your AI assistants, working as a team](docs/images/hero.png)

<sub>The answers and numbers in the pictures are made up.</sub>

## English

**Give tasks to the AI assistants you already use, have them check each other's work, and see how much usage each one has left where the provider allows it. All of this happens in one window on your computer.**

For example, Claude Code writes the code and Codex reviews it. If one of them runs out of usage, the other can carry on.

The hub runs on your computer and needs no separate account. Your AI helps you set it up. When you use an online model, your request still goes to its provider and counts against your own plan or API credit.

### Quick start

The AI assistant you normally use does most of the setup. You download the folder, answer a few questions, and take care of sign-ins and keys.

You need Python 3.10 or newer and an AI assistant that can work in a folder on your computer, such as Claude Code, Codex or Antigravity. A chat website isn't enough, because it can't run programs on your computer. There are no other packages to install.

1. **Download the hub.** On its GitHub page, click **Code → Download ZIP**. Unzip it in your own user folder, but not in one that syncs to the cloud, because your keys will be stored there.
2. **Open your AI assistant in that folder,** the one with `AGENTS.md` in it. In a desktop app, choose it as the project folder. In a terminal, go to the folder and start `claude` or `codex`.
3. **Send it this message:**

   ```text
   Read AGENTS.md and set up AI Collaborator and Usage Tracker with me.
   Ask before you send any test message.
   ```

4. **Answer its questions.** It asks which assistants to connect, which of them may change files, whose usage you want to see, and what they should all know in every task.
5. **Do what only you can do.** If a tool isn't signed in, sign in. If you connect an API, paste the key into the file your assistant names, not into the chat. Then say yes to the test messages, which use a little of your plan or credit.

The hub unlocks when one assistant passes its test. You need two for them to work together, and you can add more later the same way.

**To open it after that,** double-click `start.bat` on Windows, or run `python hub.py` in the folder. It gets its own window, using the Edge or Chrome you already have. If you started it with `start.bat`, closing the window closes the hub. Without Edge or Chrome it opens in your browser, and `python hub.py stop` closes it.

### What it helps you do

You don't have to copy text from one AI to another:

- **Do and check.** One assistant does a step, and another checks it before the next one starts.
- **Compare or split the work.** Several can answer the same question, or build different parts at the same time.
- **Watch the usage.** If someone is running low, you are told before you send and can pick another. This works where the provider lets usage be read.
- **Hand over.** When a plan runs out, another assistant continues from three short notes, so you don't have to start again.

### Six ways to work

- **Assign:** one assistant, one task.
- **Do + review:** one does the work and another checks it, step by step.
- **Compare:** several answer the same question separately.
- **Discuss:** they take turns and respond to each other.
- **Parallel:** up to three work at the same time, and a fourth checks the plan and the result.
- **Custom:** build your own order of up to ten steps, each with its assistant, model and task, and save it.

#### Do + review

![Codex sends the first step back because refunds were added instead of taken off. Claude fixes it, the step passes and the second one begins](docs/images/review.png)

Write down the plan, pick who does it and who reviews it, and send it once. The first assistant splits the task into steps and does one. The second checks it before the next begins.

The limit is five rounds unless you change it, and you can set anything up to 100. A small task takes one. Each round gets one fix, and small problems that are still open move to the next round. The last step gets two fixes, and a serious problem three. If something is still wrong after that, you get a short report and decide. Both the limit and **Step by step** are under **Review settings**. With **Step by step** off, the whole task is reviewed at once.

#### Compare and discuss

![Three assistants answer the same question side by side](docs/images/compare.png)

In **Compare**, several answer the same question without seeing each other. Continue with one, drop one, have them review each other, or pick the passages you want and combine them in a new task.

In **Discuss**, they take turns and respond to each other. Drag the names above the message box to change who speaks when. One can write the conclusion. You can hide who is who and let them stop early when they agree.

#### Parallel

![A new file from Codex with the buttons Turn down, Ask for changes and Approve](docs/images/parallel.png)

One assistant checks the plan first. Up to three others then work at the same time, each on their own copy of your project, and the first one reviews everything together.

Your project stays as it is until you approve. Take all changes at once, or go file by file and approve, turn down or ask for changes. Edits that don't conflict are merged for you, and you choose between the ones that do.

**Step by step** works here too, with the same limit on rounds.

### Usage and warnings

![What is left of each plan, when it resets and whether it will last](docs/images/usage.png)

Where the provider allows it, the usage page shows what is left on each plan or balance, how much you used today or in any period, and whether it will last until the reset. If an assistant is running low, you are told before you send and can pick another. It keeps a separate history for each account. If the numbers can't be read, the hub says so and doesn't guess. It asks you about unusual changes before it counts them.

### How another assistant takes over

![Key facts, handoff card and memory of an example task](docs/images/notes.png)

Every message starts fresh, so any assistant can answer the next one. Three short notes tell it what it needs:

- **Key facts:** what stays true in this task, such as the goal and your decisions. The assistants keep them up to date.
- **Handoff card:** where things stand now. The assistant doing the work rewrites it after its answer.
- **Memory:** what you want in every task. During setup your assistant asks what belongs in it and saves a short version. After that only you change it, whenever you like.

Sending the whole conversation again would use more of your plan after every answer. The notes have a size limit, and when one plan runs out, another assistant can go on from the same card. The hub adds the last answer and any messages newer than the card. An assistant that runs as a local program can also look up earlier messages in the transcript it is allowed to see. A summary can still miss something, so check the key facts when a detail matters. You can edit all three and bring back older versions.

### File access and privacy

![Codex explains which files it wants to rename and waits for Keep read-only or Can edit](docs/images/permission.png)

**What leaves your computer.** Online models receive your task, the notes and any files they read, as they do when you use those tools directly. Assistants can also search the web. Your connections, keys, tasks and usage history are kept in the hub's `local` folder, which Git ignores. We don't run a server.

**Who may change files.**

- Assistants are read-only until you pick a folder and allow changes. Only one that passed a separate test in a throwaway folder can get that far.
- If a read-only task turns out to need changes, the assistant asks and says what it wants to do. Nothing changes until you click **Can edit**.
- The hub answers only on your own computer and refuses requests from other websites. Each program gets only the keys named for it.

**How far that protects you.** The hub is not a sandbox. Read-only mode and folder limits come from each AI tool, so how well they hold depends on the tool. The hub tests whether an assistant can write a file in read-only mode, but passing that test doesn't prove it's safe. Unless a tool has its own sandbox, the commands it runs can reach whatever your account can. Read [SECURITY.md](SECURITY.md) before you let one change files.

### More features and details

- **Models:** set each assistant's usual model and effort level under **Models and usage**, with **Defaults** on its card. That is saved for new tasks. What you choose below the message box counts for that task only. In Compare or Discuss, click the assistant's name above the box first. The × removes it. The hub reads the model lists when you first open it each day and tells you if something changed.
- **Live text:** you see the answer while Claude Code, Codex or Antigravity is writing it. Other programs and normal APIs show it when it is finished.
- **Follow-ups** go into the queue above the input box while a turn is running. Press Enter to queue. **Steer** moves a message to the front for the next turn. Use **… → Interrupt and send now** to stop the current turn first. The stop button pauses pending messages.
- **A new topic in an old task:** in Assign and Do + review, the assistant first compares your message with the conversation. If it is clearly about something else, it stops and you choose: send it in a new task, move it to another one, or send it here anyway. The notes of the old task stay as they were. The check is part of the normal call, but if the assistant stops, sending the message is a second one.
- **Long work:** there is no short time limit. After two hours the assistant is asked for a stage report and decides itself whether to go on in a new round. You get no alert for that. If no report comes within another half hour, the step stops and you are told. In step-by-step work the step is handed in for review instead. After 12 hours of work the hub has it saved and asks you whether to go on. Every round uses your plan or credit.
- **Errors and repeats:** in step-by-step work, a step that fails is tried again up to three times. If an assistant does the same thing ten times in a row with the same result, that step pauses. You decide whether to go on, use someone else or stop.
- **Notifications:** turn on pop-ups on your computer under **Settings**. For your phone, your assistant can connect Slack, Discord, Telegram, WeChat Work and others. Both have their own settings: which events they tell you about, and whether they show the task's title. [What is easy and what isn't](docs/NOTIFICATIONS.md)
- **Shared browser:** for sites that need a sign-in, you can turn on a separate browser under **Settings** and sign in there. An assistant gets it for one message at a time, and only with your yes. On those sites it can act as you, so [read this first](docs/BROWSER.md)

#### Files and follow-ups

Each turn keeps its layout when you change modes. The settings button beside a completed answer lets you annotate a passage, reply, ask for a review, branch or download the answer.

Choose a project with the folder button or type its full path. For a one-off assignment you can allow work in the task's own folder.

Attach up to six files (200 MB each) by choosing, dropping or pasting. If you have more or larger ones, put them in the project folder and name them in the task. Local programs look for them there. Sending authorizes local programs to read the attached files, including images, even in read-only mode. Standard APIs receive up to 100,000 characters of text and a list of files they couldn't read.

Open a picture in the reply, download a saved version or get the ZIP. A deleted task stays in Recently deleted for 10 days. After that, or when you choose **Delete for good**, it is removed with its files. Your project folder isn't touched.

In Compare, each assistant sees only its own past answers. A dropped proposal can be restored. You can also quote an answer or ask someone else to review it.

If an assistant asks a question, pick one of its options on the card or write your own answer. If several ask at once, their cards stand side by side and you can answer in any order. The question and your answer stay in the conversation as one line that opens. After ten minutes without an answer the task pauses. The assistant saves its work before it asks, so nothing is lost.

Assistants can ask for leave to change files in every way of working. In Compare they change copies of the project, as in Parallel, and you pick what goes in. In Assign and Do + review, you can switch access next to the folder while the task runs. The change applies from the next step. Resume from an unfinished step and confirm file access again.

Test scripts run with your computer account's permissions, so run only the ones you trust.

#### Optional: let an API model use tools

You don't need Codex to use the hub. If you want a model you reach through an API to work with your files, the Codex program can give it tools, provided the API is compatible. In **Models and usage → Defaults**, click **Test Codex tools**. Once it passes, you can choose **Coding API**. Each tool call may cost extra. [Setup and switching back](docs/CONNECT.md#codex-tools-for-an-api)

#### Why it is locked at first

A tool can be in the settings and still not work, so the hub tests each assistant first. It asks for two random codes joined together, which a script that only repeats the question can't answer. The same test looks for a read-only mode that can still write. If a connection changes, it has to pass again.

#### Make it yours

It is a small core of plain Python and JavaScript. Add assistants, ways of working or your own page. [Building on it](docs/BUILD.md)

### What has been tested, and known limits

- Each call uses your own plan or key. The step count by the send button is an estimate. Questions and retries can add calls.
- Tested on Windows 11 with Python 3.12, with Claude Code, Codex, Antigravity and the DeepSeek API. Other APIs follow their documentation but haven't been tried yet. It is written to run on macOS and Linux too, but that hasn't been tested yet.
- Version 0.1.2 is an early test version. Expect some bugs. It is a personal project. Issues are welcome, but answers may take a while.
- The page speaks English, Simplified Chinese, Korean and Japanese. It follows your computer's language and uses English for any other. You can change it at the top right.
- It isn't affiliated with any AI provider. Product names belong to their owners.

## 简体中文

**在一个本机窗口里，让你已经在用的 AI 分工做事、互相检查，还能看到各自剩多少额度（服务商允许读取时）。**

比如，让 Claude Code 写代码，让 Codex 检查。一个的额度用完了，另一个可以接着做。

协作台在你的电脑上运行，不用另外注册账号，你的 AI 会协助你完成配置。使用在线模型时，请求内容仍会发给对应的服务商，用的是你自己的套餐额度或 API 余额。

### 快速开始

配置的大部分步骤由你平时用的 AI 来做。你要做的是下载、回答几个问题，还有登录和填密钥。

先准备好 Python 3.10 或更新版本，以及一个能在电脑文件夹里工作的 AI，比如 Claude Code、Codex 或 Antigravity。只有网页聊天版不行，它没法在你的电脑上运行程序。除此之外不用安装别的包。

1. **下载协作台。** 在 GitHub 页面点 **Code → Download ZIP**，解压到你自己的用户文件夹里，不要放在会同步到网盘的地方，因为密钥也会存在里面。
2. **在这个文件夹里打开你的 AI。** 要选里面有 `AGENTS.md` 的那一层。桌面版就把它选为项目文件夹，命令行就先进入这个文件夹，再运行 `claude` 或 `codex`。
3. **把这句话发给它：**

   ```text
   阅读 AGENTS.md，和我一起把协作台接好。
   发测试消息前先问我。
   ```

4. **回答它的问题。** 它会问你要接哪些 AI、哪些可以改文件、想看谁的额度，以及每个会话都要让它们知道什么。
5. **做只有你能做的事。** 工具还没登录，就自己登录。要接 API，就把密钥填进它告诉你的文件，不要发在聊天里。最后同意发送测试消息，这会用掉一点额度或余额。

有一个成员通过测试，协作台就解锁。想让它们互相配合，至少要接两个，其他的以后可以照样再加。

**以后打开**，Windows 上双击 `start.bat`，或者在这个文件夹里运行 `python hub.py`。协作台有自己的窗口，用的是你电脑上已有的 Edge 或 Chrome。用 `start.bat` 打开的，关掉窗口就退出。没有这两个浏览器时，会用默认浏览器打开，要退出就运行 `python hub.py stop`。

### 它能帮你做什么

你不用在几个 AI 之间来回复制：

- **边做边查**：一个成员做完一步，另一个检查过了，才开始下一步。
- **对比或分工**：几个成员可以各答一份，也可以同时做不同的部分。
- **看着额度**：谁的额度不多了，发送前会提醒你，可以当场换人。前提是服务商允许读取。
- **换人接手**：一个成员的额度用完后，另一个看三份短笔记就能接着做，不用从头再来。

### 六种协作方式

- **指定一人**：把一个任务交给一个成员。
- **执行＋复核**：一人执行，另一人检查。默认逐步验收，做一步查一步，小任务一轮就能做完。轮次上限默认是 5，最多可以调到 100。每轮只退回一次，没改完的小问题留到下一轮。最后一步可以改两次，严重问题可以改三次，还没改好就给你一份简短报告，由你决定。在“复核设置”里可以改上限，也可以关掉“逐步验收”，等整个任务做完再一起复核。
- **对比**：几个成员互不影响，各答一份，并排看。
- **讨论**：轮流发言、互相回应，拖动输入框上方的名字可以调整顺序，可以指定一人写结论。
- **并行编程**：一人先预审方案，最多三人同时动手，各改各的项目副本，最后由预审的人统一验收。改动可以一次全部批准，也可以逐个文件批准、打回或要求修改。批准的才会放进项目。想分几轮做，就打开“逐步验收”，轮次上限和上面一样。
- **自定义**：自己排流程，最多十步，每步指定成员、型号和任务，可以存下来反复用。

### 额度追踪与预警

服务商允许读取时，额度页会显示还剩多少、今天或任意时间段用了多少、什么时候重置、能不能撑到重置。读不到的，协作台会直接说明，不会估一个数字。成员额度不多时，发送前会提醒你，可以当场换人。

额度页可以把不同套餐放在一起看，余额按币种分开。遇到大幅变化，协作台会先问你原因。切换账号后，两边的记录分别保存。

### 换人接手时能看到什么

每次发送时，协作台都会新开一次请求。接手的成员可以通过最近的消息和三份笔记了解进度。

- **长期信息（本会话）**：在这个会话里一直有效的内容，比如目标和你做过的决定，由成员更新。
- **交接卡（进度交接）**：记录上次做到哪一步、接下来做什么。执行成员会更新这张卡。用本机程序接入的成员还可以查阅它有权看到的对话记录。
- **长期记忆（跨会话）**：每个会话都适用的要求。设置时，你的 AI 会问你要写什么，精简后存进去。之后只有你能改，随时都可以。

如果每次都重发整段对话，聊得越久越耗额度。笔记有字数上限，而且一个成员的额度用完后，另一个看同一张交接卡就能接着做。除了笔记，协作台还会附上最新一条回答，以及交接卡还没覆盖到的消息。总结难免有遗漏，重要的细节请看一眼长期信息里有没有。三份笔记你都可以改，也能恢复旧版本。

### 文件权限与隐私

**哪些内容会离开你的电脑。** 在线模型会收到你的任务、三份笔记和它读取的文件，和你直接用那些工具时一样。成员也可以上网搜索。连接设置、密钥、会话和额度记录存在协作台的 `local` 文件夹里，Git 会忽略它。我们没有服务器。

**谁能改文件。**

- 成员默认只能读文件。通过另一项测试的成员，在你指定文件夹并选“允许修改”后，才可以在里面改文件、运行命令。
- 只读的任务要是需要改文件，成员会先申请，并说明想做什么。你点了“允许修改”才会改。
- 协作台只在本机响应，会拒绝其他网站发来的请求。每个程序只拿得到指定给它的密钥。

**这能保护到什么程度。** 协作台不是安全沙箱。只读和文件夹限制靠的是各个 AI 工具自己，实际能不能拦住要看那个工具。协作台会测试成员在只读状态下能不能写文件，但通过测试不等于绝对安全。如果工具自己没有沙箱，它运行的命令能碰到你的账号能碰到的所有东西。允许改文件前，请先看 [SECURITY.md](SECURITY.md)。

### 更多功能与使用细节

- **插话**：运行中按 Enter 或点发送，消息会排在输入框上方。本轮正常完成后按顺序发送。点“引导”让这条消息排在下一轮，点“… → 打断并立即发送”则先停止当前回复。垃圾桶可取消排队，方形停止键会暂停队列。
- **发错会话**：在指定一人和执行＋复核里，成员会先看你的消息和当前对话是不是一回事。明显是另一件事时，它会停下来让你选：新开会话、带去别的会话，或者仍在这里发送。原会话的交接卡和长期信息不会变。判断和回答是同一次调用，不过停下以后再发送，就要多用一次。
- **型号和强度**：在**模型与用量**的**默认设置**里，给每个成员设好型号和思考强度，新会话都会沿用。输入框下面选的只对当前会话有效。对比和讨论时，先点输入框上方的成员名，再在下面选。型号列表从你的客户端和 API 读取，每天第一次打开时自动更新，有变化会弹窗告诉你。
- **边写边显示**：Claude Code、Codex 和 Antigravity 写到哪，页面就显示到哪。其他程序和普通接口写完才显示。
- **长任务**：没有很短的时间限制。做满两小时，协作台会让成员写一份阶段汇报，要不要再开一轮由成员自己决定，不会提醒你。再过半小时还没交，这一步就停下并通知你。逐步验收则是先存好、交去复核。累计做满 12 小时，会先存好进度，再问你要不要继续。每一轮都会用掉额度或余额。
- **出错重试**：逐步验收时，某一步出错会自动重试，最多三次。
- **重复时暂停**：成员连续十次做同一件事、结果也一样，这一步就会暂停，由你决定继续、换人还是停下。
- **通知**：在**连接与设置**里可以打开电脑弹窗。想在手机上收到，你的 AI 可以接 Slack、Discord、Telegram、企业微信、飞书、钉钉等。两种通知分开设置，各选要提醒的情况和是否显示任务标题。[哪些好接，哪些不好接](docs/NOTIFICATIONS.md)
- **专用浏览器**：有些网站要登录才能看，可以在**连接与设置**里打开一个单独的浏览器，由你登录。成员每次只在你同意的那条消息里能用。它在这些网站上能以你的身份操作，[打开前先看说明](docs/BROWSER.md)

#### 附件、成品和续聊

点文件夹按钮选项目，也可以直接填路径。临时任务可以让成员在会话自己的文件夹里工作。

每次最多附 6 个文件，每个不超过 200 MB。可以点选、拖放或粘贴截图。更多或更大的文件放进项目文件夹，在任务里写上文件名，本机程序会自己去找。本机程序拿到文件路径，普通 API 最多收到 10 万字文本，读不了的文件会注明原因。

点回复里的图片可以放大，成品可单独下载或打包。删除的会话在“最近删除”里保留 10 天，期间可以恢复。到期或点“彻底删除”后，会话和保存的文件一起删掉，项目文件夹不会动。

对比时，每位成员只收到自己的旧回答。你可以放弃或恢复方案，选一份另开会话，让成员互审，或挑几段合成一版。想细问某句话，选中它加批注，或点回复上的“复核”请另一位成员检查。讨论可以匿名，也可以允许成员提前结束。

成员提问时，在答题卡上选一个选项，或者自己写回答。几位成员同时提问时，答题卡会并排显示，先答哪个都行。答完后，问题和回答会在对话里留成一行，点开可以看细节。成员提问前会先存好进度，等了 10 分钟还没收到回答，任务会暂停。

每种协作方式里，成员都可以申请改文件。对比和并行编程改的是各自的副本，由你挑选哪些放进项目。在指定一人和执行＋复核中，任务进行时可以在文件夹旁边切换权限，从下一步开始生效。

失败或中断后可以从未完成的步骤继续，改文件要重新确认。没有冲突的改动会自动合并，有冲突的地方由你逐段选。验收脚本会用你的电脑账号权限运行，只选你信任的脚本。

#### 可选：让 API 模型使用工具

不装 Codex 也能用协作台。如果你想让通过 API 接入的模型处理文件，可以借助本机的 Codex 程序，前提是它支持 Responses API 和工具调用，比如 DeepSeek。先在**模型与用量 → 默认设置 → 验证编程 API** 中测试，通过后选“编程 API”，随时可以切回“普通 API”。工具调用可能产生多次费用。[接入步骤](docs/CONNECT.md#codex-tools-for-an-api)

#### 为什么一开始是锁着的

工具写进了设置也可能用不了，所以协作台会先测试每个成员：让它把两段随机码拼起来，只会照抄题目的脚本过不了。这个测试还会检查“只读”状态下是不是真的写不了文件。连接方式改过，就要重新测试。

#### 随意改

核心代码不多，只用 Python 和 JavaScript，不用安装别的包。可以加成员、加协作方式，也可以换成你自己的界面。[怎么改](docs/BUILD.md)

### 已测试环境与已知限制

- 每次调用都会用到你自己的套餐或密钥。发送按钮旁会显示预计步数，回答提问和重试可能增加调用次数。
- 已在 Windows 11 和 Python 3.12 上用 Claude Code、Codex、Antigravity 和 DeepSeek API 测试。其他 API 的接法是按官方文档写的，还没实测。代码也考虑了 macOS 和 Linux，同样还没实测。
- 界面支持英文、简体中文、韩文和日文，跟随电脑的语言，其他语言显示英文，也可以在右上角切换。
- 少数不常见的报错和详细文档目前只有英文。
- 0.1.2 是早期测试版，可能有 bug。这是个人项目，欢迎提问题，但回复可能会慢。
- 与任何 AI 服务商都没有关联，产品名称归各自所有者。

## 한국어

**이미 쓰고 있는 AI들에게 한 창에서 일을 나눠 맡기고, 서로 검토하게 하고, 서비스가 허용하면 남은 사용량도 확인할 수 있습니다.**

예를 들어 Claude Code가 코드를 쓰고 Codex가 검토합니다. 한쪽의 사용량이 떨어지면 다른 쪽이 이어서 할 수 있습니다.

AI Collaborator는 내 컴퓨터에서 실행되며 따로 계정을 만들 필요가 없습니다. 설정은 사용 중인 AI가 도와줍니다. 온라인 모델을 쓰면 요청 내용은 해당 서비스로 전송되고, 내 요금제나 API 잔액이 쓰입니다.

### 빠른 시작

설정은 대부분 평소 쓰는 AI가 합니다. 직접 할 일은 내려받기, 몇 가지 질문에 답하기, 로그인과 키 입력입니다.

Python 3.10 이상과, 컴퓨터의 폴더에서 작업할 수 있는 AI가 하나 필요합니다. Claude Code, Codex, Antigravity 같은 도구입니다. 웹 채팅만으로는 컴퓨터에서 프로그램을 실행할 수 없어 설정할 수 없습니다. 그 밖에 설치할 패키지는 없습니다.

1. **내려받기.** GitHub 페이지에서 **Code → Download ZIP**을 누르고, 내 사용자 폴더 안에 압축을 푸세요. 키가 저장되므로 클라우드와 동기화되는 폴더는 피하세요.
2. **그 폴더에서 AI를 여세요.** `AGENTS.md`가 들어 있는 폴더입니다. 데스크톱 앱에서는 프로젝트 폴더로 선택하고, 터미널에서는 그 폴더로 이동해 `claude`나 `codex`를 실행하세요.
3. **이 메시지를 보내세요.**

   ```text
   AGENTS.md를 읽고 나와 함께 AI Collaborator를 설정해 줘.
   테스트 메시지를 보내기 전에는 먼저 물어봐 줘.
   ```

4. **질문에 답하세요.** 어떤 AI를 연결할지, 누가 파일을 바꿔도 되는지, 누구의 사용량을 볼지, 모든 작업에서 알아야 할 내용이 무엇인지 묻습니다.
5. **직접 해야 하는 일을 하세요.** 로그인하지 않은 도구가 있으면 로그인하세요. API를 연결한다면 키는 채팅이 아니라 AI가 알려 주는 파일에 붙여 넣으세요. 그런 다음 테스트 메시지 전송을 허락하세요. 사용량이나 잔액이 조금 듭니다.

하나라도 테스트를 통과하면 잠금이 풀립니다. 함께 일하게 하려면 둘 이상이 필요하고, 나머지는 나중에 같은 방법으로 추가할 수 있습니다.

**다음부터 열 때는** Windows에서 `start.bat`을 더블클릭하거나, 폴더에서 `python hub.py`를 실행하세요. 이미 설치된 Edge나 Chrome을 이용해 자체 창으로 열립니다. `start.bat`으로 열었다면 창을 닫을 때 함께 종료됩니다. 둘 다 없으면 기본 브라우저에서 열리며, `python hub.py stop`으로 종료합니다.

### 이런 일을 도와줍니다

여러 AI 사이에서 내용을 복사해 옮길 필요가 없습니다.

- **하면서 확인:** 한 멤버가 한 단계를 마치면 다른 멤버가 확인한 뒤 다음 단계로 넘어갑니다.
- **비교하거나 나누기:** 여러 멤버가 같은 질문에 따로 답하거나, 서로 다른 부분을 동시에 작업합니다.
- **사용량 살피기:** 남은 양이 적은 멤버가 있으면 보내기 전에 알려 주고, 그 자리에서 바꿀 수 있습니다. 서비스가 읽기를 허용할 때 됩니다.
- **이어받기:** 한 멤버의 사용량이 소진되면 다른 멤버가 짧은 메모 세 개를 보고 이어서 합니다. 처음부터 다시 할 필요가 없습니다.

### 여섯 가지 작업 방식

- **한 명 지정:** 작업 하나를 멤버 한 명에게 맡깁니다.
- **실행 + 검토:** 한 명이 실행하고 다른 한 명이 확인합니다. 기본으로 한 단계씩 확인하며, 작은 작업은 한 라운드로 끝납니다. 라운드 한도는 기본 5회이고 100회까지 늘릴 수 있습니다. 라운드마다 한 번만 돌려보내고, 남은 작은 문제는 다음 라운드에서 고칩니다. 마지막 단계는 두 번, 심각한 문제는 세 번까지 고칩니다. 그래도 남으면 짧은 보고서를 받고 직접 결정합니다. **검토 설정**에서 한도를 바꾸거나 **단계별 확인**을 끌 수 있습니다. 끄면 작업 전체를 한 번에 검토합니다.
- **비교:** 여러 멤버가 같은 질문에 따로 답하고, 나란히 볼 수 있습니다.
- **토론:** 차례로 말하며 서로에게 답합니다. 한 명이 결론을 쓸 수도 있습니다.
- **병렬 작업:** 한 명이 계획을 먼저 점검하고, 최대 세 명이 각자 프로젝트 복사본에서 동시에 작업합니다. 끝나면 처음 점검한 멤버가 전체를 검토합니다. 변경은 한꺼번에 승인하거나 파일마다 승인, 반려, 수정 요청을 고를 수 있습니다. 승인한 파일만 프로젝트에 들어갑니다. 여기서도 **단계별 확인**을 켤 수 있고, 라운드 한도는 같습니다.
- **직접 구성:** 멤버, 모델, 할 일을 정한 단계를 최대 열 개까지 이어 붙이고 저장할 수 있습니다.

### 사용량 추적과 알림

서비스가 허용하면 남은 양, 오늘이나 원하는 기간에 쓴 양, 초기화 시각, 그때까지 충분한지를 보여 줍니다. 읽을 수 없으면 그렇다고 알려 주고 추측하지 않습니다. 남은 양이 적으면 보내기 전에 알려 주고, 그 자리에서 다른 멤버로 바꿀 수 있습니다.

사용량 화면에서는 요금제와 통화별 잔액을 비교합니다. 값이 크게 바뀌면 이유를 확인하고 계정별로 기록합니다.

### 다음 멤버에게 전달되는 내용

메시지마다 새로 시작하므로 다음 답변은 누구에게 맡겨도 됩니다. 멤버는 짧은 메모 세 개로 상황을 파악합니다.

- **핵심 정보:** 목표나 내린 결정처럼 이 작업에서 계속 유효한 내용입니다. 멤버가 갱신합니다.
- **인계 카드:** 지금 어디까지 했는지 적습니다. 작업을 맡은 멤버가 답변할 때마다 새로 씁니다. 로컬 프로그램은 자신에게 허용된 이전 대화도 찾아볼 수 있습니다.
- **기억:** 모든 작업에 적용할 내용입니다. 설정할 때 AI가 무엇을 적을지 묻고 짧게 정리해 저장합니다. 그 뒤로는 사용자만 고칠 수 있고, 언제든 바꿀 수 있습니다.

대화 전체를 매번 다시 보내면 길어질수록 사용량이 많이 듭니다. 메모에는 길이 제한이 있고, 한 멤버의 사용량이 소진되면 다른 멤버가 같은 카드를 보고 이어서 할 수 있습니다. 마지막 답변과 카드 이후의 메시지도 함께 보냅니다. 요약에서는 무언가 빠질 수 있으니 중요한 내용은 핵심 정보에 있는지 확인하세요. 세 메모 모두 고칠 수 있고 이전 버전으로 되돌릴 수도 있습니다.

### 파일 권한과 개인정보

**컴퓨터 밖으로 나가는 내용.** 온라인 모델은 작업 내용, 메모 세 개, 읽은 파일을 받습니다. 그 도구를 직접 쓸 때와 같습니다. 멤버가 웹을 검색할 수도 있습니다. 연결 정보, 키, 작업, 사용량 기록은 `local` 폴더에 저장되며 Git에서 제외됩니다. 저희가 운영하는 서버는 없습니다.

**파일을 바꿀 수 있는 멤버.**

- 멤버는 기본적으로 파일을 읽기만 합니다. 별도 테스트를 통과한 멤버는, 폴더를 정하고 허용하면 그 안에서 파일을 바꾸고 명령을 실행할 수 있습니다.
- 읽기 전용 작업에서 파일을 바꿔야 하면 멤버가 무엇을 하려는지 설명하고 먼저 요청합니다. 버튼으로 허용하기 전에는 바뀌지 않습니다.
- AI Collaborator는 내 컴퓨터에서만 응답하고 다른 웹사이트의 요청은 거부합니다. 각 프로그램은 자신에게 지정된 키만 받습니다.

**어디까지 보호되나.** AI Collaborator는 샌드박스가 아닙니다. 읽기 전용과 폴더 제한은 각 AI 도구가 제공하는 기능이라, 실제로 얼마나 막아 주는지는 도구마다 다릅니다. 읽기 전용 상태에서 파일을 쓸 수 있는지 테스트하지만, 통과했다고 안전이 보장되지는 않습니다. 도구에 자체 샌드박스가 없으면, 실행한 명령은 내 계정으로 접근할 수 있는 모든 곳에 닿을 수 있습니다. 파일 변경을 허용하기 전에 [SECURITY.md](SECURITY.md)를 읽으세요.

### 그 밖의 기능과 사용법

- **이어서 보내기:** 답하는 중에 Enter를 누르면 메시지가 입력창 위에 줄을 섭니다. **우선 전송**을 누르면 그 메시지가 바로 다음 차례가 됩니다. 지금 답을 먼저 멈추려면 **… → 중단하고 지금 보내기**를 누르세요. 정지 버튼을 누르면 대기 중인 메시지도 멈춥니다.
- **다른 주제를 보냈을 때:** 한 명 지정과 실행 + 검토에서는 멤버가 먼저 메시지를 지금 대화와 비교합니다. 분명히 다른 일이면 멈추고, 새 작업에서 보낼지, 다른 대화로 옮길지, 그대로 여기서 보낼지 직접 고르게 합니다. 원래 대화의 메모는 그대로입니다. 확인은 답변과 같은 호출에서 하지만, 멈춘 뒤 메시지를 보내면 한 번 더 호출합니다.
- **모델과 강도:** **모델과 사용량**의 **기본 설정**에서 멤버마다 모델과 추론 강도를 정하면 새 작업에도 쓰입니다. 입력창 아래에서 고른 값은 그 작업에만 적용됩니다. 비교와 토론에서는 입력창 위의 멤버 이름을 먼저 누르세요. 목록은 사용 중인 프로그램과 API에서 읽습니다. 매일 처음 열 때 자동으로 갱신하고, 바뀐 것이 있으면 알려 줍니다.
- **실시간 표시:** Claude Code, Codex, Antigravity의 답은 쓰는 동안 바로 보입니다. 다른 프로그램과 일반 API의 답은 다 쓴 뒤에 나옵니다.
- **긴 작업:** 짧은 시간 제한은 없습니다. 두 시간이 지나면 멤버에게 중간 보고를 요청하고, 새 라운드로 이어 갈지는 멤버가 직접 정합니다. 이때는 알림을 보내지 않습니다. 30분이 더 지나도 보고가 없으면 그 단계를 멈추고 알려 줍니다. 단계별 작업에서는 저장한 뒤 검토로 넘깁니다. 작업 시간이 12시간이 되면 진행 상황을 저장하고 계속할지 묻습니다. 라운드마다 사용량이나 잔액이 듭니다.
- **오류가 나면:** 단계별 작업에서 실패한 단계는 최대 세 번 자동으로 다시 시도합니다.
- **반복되면 일시 중지:** 멤버가 같은 일을 열 번 연속으로 하고 결과도 같으면 그 단계가 멈춥니다. 계속할지, 멤버를 바꿀지, 끝낼지 직접 정합니다.
- **알림:** **연결 및 설정**에서 컴퓨터 팝업 알림을 켤 수 있습니다. 휴대폰으로 받으려면 사용 중인 AI가 Slack, Discord, Telegram 등을 연결할 수 있습니다. 두 알림은 따로 설정하며, 알릴 상황과 작업 제목 표시 여부를 각각 고릅니다. [쉬운 것과 어려운 것](docs/NOTIFICATIONS.md)
- **전용 브라우저:** 로그인이 필요한 사이트는 **연결 및 설정**에서 별도의 브라우저를 켜고 직접 로그인해 두면 됩니다. 멤버는 허락받은 메시지에서만 쓸 수 있습니다. 해당 사이트에서 내 계정으로 작업할 수 있으니 [먼저 읽어 보세요](docs/BROWSER.md)

#### 파일과 후속 작업

폴더 버튼으로 프로젝트를 고르거나 경로를 입력하세요. 별도 프로젝트가 없으면 작업 전용 폴더에서 일하도록 허용할 수 있습니다.

한 번에 파일을 6개까지 첨부할 수 있습니다. 파일당 최대 200MB이며 끌어 놓기와 스크린샷 붙여넣기도 됩니다. 더 많거나 큰 파일은 프로젝트 폴더에 넣고 작업에 파일 이름을 적으면 로컬 프로그램이 찾아서 읽습니다. 프로그램은 파일 경로를 받습니다. 일반 API는 텍스트를 최대 10만 자까지 받고, 읽을 수 없는 파일은 이유와 함께 표시됩니다.

답변에서 이미지를 크게 보거나 파일을 개별 또는 ZIP으로 내려받으세요. 삭제한 작업은 최근 삭제에 10일 동안 남아 있어 복원할 수 있습니다. 기간이 지나거나 **완전히 삭제**를 누르면 저장된 파일과 함께 지워지며, 프로젝트 폴더는 그대로입니다.

비교 중에는 각자 자신의 이전 답변만 받습니다. 제안을 제외하거나 복원하고, 하나를 골라 새 작업으로 이어 가거나 서로 검토하게 할 수 있습니다. 문장에 의견을 달고 원하는 단락만 합칠 수도 있습니다. 토론은 익명 진행과 조기 종료를 선택할 수 있습니다.

멤버가 질문하면 카드에서 선택지를 고르거나 직접 답을 쓸 수 있습니다. 여러 멤버가 동시에 질문하면 카드가 나란히 표시되고, 어느 것부터 답해도 됩니다. 질문과 답은 대화에 한 줄로 남고, 누르면 자세히 볼 수 있습니다. 멤버는 질문하기 전에 작업을 저장합니다. 10분 동안 답이 없으면 작업이 일시 중지됩니다.

모든 작업 방식에서 멤버가 파일 변경을 요청할 수 있습니다. 비교와 병렬에서는 각자 프로젝트 복사본을 수정하고, 반영할 내용은 직접 고릅니다. 한 명 지정과 실행 + 검토에서는 작업 중에 폴더 옆에서 권한을 바꿀 수 있습니다. 다음 단계부터 적용됩니다. 중단된 단계부터 다시 시작할 때 파일 변경 권한을 다시 확인하세요.

충돌하는 부분은 골라서 합치면 됩니다. 테스트 스크립트는 사용자 권한으로 실행되므로 신뢰할 수 있는 것만 고르세요.

#### 선택 사항: API 모델이 도구를 쓰게 하기

Codex가 없어도 AI Collaborator를 쓸 수 있습니다. API로 연결한 모델이 파일을 다루게 하려면 컴퓨터에 설치된 Codex 프로그램을 이용할 수 있습니다. 호환되는 API인지 **모델과 사용량 → 기본 설정 → Codex 도구 확인**에서 테스트하고, 통과하면 코딩 API를 선택하세요. 도구 호출로 추가 비용이 들 수 있습니다. [연결 방법](docs/CONNECT.md#codex-tools-for-an-api)

#### 처음에 잠겨 있는 이유

설정에 적어 두어도 작동하지 않는 도구가 있어서 멤버마다 먼저 테스트합니다. 무작위 코드 두 개를 이어 붙이게 하는데, 질문을 그대로 되풀이하는 스크립트는 통과할 수 없습니다. 읽기 전용 상태에서 정말 파일을 쓸 수 없는지도 확인합니다. 연결 방식이 바뀌면 다시 통과해야 합니다.

#### 마음대로 바꾸기

핵심은 작고, Python과 JavaScript만 씁니다. 설치할 패키지가 없습니다. 멤버나 협업 방식을 추가하거나 화면을 직접 만들 수 있습니다. [바꾸는 방법](docs/BUILD.md)

### 테스트한 환경과 알려진 한계

- 호출할 때마다 내 요금제나 키를 사용합니다. 보내기 버튼 옆의 단계 수는 예상치입니다. 질문에 답하거나 다시 시도하면 호출 횟수가 늘어날 수 있습니다.
- Windows 11과 Python 3.12에서 Claude Code, Codex, Antigravity, DeepSeek API로 테스트했습니다. 다른 API는 공식 문서에 따라 만들었지만 아직 실제로 테스트하지 않았습니다. macOS와 Linux에서도 돌아가도록 작성했지만 역시 테스트 전입니다.
- 화면은 영어, 중국어 간체, 한국어, 일본어를 지원하고 컴퓨터의 언어를 따릅니다. 그 밖의 언어에서는 영어로 표시됩니다. 오른쪽 위에서 바꿀 수 있습니다.
- 자세한 문서는 영어로 되어 있습니다. 사용 중인 AI에게 물어보면 한국어로 설명해 줍니다.
- 0.1.2은 초기 테스트 버전이라 버그가 있을 수 있습니다. 개인 프로젝트입니다. 이슈는 환영하지만 답변이 늦을 수 있습니다.
- 어떤 AI 회사와도 관련이 없습니다. 제품 이름은 각 권리자의 소유입니다.

## 日本語

**すでに使っているAIに、1つのウィンドウで仕事を分担させ、互いに確認させられます。サービスが許可していれば、使用量の残りも見られます。**

たとえば、Claude Code がコードを書き、Codex が確認します。片方の使用量がなくなっても、もう片方が続けられます。

AI Collaborator はご自身のパソコンで動き、専用のアカウントは要りません。設定はお使いのAIが手伝います。オンラインのモデルを使うと、依頼の内容はそのサービスに送られ、ご自身のプランやAPIの残高を使います。

### クイックスタート

設定の大部分は、いつも使っているAIが行います。ご自身で行うのは、ダウンロード、いくつかの質問への回答、ログインとキーの入力です。

Python 3.10 以降と、パソコンのフォルダーで作業できるAIが1つ必要です。Claude Code、Codex、Antigravity などです。ウェブのチャットだけでは、パソコンでプログラムを動かせないため設定できません。ほかにインストールするパッケージはありません。

1. **ダウンロードします。** GitHub のページで **Code → Download ZIP** を押し、自分のユーザーフォルダーの中に展開します。キーが保存されるので、クラウドと同期するフォルダーは避けてください。
2. **そのフォルダーでAIを開きます。** `AGENTS.md` が入っているフォルダーです。デスクトップアプリならプロジェクトのフォルダーに選び、ターミナルならそのフォルダーに移動して `claude` か `codex` を実行します。
3. **次のメッセージを送ります。**

   ```text
   AGENTS.md を読んで、一緒に AI Collaborator を設定してください。
   テストメッセージを送る前に必ず確認してください。
   ```

4. **質問に答えます。** どのAIを接続するか、どれにファイルの変更を許可するか、どれの使用量を見たいか、すべてのタスクで知っておいてほしいことは何かを聞かれます。
5. **自分にしかできないことをします。** ログインしていないツールがあれば、ログインします。APIを接続するなら、キーはチャットではなく、AIが示すファイルに貼り付けます。最後にテストメッセージの送信を許可します。使用量や残高を少し使います。

1つでもテストに合格すると、ロックが解除されます。協力させるには2つ以上必要で、残りはあとから同じ方法で追加できます。

**次に開くときは**、Windows なら `start.bat` をダブルクリックするか、フォルダーで `python hub.py` を実行します。すでに入っている Edge か Chrome を使い、専用のウィンドウで開きます。`start.bat` で開いた場合は、ウィンドウを閉じると終了します。どちらのブラウザーもなければ既定のブラウザーで開き、`python hub.py stop` で終了します。

### こんなことに使えます

AIからAIへ、内容をコピーして回る必要はありません。

- **確認しながら進める：** 1人が1段階を終えると、別のメンバーが確認してから次に進みます。
- **比べる、分担する：** 数人が同じ質問に別々に答えたり、違う部分を同時に作ったりできます。
- **使用量に気を配る：** 残りが少ないメンバーがいると送信前に知らせ、その場で替えられます。サービスが読み取りを許可している場合に限ります。
- **引き継ぐ：** 1人の使用量がなくなっても、別のメンバーが3つの短いメモを見て続けます。最初からやり直す必要はありません。

### 6つの進め方

- **1人に依頼：** 1つのタスクを1人のメンバーに任せます。
- **実行＋確認：** 1人が実行し、もう1人が確認します。最初の設定では1段階ずつ確認し、小さなタスクは1回で終わります。回数の上限は初期設定で5回、最大100回まで増やせます。各回の差し戻しは1度だけで、残った小さな問題は次の回で直します。最後の段階は2回、重大な問題は3回まで直せます。それでも残れば短い報告が届き、あなたが決めます。**確認の設定**で上限を変えたり、**段階ごとに確認**をオフにしたりできます。オフにすると、タスク全体をまとめて確認します。
- **比較：** 数人が同じ質問に別々に答え、並べて見られます。
- **議論：** 順番に発言し、互いに答えます。1人が結論を書くこともできます。
- **並行作業：** 1人が先に計画を確かめ、最大3人がそれぞれプロジェクトのコピーで同時に作業します。最後に、計画を確かめたメンバーが全体を確認します。変更はまとめて承認するか、ファイルごとに承認、却下、修正依頼を選べます。承認したものだけがプロジェクトに入ります。ここでも**段階ごとに確認**をオンにでき、回数の上限は同じです。
- **カスタム：** メンバー、モデル、内容を決めたステップを最大10個並べ、保存して使い回せます。

### 使用量の追跡と通知

サービスが許可していれば、残り、今日や好きな期間に使った量、リセットの時刻、それまで足りるかどうかがわかります。読み取れないときはそう表示し、推測はしません。残りが少ないメンバーがいると送信前に知らせ、その場で別のメンバーに替えられます。

使用量の画面ではプランや通貨ごとの残高を比較できます。大幅な変化があると理由を尋ね、アカウントごとに記録を分けます。

### 次のメンバーに引き継ぐ内容

メッセージは毎回新しく始まるので、次の回答は誰に任せてもかまいません。メンバーは3つの短いメモで状況を知ります。

- **重要情報：** 目標や決めたことなど、このタスクでずっと有効な内容です。メンバーが更新します。
- **引き継ぎカード：** 今どこまで進んだかを書きます。作業を担当するメンバーが回答のたびに書き直します。ローカルプログラムは、閲覧を許された過去の会話も参照できます。
- **メモリー：** すべてのタスクに共通する希望です。設定のとき、AIが何を書くか尋ね、短くまとめて保存します。その後はいつでも自分で変更でき、メンバーが書き換えることはありません。

会話全体を毎回送り直すと、長くなるほど使用量が増えます。メモには長さの上限があり、1人の使用量がなくなっても、別のメンバーが同じカードを見て続けられます。最後の回答と、カードより新しいメッセージも一緒に送ります。要約では何かが抜けることがあるので、大事な点は重要情報に入っているか確かめてください。メモは3つとも編集でき、前の版にも戻せます。

### ファイルの権限とプライバシー

**パソコンの外に出る内容。** オンラインのモデルには、タスク、3つのメモ、読み取ったファイルが送られます。そのツールを直接使うときと同じです。メンバーがウェブを検索することもあります。接続の設定、キー、タスク、使用量の記録は `local` フォルダーに保存され、Git の対象から外れます。こちらで運営しているサーバーはありません。

**ファイルを変更できるメンバー。**

- メンバーは、最初はファイルを読むだけです。別のテストに合格したメンバーは、フォルダーを指定して許可すると、その中でファイルの変更やコマンドの実行ができます。
- 読み取り専用のタスクでファイルの変更が必要になると、メンバーは何をしたいかを説明して許可を求めます。ボタンで許可するまで変更されません。
- AI Collaborator はご自身のパソコンでだけ応答し、ほかのウェブサイトからの要求は拒否します。各プログラムには、指定されたキーだけを渡します。

**どこまで守られるか。** AI Collaborator はサンドボックスではありません。読み取り専用やフォルダーの制限は各AIツールの機能なので、実際にどこまで防げるかはツールによって違います。読み取り専用のときにファイルを書き込めないかをテストしますが、合格しても安全が保証されるわけではありません。ツール自体にサンドボックスがなければ、実行したコマンドは、ご自身のアカウントで触れられるすべてのものに届きます。ファイルの変更を許可する前に [SECURITY.md](SECURITY.md) を読んでください。

### そのほかの機能と使い方

- **続けて送る：** 回答中に Enter を押すと、メッセージが入力欄の上に並びます。**優先送信**を押すと、そのメッセージが次の番になります。今の回答を先に止めるときは **… → 中断して今すぐ送信** を使います。停止ボタンを押すと、待っているメッセージも止まります。
- **別の話題を送ったとき：** 「1人に依頼」と「実行＋確認」では、メンバーがまずメッセージを今の会話と比べます。明らかに別の用件なら止まり、新しいタスクで送るか、別の会話に移すか、このまま送るかを選べます。元の会話のメモは変わりません。確認は回答と同じ呼び出しの中で行いますが、止まったあとに送ると、もう1回呼び出します。
- **モデルと強度：** **モデルと使用量**の**既定の設定**でメンバーごとにモデルと思考の強度を決めると、新しいタスクでも使われます。入力欄の下で選んだものは、そのタスクだけに適用されます。比較と議論では、先に入力欄の上のメンバー名を押してください。一覧はお使いのプログラムとAPIから読み取ります。毎日最初に開いたときに自動で更新し、変更があればお知らせします。
- **書きながら表示：** Claude Code、Codex、Antigravity の回答は、書いている途中から表示されます。ほかのプログラムと通常の API は、書き終わってから表示されます。
- **長い作業：** 短い時間制限はありません。2時間たつとメンバーに途中報告を求め、次の回に進むかどうかはメンバーが自分で決めます。このとき通知は送りません。さらに30分たっても報告がなければ、その手順を止めて知らせます。1ステップずつ進める作業では、保存してから確認に回します。作業時間が12時間になると、進み具合を保存し、続けるかどうかを尋ねます。どの回も使用量や残高を消費します。
- **エラーのとき：** 1ステップずつ進める作業では、失敗したステップを最大3回まで自動で再試行します。
- **繰り返しの一時停止：** メンバーが同じことを10回続けて行い、結果も同じなら、その手順は止まります。続けるか、担当を替えるか、やめるかを選べます。
- **通知：** **接続と設定**でパソコンのポップアップ通知をオンにできます。スマートフォンで受け取るには、お使いのAIが Slack、Discord、Telegram などを接続できます。2つの通知は別々に設定でき、知らせる場面とタスク名の表示をそれぞれ選べます。[簡単なものと難しいもの](docs/NOTIFICATIONS.md)
- **専用ブラウザ：** ログインが必要なサイトには、**接続と設定**で専用のブラウザをオンにして、自分でログインしておけます。メンバーが使えるのは、許可したメッセージの間だけです。そのサイトではあなたとして操作できるため、[先に説明を読んでください](docs/BROWSER.md)

#### ファイルと作業の再開

フォルダーを選ぶか、パスを入力します。プロジェクトを指定せず、タスク専用フォルダーでの作業を許可することもできます。

添付は一度に6件、1件200 MBまでです。ドラッグやスクリーンショットの貼り付けも使えます。それ以上のファイルはプロジェクトのフォルダーに入れ、タスクにファイル名を書けば、ローカルのプログラムが探して読みます。プログラムにはファイルのパスを、通常の API には合計10万文字までのテキストと読めないファイルの理由を渡します。

回答の画像を拡大したり、ファイルを個別に、またはZIPで保存したりできます。削除したタスクは「最近削除した項目」に10日間残り、その間は復元できます。期限が過ぎるか「完全に削除」を押すと、保存したファイルと一緒に消えます。プロジェクトのフォルダーはそのままです。

比較の続きでは、各メンバーに自分の過去の回答だけを渡します。候補を外す、戻す、1案で新しいタスクを始める、互いに確認させる、選んだ段落をまとめるといった操作ができます。回答の一部にコメントも付けられます。議論は匿名や早期終了を選べます。

メンバーからの質問には、カードで選択肢を選ぶか、自分で答えを書きます。複数のメンバーが同時に質問するとカードが横に並び、どれから答えてもかまいません。質問と答えは会話に1行で残り、開くと詳しく見られます。メンバーは質問の前に作業を保存します。10分間答えがないと一時停止します。

どの進め方でも、メンバーはファイルの変更を申請できます。比較と並列では各自がプロジェクトのコピーを変更し、取り込むものはあなたが選びます。「1人に依頼」と「実行＋確認」では、作業中にフォルダーの横で権限を切り替えられます。次のステップから反映されます。中断したステップから再開する際は、ファイル変更の許可を再確認します。

競合した箇所は自分で選んで統合します。テストは利用者の権限で実行されるので、信頼できるスクリプトだけを選んでください。

#### 任意：APIのモデルにツールを使わせる

Codex がなくても AI Collaborator は使えます。APIで接続したモデルにファイルを扱わせたいときは、パソコンに入っている Codex プログラムを利用できます。対応するAPIかどうかを**モデルと使用量 → 既定の設定 → Codex 接続をテスト**で確認し、合格したらコーディング API を選びます。ツールの呼び出しで追加料金がかかる場合があります。[接続手順](docs/CONNECT.md#codex-tools-for-an-api)

#### 最初にロックされている理由

設定に書いてあっても動かないツールがあるため、先にメンバーごとにテストします。ランダムな2つのコードをつなげてもらうので、質問を繰り返すだけのスクリプトは合格できません。同じテストで、読み取り専用のときに本当に書き込めないかも調べます。接続の方法が変わったら、もう一度合格する必要があります。

#### 自由に作り変える

中心部分は小さく、Python と JavaScript だけでできています。インストールするパッケージはありません。メンバーや進め方を増やしたり、自分の画面を作ったりできます。[作り変え方](docs/BUILD.md)

### テストした環境とわかっている制限

- 呼び出しごとに自分のプランやキーを使います。送信ボタンの横に表示されるステップ数は目安です。質問への回答や再試行で呼び出し回数が増えることがあります。
- Windows 11 と Python 3.12 で、Claude Code、Codex、Antigravity、DeepSeek API を使ってテストしました。ほかのAPIは公式の説明に沿って作りましたが、まだ実際には試していません。macOS と Linux でも動くように書いていますが、こちらも未テストです。
- 画面は英語、中国語（簡体字）、韓国語、日本語に対応し、パソコンの言語に合わせます。それ以外の言語では英語になります。右上で切り替えられます。
- 詳しい説明書は英語です。お使いのAIに聞けば、日本語で説明してくれます。
- 0.1.2 は初期のテスト版です。不具合があるかもしれません。個人のプロジェクトです。Issue は歓迎しますが、返事に時間がかかることがあります。
- どのAI企業とも関係はありません。製品名はそれぞれの権利者に帰属します。

## License

[MIT](LICENSE). Copyright 2026 Jerry Li.
