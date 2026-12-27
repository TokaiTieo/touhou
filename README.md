# 东方异变录（TouHou）

《东方异变录》是一款 Touhou Project 同人互动游戏。你可以在幻想乡调查异变、结伴出游、挑战符卡，或接入 AI，用自己的行动和台词续写故事。

当前版本：`v0.20.0`
存档结构：`V14`
运行平台：Windows

## 主要特性

- 十二章离线调查和角色支线，关键选择会改变下一次相遇。
- 风物志连接 20 处地点与 63 位托路人。进城的方向、报纸的落款、谁和谁合摊，都能改变下一趟旅行。
- 自由输入行动与台词，由 AI 生成连续剧情反馈。
- 单一幻想乡世界，包含地点、NPC 日程、世界书、事件和异变内容。
- Vue 3 游戏界面，支持流式对话、角色头像、地图、任务、状态与历史记录。
- NPC 长期记忆与本地语义召回，可结合近期对话和既往事件生成回应。
- 确定性的符卡、疲劳、伤势、灵力、成长、物品和声望结算。
- 关系发展、消息重写、回复评分、剧情分支和存档快照。
- 离屏 NPC 活动与延迟后果，让玩家行动持续影响世界。
- LangGraph Functional API 回合恢复，断线或解析中断时避免重复调用和重复结算。
- V1-V13 旧存档可自动、增量、幂等升级到 V14，并保留未知及自定义字段；旧记忆保留原文并标记归属未核实，明确纠错在回档时继续生效。人物协作模式默认关闭。
- 日常活动、人物实际计划、偏好赠礼、日历约定、事件生命周期和有来源的共同经历；高好感可触发性格化邀约与告白，不会自动确立恋爱关系。
- 完整剧情分块归档，近期窗口与长期历史分离，支持分页查找、完整导出和独立分支。手动备份时应复制完整数据目录（包含 `_history`），跨机器迁移推荐使用“导出角色”。
- 面向开发者的本地诊断、上下文预算、模型运行与恢复状态工具。

## 技术架构

| 层级 | 技术 |
| --- | --- |
| 前端 | Vue 3、原生 ES Modules、HTML/CSS |
| API | FastAPI、Pydantic、Uvicorn |
| AI | OpenAI 兼容客户端，默认连接 DeepSeek |
| 回合编排 | LangGraph Functional API、SQLite checkpoint |
| 桌面端 | pywebview、PyInstaller |
| 测试 | unittest、Playwright、内容 Schema 校验 |

回合中的规则、成长、关系、记忆、任务和世界后果先在内存中结算，再由 `TurnOrchestrator` 统一提交。角色 JSON 与任务 JSON 始终是正式游戏状态的唯一事实源；LangGraph checkpoint 仅用于恢复未完成回合。

游戏设置可选原流程、主持人检索增强、独立人物协作；默认原流程。协作支持每回合 0–6 名人物，逐人隔离上下文并独立展示回应。首版规则覆盖和自由叙事仍有边界，详见 [NPC 协作机制](docs/npc-agents-v14.md)。真实评测与发布验收进度见 [实施记录](docs/project-governor.md)。

## 第一次游玩

把测试包完整解压到可写目录，双击 `touhou.exe` 或 `启动touhou.bat`。不填 Key 也能走完十二章、结识同伴和进行符卡对决。

若记录卡写着「上次保存未完成」，先点 **恢复进度**。建角或旅行中途退出也能从这里继续。文件仍被占用时，请关闭占用存档的程序、检查磁盘空间，再点一次。不要删除存档内的 `_transactions` 文件夹。

第一次推荐选 **主线开局 → 退了两次的信**。在博丽神社采访灵梦，再去人间之里看门牌。核对两份证据，找出报道中多写的一句，最后决定把结果公开刊出还是悄悄寄回去。出刊后留意「花火之约」，做决定时采访了谁、怎样定稿，都会影响谁来赴约。

| 从哪里开始 | 可以做什么 | 之后会怎样 |
| --- | --- | --- |
| 探索开局 · 风物志 | 从两头进森林，给人指路、折图、试走 | 下次出门就能用上新路。回到路牌旁重逢，再去找另一张草图的主人 |
| 主线开局 · 明日勘误 | 每章选一条线索，实地取证和采访，按证据改稿 | 定稿推进原有异变。可从过刊赴约，在余墨花火中拍下日光或月影 |
| 提灯试玩 · 借一盏明天 | 选同行人，寻访线索，解灯河路线。可撤步、看提示或请人引路 | 没跟进的线索会变成来信。还能探索三种结局、回信和夜航 |
| 采音试玩 · 窗外有多远 | 点风铃或按 1–5 回奏，选下一站。静音也能看谱 | 五区采音后回到起点合奏。遇见声音的主人，还有当面回应 |
| 人物 → 同游手帖 | 邀约在场的伙伴，途中可绕路取景，记得看剩余时间 | 到站的回答决定后话由谁说。重逢后按寄景线索找实地、复原画面 |
| 人物 → 纸鸢会 | 看对手起势、选战术，决定第三幕如何收场 | 分出胜负或握手言和，分别有不同的人接过线轴。也可提前收手 |

标题页的四个故事入口都会新建并自动保存一份记录。想接着原来的角色玩，从记录卡片继续或点书签。进入游戏后，以上内容可以共用同一份存档。自选出身可从「创建新外来者」进入。

- **找下一步**　未连接 AI 且输入框为空时点「我的行程」，或按 `Ctrl+K` 搜索「我的行程」。也可以从人物栏的「异变手札」打开。行程列出此刻能做的事、下一站与还没赴的约。
- **找人**　打开「行旅图」，输入名字查看到达时的预计行踪，或按「故事」找一趟路上能完成的几件事。只查看地图不会推进时间。路上会耗时，错过对方可以原地等候 30 分钟再查。
- **试另一种选择**　在关键选择前点「记下此刻」。走完一条路线后，打开「⋯ → 时序分支快照」，勾选「只看手动节点」，在那一行点「创建分支」。原存档会保留。比如和灵梦到人间之里，买一节空课或买一张面具，随后找你的人会不同。
- **自由行动与对话**　需要可访问的模型服务。如未设本地 Key，游戏会尝试读取 `DEEPSEEK_API_KEY`。也可在设置中填写自己的 Key。自由对话可能产生费用。系统环境中的 Key 不会自动保存到磁盘，游戏内填写的 Key 由当前 Windows 用户加密保存在本机。

### 想看看同一个选择点能走出几条路？

1. 选 **风物志 → 探索开局**，署名后先点 **记下此刻**。从博丽神社直接进魔法之森，点开抵达页的风物。换一条路时，可先去雾雨魔法店，再从店里沿普通路进森林。
2. 点一张草图，给想帮的人留路牌。在行旅图按名字找她，当面交付。折图可撤步、看提示或直接接通。**穿风路**只需 15 分钟，仍计疲劳与夜间风险。**荫下路**要 30 分钟，路上不加疲劳和污染。异变本身的影响另算。
3. 在行旅图选有名字的新路走一趟。第二天起回到路牌旁，穿风路的朋友在 8–12 时值守，荫下路在 16–20 时。约会、同游和合摊会改变去处，以地图预计抵达时的人物为准。等候遇到异变会停下，可处理后再等。
4. 重逢后试试 **另一张草图**。当面找到当初没选的那个人，决定让普通路的哪个方向每趟快 15 分钟。要听到后话，记得顺着箭头走普通路。
5. 与朋友分茶，再按指定方向走新路送茶。茶席留在路牌旁或路的另一头，影响往后的恢复和住宿。还可以让两地的熟人合摊，赶到两人都在的摊前收合印。

想换一条时间线，从 **风物志 → 分路** 选手动节点，点「从这里分路」，取个新名字再进入。原档照常保留。两边都有风物后，从 **分路 → 两程并读** 手选另一本记录。这里仅展示两边都做到的步骤。不同的结果可以印成双景笺。

**两种 PNG 用途不同。** 双景笺只有画面和故事。标题页「导出角色」生成的图片含完整个人剧情与任务，适合私下备份，请勿公开传播。它不含手动节点，导入后会新建一份记录。若想保留时序，退出游戏后备份完整数据目录。手动节点与自动历史各保留最近 40 个。

同一份记录也能重玩。十二期报纸的不同定稿、提灯、同游、合奏与纸鸢的结局都会改变风物。旧路会保留，画册可翻看今昔。两种风物下都与托路人重逢，符合条件的地点会立起往返都省力的双面路牌。

### 从源码运行

在 Windows 上使用 Python 3.13 的虚拟环境（venv 或 Conda）和 Node.js 22。以下命令假设已激活项目环境。

```powershell
python -m pip install --upgrade pip
python -m pip install -r requirements-runtime.txt
npm ci
npm run vendor:vue
python -m backend.api
```

启动后访问 <http://127.0.0.1:8000>。首次使用仍可直接在前端设置 API Key。

## 本地配置

常用环境变量如下：

| 变量 | 默认值 | 用途 |
| --- | --- | --- |
| `DEEPSEEK_API_KEY` | 空 | 模型服务 API Key |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | OpenAI 兼容接口地址 |
| `DEEPSEEK_MODEL` | `deepseek-v4-flash` | 默认模型 |
| `APP_HOST` | `127.0.0.1` | 本地服务监听地址 |
| `APP_PORT` | `8000` | 本地服务端口 |
| `TOUHOU_DATA_DIR` | 自动选择 | 覆盖运行数据目录 |
| `TOUHOU_PORTABLE` | `0` | 设为 `1` 启用便携模式 |
| `TOUHOU_LANGGRAPH` | `1` | 设为 `0` 回退到直接模型调用路径 |

`.env`、本地加密 Key、运行时数据和存档均已列入 `.gitignore`，不得提交真实凭据。

## 存档位置

- Windows 发布版：`%LOCALAPPDATA%\TouHou`
- 便携模式：程序所在目录
- 源码开发模式：项目根目录下的 `worlds/world_touhou/sessions/`

在 EXE 同目录创建 `portable.flag`，或设置 `TOUHOU_PORTABLE=1`，即可启用便携模式。旧存档首次加载时会自动升级，并在迁移目录中保留原始备份与迁移报告。

## 测试

安装开发依赖并运行静态检查、Python 测试与浏览器回归。

```powershell
python -m pip install -r requirements-dev.txt
npm test
```

提交或发布前再运行完整质量检查，包含 Ruff 与离线叙事评测。

```powershell
npm run quality
npm run test:e2e
```

浏览器测试在本机临时目录与独立端口上运行，使用模拟 AI。默认优先用 Playwright Chromium，Windows 缺少该浏览器时会查找已安装的 Edge。可用 `PW_USE_MSEDGE=1` 指定 Edge，或用 `PW_USE_MSEDGE=0` 指定 Chromium（可通过 `npx playwright install chromium` 安装）。

GitHub Actions 在 Windows 上运行质量检查与浏览器测试，构建任务会继续检查不含玩家数据的安装包。

也可以分别执行：

```powershell
npm run check
npm run test:python
npm run test:e2e
python scripts/evaluate-turns.py
python scripts/benchmark-turn-workflow.py
python scripts/benchmark-travel.py
python scripts/playtest-journey.py
python scripts/playtest-waymarks.py
python scripts/playtest-seasons.py
```

`playtest-journey.py` 用临时角色走完同游、寄景、采音、灯路、纸鸢、十二章调查和十二次花火赴约。之后从最早的同游节点另开分支，检查新后话和原存档。它通过本地接口操作，使用模拟 AI，不运行浏览器。

`playtest-waymarks.py` 在临时记录中预置各风物的解锁条件，接着用真实游戏接口分别跑 172 条路线，检查 63 位托路人、两种折法、茶席和顺风签。`playtest-seasons.py` 从新角色开局，沿同一记录走完两轮十二章、送茶、赶集、双面路牌与 20 张顺风签，再导出、导入并继续行动。两者都在本机运行，不调用在线模型。

测试覆盖 Python/API、JavaScript 语法、内容 Schema 与引用、浏览器主流程、旧存档升级、回合幂等、故障恢复和发布版冒烟验证。

## 构建与打包

推荐使用统一入口（完整构建依赖见 `requirements-dev.txt`，前端依赖通过 `npm ci` 安装）：

```powershell
# 只读检查源码、根目录 EXE 和 ZIP 是否一致，不触发构建
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/release.ps1 -Mode Status
# 检查、构建、冒烟通过后替换根目录 EXE；不更新 ZIP
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/release.ps1 -Mode Exe
# 同上，并生成、解压验证后替换无存档测试 ZIP
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/release.ps1 -Mode Package
```

可选 `-CertificateThumbprint` 在冒烟之前签名。构建模式始终运行质量门禁及模拟 AI 浏览器回归；失败时不会把未验证候选替换为正式产物。EXE 与 ZIP 分别标记为 `current`、`outdated`、`unverified` 或 `missing`，构建后写入 `release/artifact-status.json`。只更新 EXE 不代表 ZIP 已更新，版本号一致也不能代替哈希验证，不设置文件大小门槛。

以下独立脚本仍可用于逐步排查：

安装完整构建依赖后，先生成不含玩家存档的世界资源，再构建 EXE：

```powershell
python -m pip install -r requirements-dev.txt
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/sync-release-worlds.ps1
python -m PyInstaller --noconfirm --clean api_release.spec
```

标识唯一来源为 `static/touhou-favicon.svg`。修改它后先运行 `npm run build:icons`，同步生成根目录 PNG、七种尺寸的 ICO 与资源校验清单；该命令需要本机 Edge（或通过 `TOUHOU_BROWSER` 指定已安装的 Playwright 浏览器通道）。EXE 显式使用 `static/touhou.ico`。

构建产物位于 `dist/touhou.exe`。如需代码签名，先按下方步骤签名，再执行最终隔离冒烟测试；签名会改变 EXE 哈希：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/smoke-exe.ps1 -ExePath .\dist\touhou.exe
Copy-Item -LiteralPath .\dist\touhou.exe -Destination .\touhou.exe -Force
```

验证通过并更新根目录 EXE 后，可生成不含 API Key、存档、日志和 checkpoint 的测试压缩包：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/package-test.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/verify-test-package.ps1
```

默认输出为 `release/touhou-test-package.zip`。
压缩包内含逐文件 `release-manifest.json`，旁边会生成 ZIP 自身的
`touhou-test-package.zip.manifest.json`，可用其中的 SHA-256 校验分发文件。

如已安装可信 Windows 代码签名证书，在构建后、最终冒烟测试前执行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/sign-release.ps1 `
  -CertificateThumbprint "你的证书指纹" -ExePath .\dist\touhou.exe
```

签名脚本会再次读取 Authenticode 状态，只有验证为 `Valid` 才成功结束。若验证后再次签名或修改 EXE，必须重新执行冒烟、复制、打包和 ZIP 验证，不能复用旧验证回执。

## 项目结构

```text
backend/          FastAPI 路由、领域服务、存档迁移与回合编排
js/vue/           Vue 应用、游戏界面、设置和开发者工具
js/ghost/         对话、地点、会话与游戏状态模块
css/              东方同人视觉样式与响应式布局
worlds/           幻想乡内容、地点、NPC、事件和世界书
prompts/          模型提示词与响应契约
avatars/          NPC 头像资源
content_schemas/  游戏内容 JSON Schema
scripts/          校验、评测、构建、打包与冒烟测试脚本
e2e/              Playwright 端到端测试
docs/             架构与迁移说明
```

## 隐私与安全

- 本地服务默认只监听 `127.0.0.1`，并使用本地会话令牌保护 API。
- 静态 HTTP 路由只允许 `js/`、`css/`、`avatars/` 和 `static/`；不会将项目根目录、`.env`、源码、日志或存档目录作为静态目录公开。旧 `/static/static/` 素材 URL 仅映射到素材目录。
- LangSmith/LangChain 云端追踪默认关闭，不上传提示词、回复或角色状态。
- checkpoint 位于本地 `runtime/`，成功提交后会清除对应回合数据。
- 脱敏诊断与测试分发包不包含 API Key、剧情原文或玩家存档；主动导出的反馈包包含角色快照和剧情记录，分享前应确认内容。
- 模型请求仍会发送到玩家配置的模型服务，请遵守对应服务的隐私政策。

## 更新记录

- 完整中文更新记录：[updatelog.md](updatelog.md)
- 版本摘要：[CHANGELOG.md](CHANGELOG.md)
- LangGraph 迁移说明：[docs/langgraph-migration.md](docs/langgraph-migration.md)
- V11 档案、备份与评测说明：[docs/long-play-v11.md](docs/long-play-v11.md)
- 回合恢复、历史索引与发布状态：[docs/reliability-v016.md](docs/reliability-v016.md)
- 人物归属、待核实记忆与 V12 纠错：[docs/npc-attribution-v12.md](docs/npc-attribution-v12.md)
- V13 日常、人物主动关系与兼容边界：[docs/life-simulation-v13.md](docs/life-simulation-v13.md)

## 同人说明

本项目是非官方 Touhou Project 同人作品，与原作官方不存在隶属或背书关系。相关原作名称、角色与设定归其各自权利人所有。

仓库当前未附带通用开源许可证；代码、文案与自制素材的使用及再分发权限以项目维护者的明确授权为准。
