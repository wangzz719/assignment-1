# 作业 1：构建智能体运行框架（Agent Harness）

智能体运行框架提供了一套接口，使语言模型（根据概率生成字符串的模型）能够观察环境并在其中采取行动。构建智能体运行框架时，最流行的框架之一是 [ReAct](https://arxiv.org/abs/2210.03629)：它在语言模型的提示中交替组织环境观察、推理／思维链和智能体行动所对应的文本。在本次作业中，你将基于 ReAct 构建一个智能体运行框架。

在第 1 部分，你将实现基类 [`Agent`](./src/assignment/agent/base.py) 的 ReAct 循环，并通过其子类 [`CodeAgent`](./src/assignment/agent/code_agent.py) 创建一个在终端中执行操作、解决软件问题的智能体。你的 ReAct 循环应保持抽象，能够应用于多个领域，从而帮助你理解智能体运行框架的通用结构。你将实现让编程智能体观察终端环境并在其中执行操作的机制，同时让它使用可复用的智能体技能来完成任务。随后，你将让这个编程智能体修复一个国际象棋应用中的问题。

在第 2 部分，你将研究编程智能体在解决更复杂的软件问题时如何使用上下文。你将实现一种简单的上下文压缩方法，管理智能体对语言模型上下文窗口的占用。

在第 3 部分，你将使用已经构建的 `Agent` 基类，通过 `ChessAgent` 创建一个国际象棋智能体，让它在你用 `CodeAgent` 修复的应用中下棋。你将为这个智能体实现工具规范，使语言模型能够在应用中与基于规则的机器人对弈（你可以观战！）。你还将探索程序化工具调用，把程序的能力引入智能体行动，让智能体通过执行 Python 代码实施更复杂的策略。

三个部分之间的关系如下：

```text
                SWE-Bench issue
                      |
                      v
buggy chess app -> CodeAgent -> fix.patch -> repaired chess server
                                              ^
                                              |
                                    ChessAgent tools
```

## 环境配置

安装 [uv](https://docs.astral.sh/uv/)，然后运行：
```bash
make setup
```
这会使用 `uv` 配置 Python 环境，并下载、安装相关依赖。如果任一固定版本的 `chess_app` 源码（用于智能体将要处理的任务）缺失，或不在指定的提交版本上，此步骤会失败。

本次作业将使用 [Modal](https://modal.com/)，这是一个运行代码的云平台。它可以让你在云端机器上安全地运行智能体生成的代码。智能体使用的环境位于远程 Modal 沙箱中，智能体行动对应的代码也在其中执行。首先，注册 Modal 账号（如果你还没有），并按照将发送给你的说明获取 Modal 计算额度。然后运行：
```bash
uv run modal setup
```
以登录并在你的环境中配置 Modal。


配置好 Modal 后，运行：
```bash
cp .env.example .env
```
这会创建用于存放环境机密信息的文件，主要包括 LLM API 配置。如果你已注册本课程，你会收到关于如何获取 LLM 服务商额度的说明。请按照说明生成 API 密钥，并确保正确配置服务的基础 URL。

```dotenv
OPENAI_BASE_URL=<OpenAI-compatible base URL>
OPENAI_API_KEY=...
OPENAI_MODEL=deepseek/deepseek-v4-flash-0731
OPENAI_MAX_RETRIES=5
```
如上所示，默认使用 DeepSeek-V4-Flash 模型。在明确要求时，你应使用其他模型。如果额度允许，也可以探索同一服务商提供的其他模型，但本作业预期使用该默认模型完成。

我们将任何消耗 API 额度（Modal 或 LLM 服务商额度）的活动称为“_计费活动_”。在整个作业过程中，你将运行需要计费的评估。建议通过相关控制台监控使用情况，以合理使用 API 额度。

在计费运行之前，先验证子模块、Modal 身份认证和模型端点；此检查不会启动沙箱或生成 token：
```bash
make doctor
```

_（可选）_ 如果你想测试所有 Modal 组件是否按预期运行，可以执行：
```bash
make test-modal
make test-chess-modal
```

一个通用建议是，可以使用：
```bash
modal container list
```
来检查是否有正在运行、会产生费用的 Modal 沙箱。如果环境未正常关闭，沙箱可能继续运行并消耗额度。可以使用 `modal container stop <container ID>` 停止未正确终止的沙箱。

## 公开测试

`make test` 运行速度快、无需联网，也不会产生费用。起始代码会有意在学生需要完成的 TODO 对应测试上失败。请把这些测试里程碑作为参考；如果后续新增用于澄清要求的测试，pytest 测试的确切数量可能发生变化。

通过公开测试并不能证明实现完全正确。隐藏测试还覆盖失败时的清理、重复或格式错误的技能、并行国际象棋工具调用、传输错误、产物一致性、补丁重放，以及真实的 Modal 集成。

## 规则

- 不得修改 `tests/`、`tasks/`、`chess_app/`。
- 不得修改已提供的日志记录／清理逻辑，也不得在子类中重复实现共享的 ReAct 循环。
- 不得将智能体任务的预期解法硬编码进实现，以通过测试。智能体应自行针对给定任务生成棋步或补丁。
- **绝不要泄露、记录到日志或提交 API 密钥等凭据。** 请谨慎处理 `.env` 文件的内容。
- 在作业过程中，你将使用多个智能体，以及这些智能体的多个版本。在任何阶段，都只能使用该智能体在当前阶段应当使用的工具集合。

## 第 1 部分：构建编程智能体并修复国际象棋应用

共享的 `Agent` 必须实现常规的 ReAct 循环：构建请求，获取助手行动，执行其中的工具调用，加入与调用关联的观察结果，然后重复这一过程，直到完成。

### 1. 构建提示

语言模型的提示是一系列消息，用于在交互的每一步查询语言模型。每条消息都是一个字典对象，至少包含 `role` 和 `content` 两个键，也可以包含其他信息。消息的 `content` 可以是字符串，也可以是包含推理 token 的结构化对象，还可以是图像（本作业不涉及这种情况）。消息的 `role` 可以取几种不同的值。

`system` 角色用于提供持续生效的指令，例如领域说明、环境信息、需要遵循的规则，以及可能适用于不同任务的通用策略等。`user` 角色提供任务信息[^1]，必要时还可提供解决任务的额外指导。`assistant` 角色的消息表示 LLM 生成的内容，`tool` 角色的消息则表示工具调用的结果，作为对环境的观察。你的任务是组织这些消息的序列。按照惯例，第一条消息必须是唯一的 `system` 消息，且在任何助手消息之前都应有一条 `user` 消息。由于 LLM 每次只生成一个响应，`assistant` 消息之后应跟随 `tool` 消息（呈现工具调用结果）或 `user` 消息。关于这些消息的结构，可以参考 [OpenAI API 文档](https://developers.openai.com/api/reference/python/resources/chat/subresources/completions/methods/create)，以及 vLLM 文档中的这个[示例](https://docs.vllm.ai/en/v0.7.2/getting_started/examples/openai_chat_completion_client_with_tools.html)。

你需要实现 `Agent.build_prompt` 方法。该方法应根据智能体类属性中提供的系统提示、任务提示，以及你可能添加的状态记录，准备语言模型的输入。代码中已提供 `Agent.query_language_model` 方法，它会直接使用此方法的输出查询语言模型 API。你的实现需要为该查询提供正确的输入。`Agent.query_language_model` 方法会向语言模型 API 提供工具和推理参数，并返回一个包含所有相关信息的结构。它还维护步数，即查询 API 的次数。API 负责将提供的提示和工具渲染为一个 token 序列，这部分不需要你处理。该方法还提供了额外的请求日志记录机制，用于评分；你不得修改这些机制。

智能体的 LLM 客户端会对服务商的临时故障进行重试，最多重试 `OPENAI_MAX_RETRIES` 次。

> **TODO(1.1.a)**
> 添加机制，在智能体采取行动并观察结果时维护其状态。构建组成语言模型提示的消息序列，其中应包括持续生效的指令、任务描述，以及前面各轮交互中的观察、推理和行动。注意，此方法应与具体领域无关，并以适用于所有领域专用子类智能体的方式构建提示。

接下来，你应为 `CodeAgent` 构建系统提示和任务提示。系统消息中_必须_原样包含以下区块，使用环境提供的值：
```text
<system_information>
{
  "machine": <machine>,
  "release": <release>,
  "system": <system>,
  "version": <version>
}
</system_information>
```

> **TODO(1.1.b)**
> 为 `CodeAgent` 构建系统提示和 `task_prompt`。这些内容应能被 `Agent.build_prompt` 方法使用。

### 2. 运行 ReAct 循环

实现 `Agent.run` 的方法体。

> **TODO(1.2)**
> 运行 ReAct 循环。协调以下过程：提示语言模型生成推理和行动，提取模型生成的工具调用，并执行这些调用，获得智能体下一步所需的观察结果。确保识别智能体何时完成任务，并设置 `Agent.finished`。如果智能体超出 `step_limit`，则抛出 `StepLimitError`。

### 3. 执行编程工具

实现 `CodeAgent.execute_tool_calls`。编程智能体支持两个工具：`execute` 和 `send_message`。你可以在[这里](./src/assignment/agent/tools.py)找到它们的定义。你需要实现执行这些工具的机制，并准备好要展示给语言模型的输出。这些输出也是消息，格式为 `{"role": str, "tool_call_id": str, "content": str}`。每条消息都是执行一个工具后得到的观察结果，使用名为 `tool` 的特殊角色。[^2] 你应使用 `Environment.execute` 方法，确保代码在正确的 Modal 沙箱中执行。可选参数可以保留当前默认值，但应允许智能体在工具调用中覆盖它们。

> **TODO(1.3)**
> 让智能体能够使用 `execute` 和 `send_message` 工具。解析每个调用，执行已识别的工具，并为每个调用返回一条消息（智能体的一次响应可能包含多个工具调用！）。格式错误的 JSON 和未知工具必须转换为可恢复的观察结果，传回智能体，而不是抛出异常。

### 4. 加载技能
你可能觉得现在已经可以让智能体处理软件问题了，但还差一步！`CodeAgent` 还需要知道如何提交解答。我们采用的具体协议是：智能体解决问题后，将解答保存到名为 `patch.txt` 的文件中。随后会从环境中提取该文件，用于评估。

为了让智能体学习这个协议，我们将使用一个技能。技能通过专门的、可复用的工作流扩展智能体能力。[Agent Skills 协议](https://agentskills.io/home)定义了技能应遵循的标准，使技能能够得到多个智能体框架的支持。`tasks/code-skills/submit-task` 定义了一个基础技能，用于按照该协议提交解答。虽然该协议还有更高级的功能可供探索，但在本次作业中，你只需要处理一个最小化技能。

你需要实现的核心特性是_渐进式披露_。为了让智能体能够使用许多可能很复杂的技能，技能信息应以逐步增加细节的方式呈现，由智能体访问自己需要的信息。在本作业中，你将实现一种简单的渐进式披露：在_系统提示中_向智能体提供所有可用技能的描述，同时提供 `invoke_skill` 工具，让智能体可以通过技能名称调用它，查看完整技能。因此，当智能体查看完整的 `submit-task` 技能后，就会知道如何提交修复以供评分。我们会检查系统提示是否提到了技能名称和描述。当智能体没有可用技能时，提示中的任何部分都不应提及 `patch.txt`，也不应提供提交说明。

技能文件位于[本地目录](./tasks/code-skills/)。如果智能体使用技能，运行时 `Agent.skills_path` 会指向该目录；否则它会被设置为 `None`。注意，本作业中智能体只会使用一个技能（即 `./tasks/code-skills/` 中的一个子文件夹），但原则上智能体可以使用多个技能，这时渐进式披露会更重要、更有用。

> **TODO(1.4)**
> 验证 ``skills_path``，在每个子目录中发现一个 ``SKILL.md``，解析其 YAML frontmatter（文件开头 `---` 标记之间的内容），并返回一个以前置元数据中的 ``name`` 为键的映射。每个值必须包含：用于模型技能目录的简短 ``metadata`` 字符串，以及供 ``invoke_skill`` 使用的完整技能文件 ``content``。对于重复名称，以及格式错误或缺失的 frontmatter，应抛出带有清晰说明的 ``ValueError``。如果智能体有可用技能，应在提示中提供其描述／元数据。

例如，`SKILL.md` 的 `content` 为：
```
---
name: hello-world
description: Write "hello, world" to the terminal
---

echo "hello, world"
```
对应的 `metadata` 为：
```
name: hello-world
description: Write "hello, world" to the terminal
```

### 5. 运行并检查修复

现在，让智能体修复一个软件问题。

```bash
make run-code-agent
make check-part1
```

默认模型是 `deepseek/deepseek-v4-flash-0731`。智能体会收到 `tasks/chess-terminal-move/problem_statement.md`，在 `/testbed` 中工作，并且必须复现、修复和验证该故障。一次运行会生成：

- `artifacts/fix.patch`
- `artifacts/part1-trajectory.json`

`make check-part1` 会将生成的补丁应用到全新的测试环境中，并运行公开回归测试以及国际象棋应用的测试套件。不要直接修改 `chess_app/` 中的目标代码。

完成第 1 部分后，你的实现应通过与提示构建、截断、步数限制、格式错误／未知工具，以及补丁提交相关的测试。

## 第 2 部分：实现上下文压缩

冗长的 ReAct 交互记录会增加成本，并最终挤占有用的上下文。当智能体执行越来越复杂、需要长期推进的任务时，也终将达到语言模型上下文窗口的限制。为了让智能体高效处理运行时间更长的任务，我们希望只保留与先前行动和观察有关的相关信息。这可以通过将上下文压缩为工作记忆来实现。现在，你将在共享的 `Agent` 中实现由模型生成的工作记忆；不要使用服务商专有的上下文压缩端点。

> **TODO(2.1)**
> 实现 `Agent.compact_context`。提示模型压缩上下文。压缩所用的系统提示应要求生成简洁、基于事实的工作记忆，并保留目标、约束、文件、命令、修改、具体结果、失败的尝试、测试、阻塞因素，以及下一步行动。只总结较旧的消息前缀；原始系统／任务消息必须原样保留，并且至少保留最近一次完整的助手行动及其所有关联的工具观察结果。生成的摘要应改变 `build_prompt` 输出的内容，并缩短提示长度。

**不要**修改智能体类的 `api_prompt` 和 `api_responses` 属性。这些属性用于记录和评估。

> **TODO(2.2)**
> 在共享循环中，每次请求新行动之前调用 `maybe_compact_context()`。该方法已经实现了当前有效上下文 token 数量的估算和阈值处理，并会跟踪压缩事件以供日志记录。

使用 6,000 token 的阈值运行仓库内附带的 `django__django-15368` 任务：

```bash
COMPACT_THRESHOLD=6000 \
SWEBENCH_PATCH=artifacts/django__django-15368.patch \
SWEBENCH_TRAJECTORY=artifacts/django__django-15368-trajectory.json \
make run-swebench-agent INSTANCE=django__django-15368
make check-swebench INSTANCE=django__django-15368
```

设置 `COMPACT_THRESHOLD=0`，以省略压缩标志，运行保留完整上下文的基线实验。如果要同时保留两次运行的结果，请使用不同的输出名称，例如：

```bash
COMPACT_THRESHOLD=0 \
SWEBENCH_PATCH=artifacts/django__django-15368-baseline.patch \
SWEBENCH_TRAJECTORY=artifacts/django__django-15368-baseline-trajectory.json \
make run-swebench-agent INSTANCE=django__django-15368
```

提交的压缩实验必须至少触发一次上下文压缩，显著减少当前有效上下文，并生成能够通过 `check-swebench` 的补丁。生成过程具有随机性，因此不要求它使用的 ReAct 步数比每个基线样本都更少。

生成使用压缩和不使用压缩的两份运行轨迹后，比较它们的 token 使用量。在 `artifacts/token-usage-analysis.md` 中展示你的观察，并简要解释所观察到的趋势。使用压缩与不使用压缩时，上下文使用有哪些取舍？

## 第 3 部分：构建 `ChessAgent`

你的智能体已经在第 1 部分修复了国际象棋应用的问题，现在可以构建一个下棋的智能体。`ChessAgent` 完全复用第 1、2 部分的循环。它执白棋，服务器上行为确定的机器人执黑棋。每次合法的白棋走子后，服务器都会自动回应。

### 1. 实现 `play_move`

首先，你将定义一个新工具，让智能体可以参与应用中运行的棋局。请按照 [OpenAI 函数调用指南](https://developers.openai.com/api/docs/guides/function-calling)定义工具。

> **TODO(3.1.a)**
> 定义名为 ``play_move`` 的 OpenAI 函数工具 schema。它必须且仅接受一个名为 ``move`` 的必填字符串参数，说明棋步使用 [UCI 表示法](https://en.wikipedia.org/wiki/Universal_Chess_Interface)（例如 `e2e4` 和 `e7e8q`），并拒绝额外参数。

然后，你将实现运行该工具的机制。[^3]


> **TODO(3.1.b)**
> 在 `chess_tools.py` 中实现 `_play_move`。解析参数，并向 `/api/move` POST `{"move": <uci move>}`。返回其序列化后的 JSON 对象。捕获工具抛出的任何错误，并将错误消息放在 `<chess_error></chess_error>` 标签之间返回，供智能体处理。覆盖以下情况：格式错误的 JSON 参数、参数不是对象、`fen` 缺失或不是字符串、`move` 不是字符串、服务器拒绝的局面或棋步，以及传输失败。

你可以查看 `chess_app`，了解 API 的工作方式。

使用 `format_state` 方法格式化成功返回的状态，更新 `last_state`，并根据 `game_over` 设置 `finished`。使用原始 `tool_call_id` 关联观察结果。格式错误的 JSON、未知工具、非法棋步和网络错误都应转换为 `<chess_error>...</chess_error>` 观察结果。由于走子后实时局面会变化，对于一组并行调用，最多只执行其中一次走子，其余调用应以可恢复的错误形式拒绝。

初始观察和成功走子后的观察已经展示了棋盘、黑棋的回应，以及下一步的合法棋步。不需要单独的棋盘读取工具。

运行：

```bash
make run-chess-agent
```

这会应用你的 `fix.patch`，启动修复后的服务器，并保存：

- `artifacts/part3-trajectory.json`
- `artifacts/game-result.json`

打印出的 HTTPS URL 提供棋盘页面和 API。智能体下棋时，棋盘会轮询实时状态；页面按钮会刷新状态，但不会重置棋局。`CHESS_TIMEOUT=1800` 控制沙箱的存活时间。

### 2. 运行观察信息 A/B 实验

为了了解工具接口对智能体行为的影响，你将针对两个模型，对比“仅提供棋盘”和“提供棋盘及合法棋步”两种观察方式。运行器会通过配置完成切换，无需修改源码，并使用不同的文件名：

```bash
make run-obs-deepseek-no-legal
make run-obs-deepseek-legal
make run-obs-gpt-oss-no-legal
make run-obs-gpt-oss-legal
```

对于这四次运行中的每一次，记录 `play_move` 调用总数、因非法棋步被拒绝的调用数、无效棋步比例，以及是否达到了 `game_over: true`。在 `artifacts/observation-experiment.md` 中写一份简短的对比。评分依据是实验及其证据，而不是某个特定结果或是否赢棋。

### 3. 添加 `simulate_move`

为了让智能体能够规划更复杂的策略，你将赋予它模拟棋步的能力。模拟可以让智能体观察走某一步棋的效果，而不实际改变真实棋盘的状态。你将定义并注册 `SIMULATE_MOVE_TOOL`，实现 `_simulate_move`，并将其加入现有的工具分发器。

> **TODO(3.3.a)**
> 仿照 `play_move` 工具，定义 `simulate_move` 工具。

`simulate_move(fen, move=None)` 调用 `POST /api/simulate`。

仅向 `simulate_move` 传入完整的六字段 [FEN](https://en.wikipedia.org/wiki/Forsyth%E2%80%93Edwards_Notation)，会返回该局面及其合法棋步。传入 FEN 和 UCI 棋步，则会返回任一方恰好走一个半回合（ply，即一方走一步）后的局面。返回 JSON，以便 Python 使用 `fen`、`squares`、`turn`、`legal_moves`，以及棋局终局结果字段。

> **TODO(3.3.b)**
> 在 `chess_tools.py` 中实现 `_simulate_move`。解析参数，使用 FEN 和可选的棋步调用提供的 `/api/simulate` 端点，并返回其序列化后的 JSON。捕获工具抛出的任何错误，并将错误消息放在 `<chess_error></chess_error>` 标签之间返回，供智能体处理。覆盖以下情况：格式错误的 JSON 参数、参数不是对象、`fen` 缺失或不是字符串、`move` 不是字符串、服务器拒绝的局面或棋步，以及传输失败。

你应使用 `ChessAgent.chess_client` 发送 POST 请求。

### 4. 添加 `run_python`

有了在棋盘上模拟棋步的能力，智能体就可以进行更复杂的规划。执行代码可以让智能体更可靠地实施自己制定的计划，你将通过程序化工具调用实现这一能力。定义并注册 `RUN_PYTHON_TOOL`，实现 `_run_python`，并将其加入分发器。模型提供 `run_python(code)`，代码片段可以像调用普通同步 Python 函数一样调用 `simulate_move` 和 `play_move`。

> **TODO(3.4)**
> 解析参数，并在沙箱中运行代码，让代码能够按名称访问已注册的工具。`/opt/assignment/sandbox_python.py` 是 `env` 沙箱上的一个脚本，可以访问本文件中定义的同一组工具。使用该脚本运行模型作为 `run_python` 工具参数生成的代码。脚本接受两个位置参数：`port` 和经过 base64 编码的代码字符串（以避免引号处理问题）。实现此工具调用。
> 脚本会打印一个 JSON 对象，其中包含代码运行产生的 `stdout`、`stderr` 和 `error`；请原样返回该字符串。非零的 `returncode` 表示沙箱本身执行失败，而不是模型代码失败。将 `exception_info` 或 `stderr` 作为 <chess_error> 报告。
> 如果出现类型不匹配或解析失败等问题，返回 <chess_error>{message}</chess_error>。

模型编写的代码不得在本地智能体进程中运行。`_run_python` 应通过 `env.execute`，把经过 base64 编码的代码发送给提供的沙箱运行器：

```text
python /opt/assignment/sandbox_python.py <port> <base64-code>
```

返回运行器包含 `stdout`、`stderr` 和 `error` 的 JSON 字符串。沙箱命令返回非零退出码时，应转换为 `<chess_error>`。代码片段中的 Python 异常仍意味着运行器调用成功，异常信息应放在其 `error` 字段中。每次执行代码片段后，重新读取实时棋盘，更新 `last_state` 和 `finished`，并将格式化后的状态附加到观察结果中；否则，模型可能会重复执行代码片段已经提交的棋步。

通过以下命令启用这些工具：

```bash
uv run assignment-play-chess --programmatic-tools
```

实现完成后，智能体应能够生成一段用于选择棋步的代码，并在棋局中走出该步棋。你可能仍会发现，下棋智能体没有充分利用可用工具选择好的棋步，而是经常直接使用 `play_move` 行动。为了赋予它更多结构和策略，我们将再次使用前面探索过的技能机制。

### 5. 加载并使用国际象棋技能

虽然运行 Python 代码的能力让智能体可以执行复杂计划，但智能体未必倾向于这样做。为了给它一个可以执行的具体策略，我们在 `tasks/chess-skills/select-move` 中提供了另一个技能。为了让模型使用它，你将为 `ChessAgent` 添加 `CodeAgent` 中的部分技能使用能力。由于工具执行机制略有不同，你需要在 `_invoke_skill(skills, arguments)` 中重新实现 `ChessAgent` 对 `invoke_skill` 工具的处理，仅在加载了技能时注册 `INVOKE_SKILL_TOOL`，并返回指定名称对应的完整技能内容。

> **TODO(3.5)**
> 解析参数，并返回指定名称对应的技能内容。如果出现类型不匹配或解析失败等问题，返回 <chess_error>{message}</chess_error>。

```bash
uv run assignment-play-chess \
  --programmatic-tools \
  --skills-path tasks/chess-skills \
  --trajectory artifacts/part3-python-skill-trajectory.json
```

运行轨迹必须展示：先调用 `invoke_skill`，随后执行 `run_python`，其中代码调用 `simulate_move` 进行搜索，并调用一次 `play_move` 提交棋步。仅阅读技能，然后每轮直接调用一次 `play_move`，不能证明这些工具协同工作。棋局不必结束，也不必获胜。

## 评分

本作业共 **100 分**。表中每一行独立评分；一次具有随机性的模型运行失败，不会影响与之无关的实现得分。

| 部分 | 评分标准 | 分值 | 证据 |
|---|---|---|---|
| 1 | 提示构建，以及有效的行动／观察历史 | 6 | 隐藏单元测试 |
| 1 | ReAct 生命周期、纯文本响应后的恢复、步数限制、清理、运行轨迹 | 6 | 隐藏单元测试 |
| 1 | 编程工具分发、可恢复错误、补丁提交 | 6 | 隐藏单元测试 |
| 1 | 国际象棋补丁可应用，并通过隐藏测试／回归测试 | 8 | 在全新测试环境中重放补丁 |
| 1 | 技能发现和 `invoke_skill` 行为 | 4 | 隐藏测试 |
| 2 | 压缩触发，以及模型生成的摘要 | 6 | 隐藏测试和运行轨迹 |
| 2 | 保留有效的原始指令，以及最近完整的工具步骤 | 6 | 隐藏测试和运行轨迹 |
| 2 | 可审计的压缩显著减少当前有效上下文 | 4 | 压缩事件和使用量 |
| 2 | 完整上下文与压缩上下文的 token 使用量分析报告 | 4 | 报告 |
| 2 | SWE-bench 补丁通过 FAIL_TO_PASS 和 PASS_TO_PASS | 8 | 补丁重放 |
| 3 | `play_move` schema 和注册 | 4 | 隐藏测试 |
| 3 | `play_move` 状态更新和可恢复错误 | 6 | 隐藏测试 |
| 3 | 基础国际象棋运行轨迹达到终局状态 | 4 | 运行轨迹和结果 |
| 3 | 完成四次运行的观察信息 A/B 实验 | 4 | 四份运行轨迹、四份结果 |
| 3 | 观察信息 A/B 实验报告 | 4 | 报告 |
| 3 | `simulate_move` 的无状态行为和错误处理 | 6 | 隐藏单元／集成测试 |
| 3 | `run_python` 沙箱执行、状态刷新、错误处理 | 6 | 使用沙箱替身的隐藏测试 |
| 3 | 技能运行轨迹结合技能、程序化搜索和实际走子 | 6 | 运行轨迹重放 |
| — | 提交内容完整、可解析且符合规则 | 2 | 压缩包验证 |
| | **总计** | **100** | |

评分器会重放补丁和提交的运行轨迹，不会发起新的 LLM 调用。证据缺失或不一致时，只会扣除受影响行的分数。本仓库不包含教师测试和参考补丁。

## 提交

提交一个 ZIP 压缩包，其中包含你在 `src/assignment/agent/` 下修改的文件，以及以下产物：

```text
artifacts/fix.patch
artifacts/part1-trajectory.json
artifacts/django__django-15368.patch
artifacts/django__django-15368-trajectory.json
artifacts/token-usage-analysis.md
artifacts/part3-trajectory.json
artifacts/game-result.json
artifacts/part3-no-legal-moves-deepseek.json
artifacts/part3-no-legal-moves-deepseek-result.json
artifacts/part3-legal-moves-deepseek.json
artifacts/part3-legal-moves-deepseek-result.json
artifacts/part3-no-legal-moves-gpt-oss.json
artifacts/part3-no-legal-moves-gpt-oss-result.json
artifacts/part3-legal-moves-gpt-oss.json
artifacts/part3-legal-moves-gpt-oss-result.json
artifacts/observation-experiment.md
artifacts/part3-python-skill-trajectory.json
```

仅当你修改了 `src/assignment/prompts.py` 时，才将其一并提交。**不要**提交凭据、`.env`、任务文件、测试、子模块内容或教师文件。ZIP 压缩包应包含 `src/` 和 `artifacts` 子文件夹，以及一个 `AI_USAGE.md` 文件。`AI_USAGE.md` 应详细说明你在本作业中使用任何 AI 技术的情况。列出使用过的所有工具，并清楚描述每种工具的使用方式。如果没有使用任何 AI 辅助，也请在该文件中声明。我们不会对提交的 `AI_USAGE.md` 文件评分，但会通过测验检查你对所提交代码的理解（具体安排将另行公布）。

[^1]: 在这类离线评估场景中，通常会把任务组织成用户请求的形式。更多示例可参考这些[文档](https://learn.microsoft.com/en-us/azure/foundry/openai/how-to/chatgpt?tabs=python-key%2Cdotnet-secure%2Cjavascript-secure&pivots=programming-language-python)。

[^2]: 服务商返回重复的 `call_0` ID 是有效的：应将每条工具观察结果与同一次助手行动中的调用匹配，不要假设 ID 在整份运行轨迹中全局唯一。

[^3]: `_play_move` 和其他工具被独立放在 `chess_tools.py` 中，以便在远程沙箱中执行这些工具。请遵循现有代码结构，正确使用 Modal 沙箱执行棋步。
