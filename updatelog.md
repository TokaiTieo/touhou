# TouHou 更新日志

## 2026-12-28

### v0.20.0（风物志 · 两条入林路）

- 标题页多了一种离线开局。从博丽神社直进魔法之森，或先绕到雾雨魔法店。两次初见会留下不同的景色、托付和去处。
- 十二期报纸、提灯、寄景、合奏、纸鸢和四处初见，共有 20 处风物、43 枚风物印。63 位托路人各有自己的请求。亲手折出一条新路，试走后约好在路口再见。两种折法分别影响时间、消耗和朋友值守的时段。
- 让两位熟人合摊，选好下一处茶席，或去找另一张草图的主人。顺风签会让普通路的一个方向每趟省一刻钟。沿签第一次抵达时，听听另一位朋友的后话。
- 定稿改变后，已接的委托和旧路仍在。画册能对照今昔。在同一地点的两种风物下重逢，有机会一起立起双面路牌。
- 风物志里可从手动节点分路，也可选另一本记录并读。相同地点、相同步骤有了不同结果，就能印成双景笺。双景笺不带存档数据，导出角色图则包含私人剧情和任务。
- 行旅图列出普通路与新路分别抵达时的日程、消耗及即将回来的朋友。修复无人时把外出者显示在家里的问题。长局减少了重复的角色匹配与日程计算。
- Windows 版支持另存为。角色图保留完整导出内容，减少多余空白。短暂文件占用不再直接打断保存，持续占用时保留恢复记录。存档结构维持 V14，内容结构维持 V8。
- **Stage 1（稳定性、校验门禁与可靠性加固）**　修复 `tests/unit/test_desktop_instances.py` 全部 3 处 Ruff `B023` 并扩展 `package.json` `check:ruff` 覆盖 `backend`、`evaluate_narrative.py`、`tests`、`build_identity.py` 与 `scripts`；将 `js/vue/download-png.js` 的 Blob URL 回收延迟提升至 `60000ms` 并注册 `pagehide` 卸载清理，同时在 `backend/desktop_launcher.py` 中对 `ALLOW_DOWNLOADS` 做防御性读写与恢复；修复 `backend/services/npc_schedule_service.py` 在实时场景下仅对日程管理的规范角色抑制静态兜底、保留绑定规范地点/父区域/自定义子地点的自定义角色；在 `backend/world_manager.py` 将 `_finish_file_change` 重试退避扩展至 `(0.02, 0.05, 0.1, 0.2, 0.35)`（共 `720ms`）并支持 `unlink` 路径的 `WinError 5` 重试；将「风物志」（`waymarks` 全部 20 处地点、63 条路线与 63 位 NPC、`GOODS`/`SKETCHES`/`LETTERS`/`IMPRESSIONS`/`DUETS`/`BOOKS`/`KETTLES`/`NIGHTS`）接入纯标准库 `content_validation_service.py` 跨表校验门禁。
- **Stage 2（跨系统联动、缓存与诊断优化、离线入口信息架构重构与 E2E 分片/视觉基线）**
  - **「风物志」×「挚爱 / 挚友」高羁绊加成与合摊好感联动**　将 `resolve_bond_bonuses` 接入 `backend/services/waymarks/tea.py`（茶席/分茶）与 `backend/services/waymarks/lodging.py`（借宿预览与整夜/中断结算）：「挚友」/ `>=88` 已确认高羁绊获 `1x` 加成，「挚爱」（`>=96`）获 `2x` 加成，预览与服务端结算 100% 一致并在 `waymark-tea.js` / `waymark-inn.js` 呈现简洁羁绊说明；`backend/services/waymarks/market.py:stamp` 为两位摊主各增加 `+1` 好感（`风物志 · 两地小集`），保留 `operation_id` 幂等重放安全与「挚爱」好感锁定不降。
  - **分支重放缓存与账本时钟诊断**　在 `backend/services/waymarks/replay.py` 新增按 `(resolved_path, st_mtime_ns, st_size)` 索引的有界内存摘要缓存（返回深拷贝防泄漏，编辑/删除自动失效或逐出），避免重复请求 `GET /api/waymarks/branches` 重复解析整份快照与计算 SHA-256；在 `backend/services/waymarks/ledger.py` 区分「存档时钟早于风物志记录时间」与「记录字段损坏」，输出指向具体记录与字段的可操作诊断同时保持既有兼容契约。
  - **前端双景笺优化与多世界适配**　`js/vue/waymark-postcard.js` 单次加载并解析 `waymark-prints.svg`（缓存公共 `<defs>` 与木版图元），仅序列化公共 `<defs>` + 目标木版节点生成精简独立 SVG，保持精确 `1600×960` 输出与隐私剥离；`js/vue/waymark-parallel.js` 改用当前会话 `worldId`（仅在缺失时回退 `'world_touhou'`）。
  - **离线入口信息架构（「风物志」主视觉聚焦 +「更多离线手记」折叠抽屉）**　在标题页、游戏内顶栏 HUD 与行程手札中将「风物志」置顶为主推荐入口，其余离线玩法收纳于默认折叠的「更多离线手记」抽屉，完善 `aria-expanded` / `aria-controls` / `Escape` 焦点回收及昼夜模式 WCAG AA 对比度。
  - **视觉 E2E 拆分、Linux 基线、E2E 分片与 4 项跨系统回归覆盖**　将 `e2e/visual.spec.mjs` 独立至 `npm run test:e2e:visual` 并补齐 `*-linux.png` 视觉基线（保留全部 `*-win32.png` 不动）；在 `package.json` 新增 `test:e2e:core`、`test:e2e:waymarks`、`test:e2e:visual` 分片脚本；新增 `tests/integration/test_river_stage2_cross_system.py` 与 `e2e/stage2-river-integration.spec.mjs`，完整覆盖 40 小时等候跨越异变倒计时归零、风物志 1x/2x 高羁绊与合摊好感、自定义 NPC 实时名册与延迟 PNG 回收/精简木版明信片链路。
- **Phase 3A（轻量架构稳固：可组合行旅修正管线与零依赖 CSS 合并构建）**
  - **可组合行旅修正管线（`backend/services/travel_modifiers.py`）**　将 `backend/services/world_economy_service.py` 中分散的「风物志」近路/遮荫结界、顺风签、两地小集合印、同游歇脚点、新风物发现、路牌顺路减疲、夜路污染与祭典横幅等行旅钩子抽离为按阶段（`quote`/`cost`/`arrive`）有序执行的 `TravelModifierPipeline`（零数值/文案/存档变更，为 Phase 3B 同行伙伴与异变路况修正器提供独立扩展点），并新增 `tests/unit/test_travel_modifiers.py`。
  - **消除 26 次 CSS `@import` 瀑布流（`scripts/build-css.mjs`）**　新增零外部依赖的确定性 CSS 合并脚本，将 `css/vue-game.css` 及其全部 24 个 `css/components/*.css` 按原层叠顺序合并为单文件 `css/vue-game.bundle.css`（支持相对 `url(...)` 路径重写与循环导入检测），`index.html` 切换加载合并产物（页面加载仅 1 次主样式请求、0 次 `css/components/` 级联 `@import`），并将 `node scripts/build-css.mjs --check` 接入 `npm run check:css` 与 `npm run quality`；零像素视觉漂移（直接通过既有 Linux 视觉基线）并新增 `tests/unit/test_css_bundle.py` 与 `e2e/phase3a-css-bundle.spec.mjs`。
- **Phase 3B（「挚爱 / 挚友」结伴同行、主线异变 × 风物志双向因果与 AI 动态记忆相关性召回）**
  - **「挚爱 / 挚友」结伴同行与专属回响（`companion_service.py`、`routes/companion.py`、`CompanionTravelModifier`）**　支持当面邀请在场的「挚友」（`1x`，好感 `>=88` 或已确认高羁绊）或「挚爱」（`2x`，`>=96`）作为唯一活跃同行伙伴（随时可暂别或切换，服务端严格校验实时羁绊、边界冷却与在场名册，严格 Pydantic `extra="forbid"`、乐观锁与 `operation_id` 幂等重放，保持 `save_schema: 14` 与 V8–V14 旧档无损兼容）；在 `TravelModifierPipeline` 注册 `CompanionTravelModifier`，按 `resolve_bond_bonuses` 1x/2x 减免旅途疲劳（`-1`/`-2`，非负保底）与异变污染（`-1`/`-2`）并实现报价/执行 100% 一致，行旅后同行伙伴随队留在目的地名册并在共修近路/风物故地/住所抵达时触发专属「挚爱回响」，同步接入 `waymarks/tea.py`、`waymarks/lodging.py`、`NpcPanel` 与 `AtlasDialog`。
  - **主线异变 × 离线风物双向因果（`incident_waymark_bridge.py`、`IncidentTravelModifier`）**　在 `TravelModifierPipeline` 注册 `IncidentTravelModifier`，对受活跃异变波及的起点/终点给出服务端权威路况提示与污染压力（`advisory` / `elevated` / `severe` 100% 报价与执行一致，可被「风物志」荫下路、赶集车或结伴同行清晰缓冲），并在 `waymarks` 茶席/借宿/内页呈现异变氛围与平息后的安宁回声；完成风物志重逢、立牌、合摊收印、分茶/饮茶或铺通近路等里程碑时，零 API Key 即可幂等浮现区域主线异变线索（永不重复发放、不跳过终局）并在风物志内页展示可直达《明日勘误》的线索提示卡。
  - **AI 动态记忆相关性召回（`offline_context_bridge.py`）**　升级离线记忆桥接为四层相关性评分召回（1. 当前同行伙伴与共行足迹；2. 在场 NPC 的共享风物与羁绊；3. 当前地点活跃异变、离线浮现线索与本地风物；4. 通用近期里程碑兜底），采用确定性排序与字符预算上限，100% 保持静态 KV 前缀零改动（`evaluate_narrative.py` 5/5、`--multi-turn` 6/6、`prefix_cache_hit_rate: 1.0`），并补齐单元、集成与实时 Chrome Playwright 回归测试（`test_phase3b_companion_and_incident.py`、`test_phase3b_companion_and_incident_loop.py`、`e2e/phase3b-companion-incident.spec.mjs`）。

## 2026-12-23

### v0.19.4（究极羁绊「挚爱」与 1x/2x 玩法加成、零素材场景与天象环境音、本地 BGM 管理、全员 94/94 设定补完与离线-AI 记忆闭环）

- **究极羁绊「挚爱」与「终极誓约」解锁链路（含好感锁定不降）**　在 `backend/services/relationship_service.py`、`relationship_policy_service.py`、`relationship_dynamics_service.py`、`life_simulation_service.py` 与 `backend/routes/records.py`（新增 `propose_vow` 指令）中实现位于 `>=88`「挚友」之上的究极羁绊阶段「挚爱」：严格坚守未确认不自动恋爱边界（高好感绝不跳过确认），需先确立「伴侣」（或旧档已确认「道侣」）且好感 `>=96`、恋爱边界未关闭、心情及冷却满足条件，经由显式「终极誓约」（`kind="vow"`）并获接受（界面或明确文本回应）后晋升 `status="beloved"`、`bond_tier=3`、`stage="挚爱"`；一旦进入活跃「挚爱」，好感度即永久锁定不降（任何负向增减、冷淡/敌对/低阶 AI 态度文本、冷却惩罚或维度负向重算均自动钳制为 `max(new_score, old_score, 96)` 且实报 `delta = 0`，正向提升如 `96 → 98 → 100` 持续抬高保底下限；仅玩家主动通过「保持朋友」解除恋爱后才退出「挚爱」并恢复常规增减，其余「挚友/恋人/伴侣」阶段衰减逻辑不变），写入幂等图鉴里程碑 `top_bond:挚爱`（`codex_service.py`）与动态叙事提示 `【究极羁绊·挚爱（此生挚爱·双倍羁绊·好感锁定不降）】`（零静态 KV 前缀改动），同时保持 `save_schema: 14`、`content_schema: 8` 及 V8–V14 旧档平滑兼容（`save_migrations.py`、`character_view_service.py`）。
- **统一 1x（「挚友」）/ 2x（「挚爱」）四大核心玩法加成与界面表现**　以 `bond_tier_multiplier()` / `resolve_bond_bonuses()` 作为唯一数值真源，为「挚友」及 `>=88` 已确认「恋人/伴侣/道侣」提供 `1x` 加成、为「挚爱」提供精准 `2x` 加成（取最优不重复叠加，主动解除关系平滑回落）：① 符卡盟友援护（`game_rules.py`、`kites/combat.py`、`kites/meeting.py`）优先「挚爱」，中段优势 `10.0` vs `16.0`、终符加成 `+8.0` vs `+16.0`、中段疲劳 `2` vs `1`、败北零受伤，且援护次数提升至 `2` 次/场（同步维护 `ally_assist_count`/`ally_assist_limit` 与向后兼容 `ally_assist_used`）；② 休憩恢复疲劳 `-25` vs `-32`（基线 `-18`）；③ 结界共鸣回升 `+3` vs `+6`/回合；④ 异变调查协同 `+4%` vs `+8%`（`incident_service.py`、`turn_resolution_service.py`）。前端在 `game-screen.js`、`game-dialogs.js`、`life-panel.js`、`dialog-actions.js`、`kite-dialog.js` 与 `css/vue-game.css` 中补齐 `.is-bond-ultimate` 头像双环、`.th-high-bond-badge.is-ultimate` 与 `.th-bond-lock-pill`（「好感锁定不降」）昼夜 WCAG AA 徽标、1x/2x 加成摘要、「终极誓约」缔结按钮及 `2/2`「挚爱援护」对决 HUD，并配齐回归测试与实时 Playwright E2E 校验。
- **零素材 Web Audio 场景与天象环境音**　在 `js/ghost/ui/audio.js` 内置纯程序合成的 20 地点环境声景（神社山风与风铃、竹林清风、红魔馆壁炉与钟摆、人间之里微风与远钟、雾之湖林涛、冥界梵音、深谷地鸣），叠加雨/雪/雾/夜色实时调制；严格遵守浏览器自动播放策略（手势延迟解锁、无头环境静默降级、场景切换/静音/退回标题零节点与定时器泄漏），并在 `localStorage` 独立保存环境音开关与音量。
- **设置中心 Tab 3 本地 BGM 管理与场景绑定**　在 `js/vue/settings-dialog.js` 与 `css/app.css` 的「界面与无障碍」标签页新增「场景环境音与本地 BGM」面板，对接 `/api/bgm/manifest`（并新增严格白名单 `.mp3/.ogg/.wav/.flac/.m4a`、路径隔离、25 MB 流式上限与原子写入的 `POST /api/bgm/upload` 与 `DELETE /api/bgm/{filename}` 接口），支持曲库刷新、试听/停止、用户曲目上传删除及按场景/全局默认的持久绑定（未绑定或曲目不可用时自动无缝回退至环境音），兼顾昼夜模式 WCAG AA 对比度与移动端布局。
- **v0.19.4 正式发布元数据同步**　同步更新 `version.json`、`package.json`、`package-lock.json`、`README.md`、`玩前必读.txt`、`CHANGELOG.md` 与 `updatelog.md` 至 `v0.19.4`，严格保持 `save_schema: 14`、`content_schema: 8` 及 V8–V14 存档向后兼容。

### v0.19.4 Stage A2（全员 94/94 性格癖好与示范口吻、49 位角色个人事件扩容与 12 异变三段线索/80% 升级节拍）

- **全员 94/94 `npc_traits` 补全**　在 `worlds/world_touhou/life_content.json` 补齐剩余 50 位角色的偏好标签、厌恶标签、社交风格与日常需求，实现全阵容 94/94 覆盖，全部标签均与 `item_effects.py` 可达物品体系对齐。
- **全员 94/94 角色示范口吻（`sample_lines`）与低开销动态选择性注入**　为 `worlds/world_touhou/npcs/npc_index.json` 全部 94 位角色写入 3 句贴合原作人设的中文口癖锚点（并升级 `npc_content_service.py` 自动回填版本至 `5` 及 `content_schemas/npcs.schema.json`）；在 `turn_context_service.py`、`routes/ghost.py`、`agent_scheduler.py` 与 `agent_context_service.py` 中仅针对当前场景焦点角色动态注入（每人 `<= 2` 句、`< 80` tokens 且设多角色总上限），静态 KV 缓存前缀 100% 字节不变。
- **`personal_events` 20 → 49 位角色（98 个双阶段个人事件）**　在 `worlds/world_touhou/events.json` 补齐地狱、魔法之森三妖精、月兔、依神姐妹、三途河畔、灵长园、草根妖怪以及命莲寺、神灵庙、虹龙洞、刚欲同盟等留白阵营，所有地点与日常活动引用均经跨表校验。
- **12 异变结构化三段线索（与《明日勘误》同步）与 80% 倒计时升级节拍**　为 `worlds/world_touhou/incidents.json` 全部 12 场异变补齐 3 条结构化线索 `clues` 及 `escalation_beat`（80% 威胁阈值触发天气异象与紧急角色来信）；在 `incident_service.py`、`press/journey.py`、`world_economy_service.py` 与 `story_summary_service.py` 中实现与离线《明日勘误》里程碑的零重复同步、每轮异变至多触发一次的幂等升级节拍、动态叙事导演提示及旧版 V8–V14 存档无缝兼容；同步在 `backend/routes/producer.py` 的好感设置接口补充返回 `relationship_progress`，并将全部 Stage A2 覆盖率门禁接入纯标准库 `scripts/validate-content.py`。

### v0.19.4 Stage A1（五大离线记忆与纪念信物闭环、`.th-duel-hud` 盟友援护与最高羁绊「挚友」修复）

- **五大离线玩法 → `npc_memories` 幂等长期记忆与纪念信物闭环**　在 `backend/services/npc_memory_service.py` 新增基于 `source_event_id` 的跨热区/归档区去重机制，并新增共用模块 `backend/services/offline_memory_keepsakes.py`；为全部五大离线子系统（`press` 采访与刊印、`lantern` 雾湖渡口/结局/回信与 canon 信物、`soundwalk` 采音留声与五区合奏、`outings` 同游完成与后话重逢、`kites` 三幕决胜/谈和与交线）补齐结构化长期记忆写入与幂等纪念信物发放，确保重复游玩不产生重复记忆与重复物品，并可由 `memory_retrieval.py` 在 AI 模式下自然召回，静态 KV 缓存前缀保持 100% 字节不变。
- **`.th-duel-hud` 盟友援护可视化与一键触发**　修复 `backend/services/game_rules.py` 中 `active_duel.eligible_ally` 的逐回合同步（盟友离场或援护已用时即时清空）；在 `js/vue/game-screen.js`、`js/vue/kite-journal.js` 与 `css/vue-game.css` 中于 `.th-duel-hud` 呈现可援护盟友徽标与防连击、无障碍、移动端友好的「盟友援护」一键按钮，兼容 AI 与离线纸鸢会对决流程。
- **修复 `>=88` 重复「亲密」阶段并补齐高羁绊回报**　修复 `backend/services/relationship_service.py` 中 `70–87` 与 `>=88` 均返回「亲密」的问题（`70–87` 保持「亲密」，`>=88` 独立为「挚友」，严守未确认不自动恋爱的边界）；在 `relationship_dynamics_service.py` 补齐最高羁绊动态叙事提示、里程碑徽标「莫逆之交」与解锁说明，在角色档案/羁绊面板与头像环同步展现，并对旧版 V8–V14 存档实现零结构破坏的平滑兼容（维持 `save_schema: 14`、`content_schema: 8`）。

## 2026-12-21

### v0.19.3（全模式流式输出、四标签设置中心与自适应「幻想乡手账」导航）

- **协作 / 检索模式全流式输出与无损回退**　`backend/services/agent_scheduler.py` 将 `collaborative` 模式改为 `asyncio.as_completed` 并发结算并逐条实时推送 `agent_event`，配合主持人和 `retrieval` 检索模式的阶段状态与逐字流式叙事；`backend/services/ai_service.py` 与 `ai_provider_service.py` 新增 `stream` 能力自动回退与客户端断开联动取消；前端 `js/vue/agent-results.js`、`js/ghost/modules/chat.js` 与 `js/ghost/modules/dialogue.js` 实时渲染人物回应并在中断或报错时自动清理未提交气泡。
- **统一四标签设置中心**　升级 `js/vue/settings-dialog.js` 为支持键盘导航的四标签设置中心（`AI 模型与服务`、`叙事与体验`、`界面与无障碍`、`存档与诊断`），接入 `GET /api/ghost/provider/presets`（7 个 BYOK 预设 + 自定义兼容服务）、本地 Ollama/LM Studio 零 Key 一键切换、结构化连接探测诊断、KV 前缀缓存命中遥测、主题与手账密度切换、快捷 PNG/JSON 存档导出与架构版本摘要。
- **自适应 API Key 导航（「幻想乡手账」）**　根据统一就绪状态 `ai_ready`（及「界面与无障碍」中的手动覆写）自动切换：未配置 AI 时平铺展示五大离线玩法入口（明日勘误 / 灯路 / 采音帖 / 同游手帖 / 纸鸢会）；配置 API Key 或本地免密钥模型后实时折叠为顶栏可展开的「幻想乡手账」菜单，聚焦自由 AI 叙事，且所有离线入口仍保持一键可达与活跃状态提示。保留 V14 存档结构与 V8 内容结构。

### v0.19.3 Stage 1（AI 前缀缓存固定、多服务商 BYOK 与本地零 Key、路由事件循环解阻塞、1v1 纯动作输入与离线见闻桥接）

- **静态前缀 KV 缓存固定与命中观测**　`backend/services/context_budget_service.py` 将 `world_setting` 固定为 `STATIC_PREFIX_SECTIONS`，使其独立于动态记忆与历史增长并保持跨回合字节一致；`backend/services/agent_scheduler.py` 将 `gm_directive` 移入动态 JSON 负载以固定协作/检索主持人静态前缀；`backend/services/ai_service.py` 与 `backend/services/ai_diagnostics_service.py` 统一提取 OpenAI / DeepSeek / Anthropic / Gemini 四种前缀缓存字段，暴露 `cached_tokens`、`cache_hit_ratio`、`last_cached_tokens` 与 `last_cache_hit_ratio`。
- **多服务商 BYOK 预设、本地零 Key 与能力自动回退**　`backend/services/ai_provider_service.py` 新增 7 个规范服务商预设（DeepSeek / OpenAI / OpenRouter / Google Gemini / 硅基流动 / Ollama 本地 / LM Studio 本地）及自定义兼容服务，并提供 `GET /api/ghost/provider/presets` 与统一就绪标记 `ai_ready`；支持本机/局域网端点零 API Key 运行并通过请求钩子移除空 `Authorization` 头；`ai_service.py` 对 400/422 不支持参数（`response_format`、`extra_body`、`stream_options`）自动回退并按 `(base_url, model)` 缓存能力提示；`POST /api/ghost/test_ai_with_key` 返回脱敏的结构化错误码（`local_unreachable`、`authentication`、`model`、`rate_limit`、`timeout` 等）。
- **FastAPI 事件循环解阻塞**　将 `backend/routes/` 下 60 个无 `await` 的同步阻塞 `async def` 路由处理器（及 `system.py` 静态资产处理器）转为 `def` 交由工作线程池执行；增强 `@serialize_character_access` 对同步处理器自动走 `asyncio.to_thread`，并为 `journal_actions.py` 与 `lantern.py` 的提交后读盘补齐 `asyncio.to_thread`；新增 AST 回归测试防止同步阻塞 `async def` 路由回退。
- **1v1 纯动作输入与离线到 AI 动态上下文桥接**　修复 `js/ghost/modules/chat.js` 在 1v1 对话中拦截纯动作输入（如 `*敲了敲门*`、`递上一杯茶`）的问题，同时保留空白提交拦截；新增 `backend/services/offline_context_bridge.py`，将五大离线子系统（`press`、`lantern_trail`、`soundwalk`、`outings`、`kites`）的当前进度以确定性、定长摘要仅注入动态回合上下文，对无离线进度的 V8–V14 存档返回空串零开销。

### v0.19.3 Stage 0（工程收口、离线子系统跨表校验与 E2E 分层）

- **存档书签与路由导出收口**　`backend/world_manager.py`（`_story_bookmarks`）为 `outings` 补齐与其他离线子系统一致的 `try/except` 容错与抑制错误记录；`backend/routes/__init__.py` 在 `__all__` 中补全 `outings_router` 与 `soundwalk_router`。
- **五大离线子系统跨表内容校验**　`backend/services/content_validation_service.py` 新增纯标准库 `_validate_offline_subsystems()`，在 `scripts/validate-content.py` 中对 `press`、`lantern`、`soundwalk`、`outings`、`kites` 全部引用的 NPC、规范地点、异变与解决路径、渡河图谱索引、同行人及寄景卡片做自动跨表校验。
- **契约测试、静态检查与 E2E 分层**　`tests/unit/test_api_contract.py` 扩展支持文件内变量绑定与模板拼接接口（补齐 `kites`、`press/photo` 与 `list_characters` 的契约覆盖）；清零 `tests/` 与 `scripts/` 全部 12 处 Ruff 告警；`package.json` 在保留完整 `test:e2e` 的基础上新增快速冒烟脚本 `test:e2e:smoke`；新增 `tests/regression/test_v0193_stage0_hygiene.py`。

### v0.19.2 测试版

- **接续进度**　采访、取证或校样后再次打开同一角色，不会因数字格式变化让另一窗口的选择过期。新角色建档时就对齐任务，首次结案可正常领取奖励，旧档已结案的奖励不会重复发放。
- **标题页**　鼠标停在「继续异变」或「恢复进度」上时，按钮文字保持清晰。用 Tab 切换时，「创建新外来者」、继续和恢复按钮都会显示焦点框。

### v0.19.1 测试版

- **上次保存未完成**　建角或旅行写到一半时，标题页可以显示「恢复进度」。先浏览不会改档，点击后再补齐角色和任务。文件连续被占用时保留原记录，解锁后可以重试。
- **人物转换**　待恢复的记录不会作为转换目标。写入全局名册需要手动勾选。
- **Windows 验证**　修复西文管道输出中文评测时的错误。补充真实文件占用测试和宋体显示对照，保留楷体原图。

### v0.19.0 测试版

- **从一封退信开始**　《明日勘误》把十二章异变串成十二期调查。每期可选两条线索，采访和取证可以换顺序。公开报道或写封私信，会改变平息异变的方式、后续邀约及《余墨花火》的取景对象。
- **从同伴的路上找故事**　《借一盏明天》可选同行人和路线，未跟进的线索还会来信。《窗外有多远》把五个地区的声音收进合奏，支持静音跟谱。另有六位同伴的「同游手帖」，回答决定后话由谁接续，收到寄景后可以回实地复原画面。
- **从一次交手到下一次见面**　「纸鸢会」沿用符卡、灵力、伤势和时间规则。三幕交手后，分出胜负与握手言和会把线轴交给不同的人。
- **行程与重玩**　离线也能从「我的行程」、行旅图和存档书签继续。重要选择旁可「记下此刻」。新手动节点与自动历史各保留最近 40 个，支持另开分支。当前窗口的草稿按角色和时间线区分。
- **可靠性**　修复背包堆叠、战斗识别、NPC 日程、救护、重复提交、分支重试和桌面启动问题。优化长存档重复写入与多人同场查询。保留原有自由输入、AI 叙事和 V14 存档兼容。

## 2026-12-17

### Round 5 全量深度审计与四阶段修复（Stage 1 `U1–U5` · Stage 2 `P0` · Stage 3 `P1` · Stage 4 `P2`）

### Round 5 Stage 4（P2：L1–L11）：11 项低危体验、桌面启动与内容规范收口
- **前端体验与布局打磨（L1–L3）**：
  - **L1**：`js/ghost/modules/chat.js`（`callAIAndRespond`）返回布尔成功态，`js/vue/game-screen.js`（`describeArrival`）在 AI 调用失败或中止时恢复 `arrivalCard.described = false`，不再永久禁用「环顾四周」按钮。
  - **L2**：`js/vue/life-panel.js` 空态判断同时检查 `!(agent?.pending?.length)`，避免在存在待处理邀约/赠礼时同时显示「尚无待回应的心意」。
  - **L3**：`js/vue/game-screen.js` 与 `js/vue/life-panel.js` 改用总分钟四舍五入进位（彻底杜绝 `8:60` 越界显示），`css/vue-game.css` 为 `.th-loadout-bar` 补齐 `grid-column: 1 / -1` 占满底栏双列网格。
- **后端健壮性与桌面启动（L4–L8）**：
  - **L4**：`backend/services/snapshot_service.py`（`build_restored_state`）先 `.strip()` 再回退默认分支名，空白 `branch_name` 不再生成空名称 `critical` 健康度存档。
  - **L5**：`backend/routes/records.py`（`GET /api/ghost/snapshots`）改为严格只读，不再在无锁 GET 请求中自动落盘写快照。
  - **L6**：`backend/world_manager.py` 新增 `_parse_content_version()` 统一兼容整数、浮点与 `"1.0"`/`"2.3.4"` 语义化版本字符串，`_merge_bundled_content` 不再抛 `ValueError`。
  - **L7**：`backend/desktop_launcher.py` 在 Linux/macOS 接入 `fcntl.flock` 文件单实例锁（严格兼容 Windows 导入），并新增 `_reserve_port_socket()` 预绑定套接字传入 `uvicorn.Server.run(sockets=[...])` 消除端口探活 TOCTOU 竞态。
  - **L8**：`backend/services/ai_provider_service.py`（`normalize_models`）在首轮校验中即拦截 `current_model` 的控制字符与超长（>160）输入。
- **玩法与内容收口（L9–L11）**：
  - **L9**：`backend/services/world_economy_service.py`（`custom_gift`）在扣费与写入前校验目标角色存在于内置名册或存档 `custom_npcs`，拒绝不存在的幽灵 NPC 名。
  - **L10**：`backend/routes/character.py`（`convert_to_npc_endpoint`）将当前场景名解析为规范 `loc_*` ID 后写入 `location_id`，确保全局转化后仍 100% 通过 `scripts/validate-content.py`。
  - **L11**：`backend/routes/ghost.py`（`GM_MODE_PROMPT`）修正 JSON 示例字面双大括号 `{{...}}`，并清理 `relationship_policy_service.CLEARLY_ADULT_NPCS`（移除名册外旧名 `茨木华扇`/`霍青娥`）与 `item_effects.PREFERENCES`（移除冗余非规范别名键）。
- **专项回归验证**：新增 `tests/regression/test_round5_p2_fixes.py` 全量覆盖 L1–L11（Windows Python 3.13 兼容）。

### Round 5 Stage 3（P1：M1–M24 + Stage 2 两项收口）：24 项中危缺陷全量修复
- **前端体验与状态同步（M1–M7）**：
  - **M1**：`js/ghost/ui/audio.js` 新增 `readVolumePref()` 在空值检查后解析音量，新用户不再因 `Number(null) === 0` 默认静音。
  - **M2**：`js/ghost/modules/dialogue.js` 在开始/结束对话与观察场景后回填服务端 `message_id` 与 `message_index`，删除操作真实落盘。
  - **M3**：`js/ghost/modules/world.js` 跟踪并取消 API Key 提示定时器，且在已有弹窗或游戏视图中不再抢占界面。
  - **M4**：`js/vue/settings-dialog.js` 注册 `onBeforeUnmount` 清理保存成功自动关闭定时器，防止误关后续弹窗。
  - **M5**：`js/vue/game-dialogs.js` 为羁绊标签页拆分独立 `promiseMessage` / `customNpcMessage`，不再向符卡页串位报错。
  - **M6**：`js/vue/producer-console.js` 数值字段拦截 `NaN`/空值输入，复活同步重置 `isDead` 与输入框，好感/资源变更即时刷新主界面。
  - **M7**：`js/vue/game-screen.js` 在异变快捷动作与战败救护返回新场景时同步写入 `sessionStorage['ghost_current_scene']` 并刷新信息栏。
- **后端健壮性、制作人后台与打包一致性（M8–M16 + Stage 2 收口 1）**：
  - **Stage 2 收口 1**：`backend/world_manager.py` 移除 `CorruptSaveError` 后不可达的冗余 `raise ValueError`。
  - **M8**：`backend/services/storage_paths.py` 对标识符增加 128 UTF-8 字节上限，超长 ID 稳定返回 HTTP 400 而非 `Errno 36` 500。
  - **M9**：`backend/routes/records.py` 导入角色前严格校验与规范化 `tasks_export` 及 `priority`（拦截 `None`/非法类型返回 422）。
  - **M10**：`backend/services/content_validation_service.py`、`backend/routes/producer.py` 与 `backend/world_manager.py` 守卫数组非对象项、校验记忆 `tags` 类型，并将制作人内容覆写清单持久化至运行期备份目录，彻底防止官方内容同步复活已删条目。
  - **M11**：`backend/services/turn_workflow.py` GC 溢出淘汰排除 `status != 'running'`，保护长耗时运行中回合。
  - **M12**：`backend/services/character_commands.py` 与 `backend/routes/character.py` 将 `turn_coordinator` 锁超时统一映射为 HTTP 409。
  - **M13**：`backend/services/codex_service.py` 加载图鉴时清洗损坏嵌套的 `solved_incidents`/`learned_spellcards`/`bond_milestones`/列表项，避免统计 500。
  - **M14**：`backend/routes/character.py` 角色转 NPC 补齐 40 名上限与去重、损坏 `npc_index.json` 422 守卫、`_migrations`/`_upgrades` 目录清理与孤儿历史分片 GC。
  - **M15**：`backend/config.py` 在显式设置 `TOUHOU_DATA_DIR` 时跳过冻结目录迁移，避免误拷贝旧 `.env` 或世界数据。
  - **M16**：`build_identity.py`、`scripts/sync-release-worlds.ps1` 与 `scripts/build-release.py` 统一忽略/拦截运行期脏文件（`profile_codex.json`、点文件、`*.sqlite3*`、`__pycache__`），对齐 `--mode onefile` 默认值并在打包前写入 `build_identity.json`。
- **玩法系统、内容规范化与检索编排（M17–M24 + Stage 2 收口 2）**：
  - **Stage 2 收口 2**：`backend/services/npc_attribution_service.py` 使用平衡括号解包 `（动作：...）` 前缀，避免动作内嵌括号截断后续 NPC 名称。
  - **M17**：`backend/services/progression_service.py` 将 `BOSS_DERIVED_SPELLCARDS` 键规范为 `蕾米莉亚`/`芙兰朵露`/`帕秋莉`，并在 `maybe_learn_boss_spellcard()` 中先规范化别名。
  - **M18**：`backend/services/relationship_dynamics_service.py` 接受邀约或告白时立即写入 `bond_tier`（好感 ≥ 75 升至 2 阶），激活羁绊路线加成。
  - **M19**：`backend/services/npc_schedule_service.py` 与 `npc_simulation_service.py` 新增 `resolve_location_name()` 杜绝 `loc_*` 内部 ID 泄漏，并在 `worlds/world_touhou/npc_schedules.json` 补全全部 14 名未排班 NPC（94/94 全覆盖）。
  - **M20**：`backend/services/item_effects.py` 补齐 `花`/`茶点`/`研究笔记`/`食材`/`喧闹`/`粗劣` 标签与品质映射，实现 `life_content.json` 人物喜好/厌恶/需求 100% 可达。
  - **M21**：`backend/services/life_simulation_service.py` 异地提及活动不再覆盖 AI 叙事与耗时，产物入包强制校验 `capacity` 且以 `int` 存储数量。
  - **M22**：`agent_contracts.py`、`agent_scheduler.py`、`npc_agent_runtime.py` 与 `turn_orchestrator.py` 为检索模式对话补齐 `exit_dialogue`（校验 `DialogueTurnResult`）并在对话返回中保留 `time_cost`/`rule_resolution`/`progression_notifications`/`bond_perk_notes`/`spellcard_mastery_delta`。
  - **M23**：`progression_service.py` 批量使用物品按 `quantity` 多次生效并同步 `energy_state`，`world_economy_service.py` 赛钱祈愿声望钳位至 `[-100, 100]` 并将 `tainted_hanyou` 出身声望修正为规范势力 `红魔馆周边`。
  - **M24**：`backend/routes/ghost.py` 传入预算裁剪后的 `context_sections["world_setting"]`，`events.json` 补全 `pe_yukari_2`/`pe_koishi_2` 的 `activity_id`，`content_validation_service.py` 新增 5 项零第三方依赖跨表校验（日程覆盖、物品标签可达性、Boss 符卡规范名、出身势力规范名、事件必填 `activity_id`）。
- **专项回归验证**：新增 `tests/regression/test_round5_p1_fixes.py` 全量覆盖全部 24 项 P1 修复与 2 项 Stage 2 收口（Windows Python 3.13 兼容）。

### Round 5 Stage 2（P0：C1–C4、H1–H17）：21 项关键与高危缺陷全量修复
- **Critical 缺陷全清（C1–C4）**：
  - **C1**：`backend/services/npc_attribution_service.py` 在 `interaction_targets()` 中解包 `/environment_interact` 动作前缀 `（动作：...）"..."`，恢复环境互动回合的显式对象归因、好感更新、自动记忆、边界观察与 NPC 主动性。
  - **C2**：`backend/services/conversation_archive_service.py` 以 `utf-8-sig` 读取引用存档且扫描全部顶层 `*.json`（不再跳过 `*_tasks` 结尾角色 ID），`backend/routes/records.py`（`storage_info`）按真实边车判定统计存档数量，防止孤儿历史分片 GC 误删有效对话。
  - **C3**：`backend/services/ai_provider_service.py` 扩展 SSRF 防护以拦截非标准 IPv4 编码（十进制/十六进制/八进制/简写）与 DNS 解析到内网/回环/云元数据地址的域名，`backend/routes/settings.py`（`POST /api/ghost/test_ai_with_key`）校验 `use_stored_key=True` 必须匹配已保存 `base_url` 源，阻断已存密钥外泄同时保留合法自定义 HTTPS 供应商可用。
  - **C4**：`js/main.js` 刷新恢复会话时传入 `null` 场景以磁盘存档为准，`js/ghost/modules/location.js`、`js/vue/game-screen.js`（异变动作与战败救护并刷新场景画）及 `js/vue/producer-console.js`（传送）同步维护 `sessionStorage['ghost_current_scene']`。
- **前端交互与暗色主题高危修复（H1–H5）**：
  - **H1**：`js/vue/game-screen.js` 为工具栏「更多」菜单增加 `menuWrapRef` 与 `pointerdown` 外部点击关闭（卸载时移除监听），并在 `css/components/toolbar.css` 使用主题令牌边框与文字色。
  - **H2**：`js/ghost/modules/chat.js` 删除未持久化消息（如「本回合变化」）时不再无条件清除 `isDead`，仅以服务端返回的 `delRes.is_dead` 为准。
  - **H3**：`backend/services/npc_agent_runtime.py` 新增 `clear_persisted_agent_turn()`，`backend/routes/ghost.py`（`POST /api/ghost/turn_cancel`）在无内存任务（如重启后）时清理孤立 SQLite `touhou_turn_threads` 与 `agent_turns` 断点，彻底解除重启软锁。
  - **H4**：`js/vue/game-dialogs.js`（`NpcCreationDialog`）改用纯 ASCII 随机后缀生成自定义 NPC ID（`npc_custom_<ts>_<rand>`），修复含中文中点、空格或日文假名角色名创建报 400。
  - **H5**：`css/components/toolbar.css` 与 `css/vue-game.css` 将工具栏下拉、存档快照、图鉴条目、归档标签、命令面板与快捷键卡片的硬编码浅色底全部迁移为 `var(--panel)`/`var(--surface)`/`var(--input)`/`var(--line)`/`var(--ink)` 暗色主题令牌，保持 `scripts/check-css.mjs` 0 违规。
- **后端并发、存储容错与安全高危修复（H6–H12）**：
  - **H6**：`backend/routes/records.py`（`import_character`）以 `_IMPORT_LOCK` 串行化导入分配并捕获 `StaleTurnError` 重试新 UUID，消除并发重复 ID 导入 500。
  - **H7**：`backend/services/save_upgrade_service.py` 改用 `tempfile.mkstemp` + `fsync` + `os.replace` 唯一临时文件写入并守卫非列表 `migration_history`。
  - **H8**：`backend/world_manager.py` 隔离损坏 `_transactions/{cid}.json` 至 `_corrupt/`，`snapshot_service.py` 守卫非 dict 快照/元数据，`records.py`（`snapshots/restore`）对损坏快照统一返回 HTTP 422。
  - **H9**：新增 `CorruptSaveError` 并在 `backend/api.py` 映射为 HTTP 422，`backend/services/save_migrations.py` 加固 `save_schema`（兼容 `"1.0"` 等字符串）及全部核心容器字段校验（严格保留 `save_schema: 14` 与 V8–V14 兼容）。
  - **H10**：`backend/routes/character.py` 与 `records.py` 阻断阵亡非 GM 角色经 `/update_status` 复活（HTTP 409）或经 `/load_character` 传送，将非 GM 体力钳位至 `[0, 100]` 并同步 `受伤`，`/delete_history` 仅在实际删除条数 `> 0` 时才允许解除阵亡。
  - **H11**：`backend/routes/settings.py` 与 `backend/config.py` 以正则 `^\s*(?:export\s+)?DEEPSEEK_API_KEY\s*=` 完整清理 `.env` 中带 `export`/空格的明文密钥行。
  - **H12**：`backend/services/npc_agent_runtime.py` 对 SQLite 只读 URI 进行百分号编码（兼容含 `#`/`?` 路径）并捕获 `sqlite3.DatabaseError`，`turn_workflow.py` 将 `persisted_agent_status()` 纳入异常保护。
- **玩法系统高危修复（H13–H17）**：
  - **H13**：`backend/services/relationship_policy_service.py` 拒绝冷却期内普通日常友好回合改为柔和上限（`<= 59`）而不再强制 `-15`，仅新拒绝或强推恋爱触发惩罚。
  - **H14**：`backend/routes/ghost_helpers.py`（`system_helper`/`observe_npc`）优先读取 `task`（回退 `task_data`）并守卫非 dict JSON 响应避免 500。
  - **H15**：`backend/services/campaign_service.py` 与 `codex_service.py` 在多周目重置时清空 `ending_id`，按当前周目筛选 `incident_history` 并将 `ending_sage_investigator` 判定置于 `ending_true_harmony` 之前，解除结局死代码。
  - **H16**：`backend/services/npc_schedule_service.py` 跳过状态为 `completed`/`abandoned` 的动态事件，避免 NPC 永久卡在旧事件地点。
  - **H17**：`backend/services/dynamic_event_service.py`（`select_npc_initiative`）保留 `chain`/`stage`/`activity_id`，修复多阶段主动来信链断裂。
- **专项回归验证**：新增 `tests/regression/test_round5_p0_fixes.py` 全量覆盖全部 21 项 P0 缺陷（Windows Python 3.13 兼容）。

### Round 5 Stage 1（U1–U5）：用户实测缺陷修复与核心逻辑统一收口
- **U1 战斗意图误触发精准门控**：`backend/services/game_rules.py` 将 6 组对决内战术词（`DUEL_GRAZE_WORDS`/`DUEL_READ_WORDS`/`DUEL_SWITCH_WORDS`/`DUEL_YIELD_WORDS`/`DUEL_FINAL_WORDS`/`DUEL_ASSIST_WORDS`）严格收敛至 `active_duel is not None`，为非对决态收紧非战斗语境下的宽泛词误判（如「识破」「撤离」「认输」「休战」「挑战大胃王」「讨论上次战斗」「买符卡纪念品」「像弹幕一样」），并在 `preview_turn_ruling()` 守卫 `tactic == "yield"` 仅在活跃对决中生效，同时保留真实开战与对决内全部战术语义。
- **U2 零值（`00:00` 午夜与 `0` 倒计时）全量修复**：以显式 `is None` 语义替换全部 9 处 `or <default>` 零值回退点（`world_economy_service.py` 6 处、`narrative_evaluation_service.py`、`memory_maintenance_service.py`、`relationship_dynamics_service.py`），确保 `current_hour == 0`（`00:00`）推进后不再跳变至 `8:00`、`chapter_time_remaining == 0` 不再重置为 `72`、`结界共鸣 == 0` 与记忆 `importance == 0` 准确生效。
- **U3 CSS 归属零违规与 Windows Python 3.13 测试全绿**：将 `css/vue-game.css` 中逃逸的 5 条工具栏下拉菜单规则迁入 `css/components/toolbar.css`（通过 `.th-toolbar-actions .th-toolbar-dropdown button` 完整覆写 `27×27` 圆形图标尺寸与主题背景）并将 `.character-card-progress` 迁入 `css/components/title-screen.css`，清零 `scripts/check-css.mjs` 全部 6 项违规；在 `backend/utils/secret_store.py` 守卫 `hasattr(os, "fchmod")` / `hasattr(os, "chmod")`，修复全部 5 项 Windows Python 3.13 回归测试失败（含 POSIX `0o600` 平台守卫、`os.fchmod` 跨平台注入与 `sqlite3.connect` 显式关闭）。
- **U4 320px 大字体输入区视觉回归修复**：`js/vue/game-screen.js` 将异变建议药丸恢复为紧凑标签 `'调查异变'`，并将完整 `incidentTitle` 保留在 `title` 悬停提示与 `action` 载荷中。
- **U5 核心重复逻辑安全收敛**：新增 `backend/utils/numbers.py`（零值安全 `safe_float`/`safe_int`/`clamp`），在 `turn_service.py` 统一时钟推进与绝对小时计算（`advance_character_clock`/`get_current_hour`/`absolute_hour`），在 `character_fields_service.py` 统一派生状态同步（`sync_derived_player_status`/`adjust_player_stat`，同步修复 `life_simulation_service.py` 疲劳变动后缺失 `energy_state` 刷新的缺陷），在 `world_economy_service.py` 统一铜钱变更（`adjust_currency`），并新增 `tests/regression/test_round5_u1_u5_fixes.py` 全量回归验证（保持 `save_schema: 14` 与 V8–V14 旧存档完全兼容）。

## 2026-12-10

### Round 4 P2：全 13 项 Minor / Low 细节打磨（别名头像与场景插画、天象样式、站点图标、导入容错、密钥隔离、跨平台打包与 SQLite 事务锁协调）
- **前端与资产细节（P2-1 ~ P2-6）**：
  - `backend/routes/system.py` 动态解析 `npc_index.json` 全部 `id_aliases` 与 `ID_ALIASES`（含 `npc_chiyoda`、`npc_hisami_c`、`npc_patchouli_n`、`hakurei_reimu` 及其 `.png`/`.webp` 变体），以 307 重定向至规范头像（保留 `.png`/`.webp` 透明回退），取代原先仅硬编码 `npc_patchouli_n.png` 的路由。
  - `js/ghost/ui/scene-art.js` 补齐 `迷途竹林 -> 永远亭`（`/static/scene-eientei-v1.png`）与 `旧地狱 -> 地灵殿`（`/static/scene-chireiden-v1.png`，与 `location_base.json` 规范别名完全一致）的场景插画映射。
  - `css/vue-game.css` 补齐 `full_moon`、`crimson_heat`、`mountain_wind` 三套天象氛围样式，完整保留 `var(--scene-wash)` 与 `var(--scene-background)` 三层背景叠加。
  - `backend/routes/system.py` 新增 `/favicon.ico`（GET/HEAD，返回 `static/touhou.ico` 200 OK 并回退 `touhou-favicon.svg`），并在 `index.html` 补充 `<link rel="alternate icon" href="/favicon.ico" type="image/x-icon">`。
  - `js/vue/character-dialogs.js`（`CharacterImportDialog`）与 `js/vue/game-dialogs.js`（`NpcCreationDialog`）均在 MIME 检查外增加大小写不敏感 `.png` 文件后缀回退，并将 `accept` 补齐 `.png`。
  - `e2e/recovery.spec.mjs` 对齐 Round 4 P0 `#2` 契约：不确定停止用例改为拦截 `/api/ghost/turn_cancel` 返回在途 `settling` 状态以验证保留 `.th-turn-recovery` 与原 `turn_id`，并新增未抵达回合点击「确认停止」即时解除软锁的 E2E 回归用例。
  - `backend/security.py` 保留 Vue 3 运行时模板编译器所需的 `script-src 'self' 'unsafe-eval'`，并明确注释其原因与其他严格 CSP 约束边界。
- **后端与打包细节（P2-7 ~ P2-13）**：
  - `backend/utils/secret_store.py` 在非 Windows 环境下按规范化 `SECRET_PATH` 的 SHA-256 前缀隔离 keyring 账户键名（`THKEYRING2` 标记），并保留对旧版全局 `THKEYRING1` 条目的向后兼容回退读取。
  - `backend/services/life_simulation_service.py`（`upgrade_legacy_discoveries`）改为优先读取 `WORLDS_DIR` 中的 `events.json`，缺失时再回退读取 `BASE_DIR/worlds/world_touhou/events.json`。
  - `backend/config.py` 新增 `_default_frozen_data_dir()` 为 Linux（XDG / `~/.local/share/TouHou`）与 macOS（`~/Library/Application Support/TouHou`）提供跨平台冻结数据目录；`backend/desktop_launcher.py` 扩展 `_LOCAL_URL_RE` 支持 `http://localhost:<port>`（校验 1–65535 端口范围）并为 Windows `CreateMutexW`/`CloseHandle`/`GetLastError` 显式配置 64 位安全 `restype`/`argtypes`。
  - `backend/services/dynamic_event_service.py`（`select_npc_initiative`）补齐 `_chain_ready` 前置阶段校验，防止第二阶段及以上来信在第一阶段完成前抢跑触发。
  - `backend/services/turn_workflow.py` 复用 `AsyncSqliteSaver.lock`（`_connection_lock`）串行化共享 `aiosqlite` 连接上的所有原始 SQL 读写与事务提交，并在异常时显式 `rollback()`，消除与 `AsyncSqliteSaver` 的事务边界重叠。
  - `build_identity.py` 将 `api_release_onedir.spec` 纳入构建指纹计算；`scripts/build-release.py` 改为按运行平台返回产物文件名（非 Windows `onefile` 返回 `dist/touhou` 而非硬编码 `.exe`）。
- **专项回归验证**：新增 `tests/regression/test_round4_p2_fixes.py` 全覆盖全部 13 项 P2 改动，保持 `save_schema: 14` 与 V8–V14 旧存档完全兼容。

### Round 4 P1：全 12 项 Medium 缺陷修复（日常面板同步、自定义头像与转 NPC 隔离、设置校验顺序、导出/编辑/存档容错、经济与事件地点一致性）
- **`LifePanel` 换图滞留与 2 秒节流吞刷新修复（#13, #16）**：`js/vue/life-panel.js` 改由 `syncTargetAndScene()` 在切图及在场人物变化时重置无效 `target` 并同步 `scene`，彻底消除跨图误送定制赠礼；`respondAgent()`、`worldAction()` 及错误重试按钮统一传入 `refresh(true)` 绕过 2 秒节流。
- **自定义与转 NPC 头像 404 及标题页全局串档修复（#14, #21）**：`js/ghost/core/session.js` 新增 `resolveNpcAvatarUrl()` 统一识别无内置头像文件的自定义/转 NPC 角色，`npc_identity_service.py`（`resolve_npc`/`normalize_npcs`）保留显式 `avatar_url` 且不再为全局自定义/转 NPC 角色合成缺失的 `/avatars/npc_*.png`，`location.py` `_normalize_custom_npc_entry` 安全校验并保留 `avatar_url`（拒绝 `javascript:`/`data:` 等危险协议），`NpcPanel`/`game-dialogs.js`/`convert_to_npc` 彻底消除自定义与全局转 NPC 头像 404；标题页「转为 NPC」新增目标存档选择弹窗并默认写入指定存档；后端 `POST /api/ghost/convert_to_npc` 禁止 `target_character_id == character_id` 自删，并按规范排序获取双端回合队列与文件写锁消除竞态与死锁。
- **设置弹窗先校验再落盘（#15）**：`js/vue/settings-dialog.js` `saveAndTest()` 改为先调用 `POST /api/ghost/test_ai_with_key`（后端同时支持 `use_stored_key`）验证连接通过后，再调用 `/update_api_key` 与 `/provider` 持久化，避免输错 Key 覆写原本可用的本地加密配置。
- **中文角色 ID 导出 500 与制作人内容路径/备份安全修复（#17–#18）**：`GET /api/ghost/export_feedback` 改为 ASCII 安全回退 `filename` + RFC 5987 `filename*=UTF-8''...`，消除中文 ID 导致的 `UnicodeEncodeError` 与头注入风险；`content_validation_service.py` 统一归一化编辑路径并校验白名单，`list_content_backups` 拒绝 `"*"` 通配符、`restore_content_backup` 兼容反斜杠路径，路由层统一返回 HTTP 400。
- **损坏 `_tasks.json` 与非 dict 存档 JSON 检测及自动恢复（#19–#20）**：`save_health_service.py` 纳入 `_tasks.json` 体检，`world_manager.py` 的 `load_tasks()` 与 `/save_health/repair` 自动隔离损坏任务文件至 `_corrupt/` 并从最近快照或默认值恢复；`load_character()` 将非 dict 顶层 JSON 与容器类型损坏纳入快照恢复与类型修复流程，消除 `AttributeError` 500。
- **世界经济服务 4 项逻辑修复（#22）**：`world_economy_service.py` 在无人场景（`present_npcs` 为空）严禁远程易物；`_scene_present_npc_names` 仅按 `actual_scene` 匹配消除 NPC 日程分身；`eientei_brew` 先扣减药材再入包并在失败时回滚，修复 30/30 满包药材×2 炼药失败；`_add_player_stat` 与 `recover_from_defeat` 同步刷新 `status.health` 与 `time.energy_state`。
- **个人事件完成解耦与幽灵地点清理/校验增强（#23–#24）**：`life_simulation_service.complete_linked_events` 按显式 `activity_id` 完成进行中的个人事件并同步 `open_events`，解除 23/38 个个人事件的场景错配阻塞；`game_rules.HIGH_DANGER_SCENES`、`progression_service.SCENE_FACTIONS`、`events.json`、`incidents.json` 全面替换幽灵地点名 `迷途竹林`/`旧地狱` 并补齐 `永远亭`/`地狱`/`畜生界`/`后户之国`/`梦境世界`（保留旧存档别名运行时兼容），同时扩展 `scripts/validate-content.py` 跨表校验这些常量与数据集。
- **专项回归验证**：新增 `tests/regression/test_round4_p1_fixes.py` 全覆盖全部 12 项 P1 缺陷，保持 `save_schema: 14` 与 V8–V14 旧存档完全兼容。

### Round 4 P0：全 12 项 Critical/High 缺陷修复（羁绊实装、回合恢复与流式错误、CORS/GM 安全、终章结局、修复崩溃、GC、异变/死亡守卫与打包回退）
- **4 条羁绊特权与决斗「盟友援护」键名修复（#1 / C1）**：将 `game_rules.py`（`_eligible_assist_ally`/`_present_bond_tracks`/`_update_spellcard_mastery`）与 `incident_service.py`（`advance_incident_state`）全部 4 处误读 `relationship_dynamics` 统一修正为写入方键名 `relationship_dimensions`，使 `confidant`/`danmaku_rival`/`faction_ally`/`romance` 特权与决斗盟友援护全线生效。
- **`TurnRecovery` 软锁与流式徽标/报错吞没修复（#2–#3 / FE #1–#2）**：`js/api.js` `streamApiCall` 解析服务端 JSON 错误详情并标记 `status`/`beforeStream`；`pending-turn.js` 与 `POST /api/ghost/turn_cancel` 安全放行无活跃/落盘/已提交记录的 `unknown` 回合清理，同时继续保护 `settling` 等在途结算；`chat.js`/`dialogue.js` 对未建服务端状态的终端 HTTP 4xx（400/404/422/429）立即释放 pending turn，并在全部错误路径与 `finally` 清理 `assistantMsg.isStreaming = false`、保留真实 `streamError.message`（保持真实断线恢复完好）。
- **跨端口 CORS 令牌防护与导入 GM 提权封堵（#4–#5 / H1–H2）**：`backend/security.py` 与 `backend/api.py` 移除放行任意 localhost 端口的宽泛正则，改由严格本地 CORS 中间件仅放行精确配置来源或严格同源回环（适配桌面端动态端口），并禁止向内嵌 `SESSION_TOKEN` 的 `GET /` 附带任何 `Access-Control-*` 响应头；`POST /api/ghost/import_character` 默认强制清除 `gm_mode`，仅在 `gm_env_enabled()` 或校验通过一次性 `gm_grant` 令牌时保留。
- **第 12 章终章结局排序与图鉴单入口去重（#6 / H3）**：`TurnOrchestrator._apply_tasks` 与 `incident_service.py` 先执行 `apply_resolution_path` 再调用 `resolve_final_ending_id`，并将 `record_incident_clear` 唯一收口至 `campaign_service.finalize_incident_history`，消除终章路线结局误判、图鉴 `clears` 双倍计数及多余 `"自由解决"` 记录。
- **损坏存档修复防崩与 `_transactions/` 历史分块 GC 保护（#7–#8 / H4–H5）**：加固 `conversation_archive_service.history_count()`/`verify_archive()`、`save_health_service.repair_character_payload_types()` 与快照任务读取对非 list/非 dict 损坏字段的容错，消除 `POST /api/ghost/save_health/repair` 500 崩溃；`gc_orphan_history_chunks` 纳入 `_transactions/`（同时扫描顶层、`character` 及 `payload.character`）以防止未提交事务分块被误删。
- **异变指令前置守卫与死亡态全链路拦截（#9–#10 / H6–H7）**：非 GM 角色在 `POST /api/ghost/incident_command`（及对应服务）严格校验前置进度：`start_next` 需当前异变 `status == "resolved"`，`enter_peace_mode` 需终章已解决，`start_ng_plus` 需终章已解决或处于 `peace_mode` 并在开新周目前调用 `finalize_incident_history`；`perform_world_service_action`、`perform_inventory_action`、`POST /api/ghost/update_scene` 与 `POST /api/ghost/incident_command` 统一拦截 `is_dead=True` 角色（仅放行 `recover_from_defeat`）。
- **发布构建脚本对齐与 `BASE_DIR` 回退补齐（#11–#12 / H8–H9）**：`scripts/build-release.py`（`prepare_clean_worlds`）对齐 `sync-release-worlds.ps1`，复制 `worlds_index.json`、完全排除 `sessions/` 与 `wiki/` 并创建 `world_touhou/sessions/characters`，通过 `build_identity.build_identity()` 校验；`incident_service.load_incident_definitions` 与 `npc_schedule_service.load_schedules` 在 `WORLDS_DIR` 缺失时优先回退读取 `BASE_DIR/worlds/world_touhou`。
- **专项回归验证**：新增 `tests/regression/test_round4_p0_fixes.py` 全覆盖全部 12 项 P0 缺陷，严格保持 `save_schema: 14` 与 V8–V14 旧存档向后兼容。

## 2026-12-01

### Round 3 P2：无障碍模态焦点与前端收敛、跨表内容校验与离线多轮评测、S1 渲染期上下文去重与记忆槽位保护、存档卡片/4 分页档案/图鉴结局与快捷行动面板
- **模态无障碍与前端收尾（E-P2-1）**：新增共享 Vue 组合式工具 `js/vue/modal-a11y.js`（`useModalA11y`/`useConditionalModalA11y`），为全部 8 类弹窗接入 `Escape` 关闭、`Tab`/`Shift+Tab` 焦点陷阱、开启自动聚焦与关闭焦点恢复（零监听器泄漏、零内联 `<script>`/`on*=`，严格兼容 CSP `script-src 'self' 'unsafe-eval'`）；精简 `HelperDialog` 移除冗余全量地点/NPC 拉取；修复 `audio.js` 静音期切场景后再取消静音无法恢复 BGM 的缺陷，并补齐月之都、地狱、后户之国、畜生界、虹龙洞集市 5 处缺失场景音频映射（20/20 全覆盖）；在 `character_state()` 与 `GET /character/{id}` 补全 `season_weather` 与 `active_festival`，同步初始化及全操作链路 HUD 天气/祭典状态；移除失效 `#relationshipsBtn` DOM 查询（改为 Vue 响应式脉冲）并补齐 `dialogue.js` 的 `npcId` 持久化。
- **离线多轮评测、跨表内容校验与运行时诊断观测（E-P2-2）**：新增线程安全 `backend/utils/runtime_diagnostics.py` 并在核心运行时服务中以结构化计数器与调试日志替换静默 `except: pass`，于 `GET /api/ghost/diagnostics` 暴露 `suppressed_errors`；在 `content_validation_service.py` 中新增纯标准库 AST/正则跨表校验器（`scripts/validate-content.py` 保持裸系统 `python3` 零第三方依赖可运行，统一校验 20 处地点在 `REGION_GROUPS`、`SHOP_CATALOGS`、`ENGRAVING_SCENES`、`HIGH_DANGER_SCENES`、`INCIDENT_WEATHER_MAP`、`ORIGIN_PRESETS`、`SCENE_BGM_MAP` 及 `events.json` `activity_id` 中的一致性），并将可编辑预览改为内存覆写校验以消除 `copytree` IO；在 `narrative_evaluation_service.py` 与 `evaluate_narrative.py` 新增离线确定性多轮回放评测（`--multi-turn`，校验 KV 前缀缓存命中率、三模式字段对等、状态单调一致性与跨轮重复率，默认 5/5 单轮门禁保持不变）。
- **S1 渲染期多通道去重与情绪转折/有效约定槽位保护（G-P2-1）**：不引入易触发反向强化的负面提示词禁令，改为按 S1 架构在渲染期统一复用 `select_recent_history()` 窗口对 `story_summary`（过滤近窗 `player_choices` 与 `recent_arc`）、`npc_agency`（过滤近窗 `last_player_interaction`/`last_shared_milestone`）与 `npc_memories`（过滤近窗镜像记忆并开启 `PROMPT_MEMORY_MIN_RELEVANCE = 0.08` 相关性门槛）实施渲染期去重，同时移除 `rank_memories` 中的 `+used_count * 0.35` 回音壁正反馈；新增近期情绪/关系转折保护槽位（`protected_emotional_slots`）与在场人物有效约定保护槽位（`[保护槽位·有效约定]`），确保在检索、分桶压缩与上下文预算截断时均不被驱逐。
- **存档卡片进度、4 分页档案、图鉴结局陈列柜与快捷行动面板（G-P2-2）**：`_load_characters_from_dir` 与 `GET /list_characters` 安全提取真实章节、异变标题、状态、天数、周目、铜钱与和平/高难标签（兼容 V8–V14 旧存档缺省字段），移除角色选择页硬编码的第一章副标题；玩家档案升级为带 `role="tablist"` 键盘导航的 4 分页结构（概览与状态 / 行囊与装备 / 符卡与工坊 / 羁绊、约定与纪要）；`codex_service` 新增 6 项规范结局目录（含 `ending_hard_cycle` 与 `ending_peaceful_days`）、终章结局判定与图鉴「结局陈列柜」（严格保持存档私有 `custom_npcs` 隔离）；游戏主界面新增 `Ctrl/⌘+K` 快捷行动面板（支持地点移动、在场对话、推荐行动与档案指令检索）、`Alt+Q/W/E/R` 及非输入态 `1~4` 建议快捷键（绝不劫持输入框）以及设置弹窗快捷键速查表。
- **专项回归验证**：新增 `tests/regression/test_round3_p2_fixes.py`，覆盖 `E-P2-1..2` 与 `G-P2-1..2` 全部核心行为、边界条件与向后兼容性。
- **Stage 3 独立审计加固（6 项必改缺陷 + 2 项建议全清）**：
  - `js/vue/modal-a11y.js` 升级为模块级 LIFO `modalStack` + 单一捕获阶段 `window` 监听器（触发 `stopImmediatePropagation()`）并导出 `hasOpenModal()`，确保叠层弹窗仅关闭顶层、不跨层抢夺 `Tab` 焦点，且 `js/vue/game-screen.js` 在任意弹窗（含工具栏新闻/快照/图鉴）开启时全面屏蔽背景快捷键与 `Ctrl/⌘+K` 叠开。
  - `js/ghost/ui/audio.js` 修复静音期间切场景或进入符卡战后再取消静音的 BGM 恢复逻辑：取消静音统一经 `syncSceneBgm(lastBgmScene, lastBgmIsDuel)` 比对并切换曲目（同曲目暂停时则续播）。
  - `backend/services/memory_retrieval.py` 为主 MMR 正常命中的高相关近期情绪转折记忆同样打标 `情绪转折保护`（输出 `[保护槽位·情绪转折]`），并在 `context_budget_service.py` 中对超长保护行做裁切保留而非整行丢弃，彻底避免紧预算下尾截断误驱逐；`runtime_diagnostics.py` 增设 `MAX_DIAGNOSTIC_KEYS = 256` 键数上限与 `__overflow__` 桶。
  - `js/vue/game-dialogs.js` 在 4 分页档案 `onTabKeydown` 补齐 `Home`/`End` 与 `nextTick` 焦点转移，确保键盘方向键顺畅遍历全部 4 页；`js/vue/game-screen.js` 在 `onPaletteKeydown` 顶部新增 `isComposing`/`keyCode === 229` 守卫防止中文输入法回车误触发行动；`content_validation_service.py` 的 `validate_editable_content`/`save_editable_content` 统一使用归一化路径 `normalized` 查表校验，封堵反斜杠/前导斜杠绕过。
- **实机 FastAPI + 真实 Chrome Playwright E2E 回归修复（4 项真实缺陷 + 4 项 E2E 对齐）**：
  - `backend/api.py` 与 `backend/security.py` 导出并统一应用完整 `CONTENT_SECURITY_POLICY`（移除首页 HTML 与异常处理器上遮蔽 `setdefault` 的裸 `"frame-ancestors 'none'"` 覆写），确保 `GET /` 真实下发 `script-src 'self' 'unsafe-eval'` + `frame-ancestors 'none'` 加固策略。
  - `js/ghost/modules/dialogue.js` 将 `let shouldTriggerEnvFollowup = false` 提升至 `try` 块之前，根治 NPC 对话结束时抛出 `ReferenceError: shouldTriggerEnvFollowup is not defined` 的运行期回归，并全量静态扫描确认 `js/` 无其他 `try` 块作用域泄漏。
  - `css/vue-game.css` 全部 5 条天象氛围规则（`fog`/`sakura`/`rain`/`snow`/`scarlet_sky`）改为将渐变叠合在 `var(--scene-wash), var(--scene-background, ...)` 之上并显式对齐 3 层 `background-size: auto, auto, cover`，修复非晴天（含首日绯想天）场景插画被覆盖消失的视觉回归；同时为顶栏状态徽章（`.th-weather-pill`/`.th-currency-pill`/`.th-festival-pill`/`.th-moon-pill`）补齐 `white-space: nowrap` 与窄屏折叠规则，修复 390px/320px 移动端顶栏换行遮挡 `.th-mobile-side-toggle` 按钮的交互回归。
  - 修正 `e2e/gameplay-loops.spec.mjs` 传入有效初始铜钱预设 `origin_preset: 'outsider_shrine'`，同步对齐 `e2e/app.spec.mjs`（接受透明 WebP 回退、`⋯` 菜单返回按钮与 `version.save_schema` 迁移断言）、`e2e/life.spec.mjs`（去除 `今日闲事` `.first()` 脆弱顺序耦合）、`e2e/visual.spec.mjs`（对齐上下文建议按钮）及 `scripts/run-e2e.mjs`（默认注入占位 `DEEPSEEK_API_KEY` 避免干净环境 800ms 弹出设置弹窗），并新增 `tests/regression/test_round3_live_regressions.py` 回归测试。

### Round 3 P1：流式解析与重连加固、存储/GC/缓存优化、SQLite 修剪与连接池、跨存档安全隔离与打包脚本、符卡终符爆发/经济羁绊全线兑现与世界内容深化
- **流式解析深度感知与 SSE 断线重连广播（E-P1-1）**：`JsonDescriptionExtractor` 升级为带括号深度（`brace_depth == 1`）与字符串/转义跟踪的状态机，彻底杜绝嵌套对象 `"description"` 串入主叙事流；`TurnCoordinator` 新增按 `turn_id` 维度的有界事件重放缓存与实时订阅通道（`subscribe_stream`/`publish_stream`/`unsubscribe_stream`），客户端重连同一在途回合可直接回放并续接实时流，结束后零泄漏清理。
- **高频只读免重写、mtime 缓存、单事务行旅、存档私有自定义地点与引用计数 GC（E-P1-2）**：`GET /character/{id}` 仅在任务状态确实变更时才落盘；`load_schedules()` 与 `LocationManager` 启用 mtime 缓存与并发锁；`save_turn_bundle` 与 `execute_character_command` 支持 `create_snapshot: bool = True`，常规 `/travel` 与 `/world_service_action` 免建冗余快照，同时将行旅日志合并入 `/travel` 单事务并移除前端重复写盘；`restore_character_snapshot` 纳入 `character_write_lock`，`_apply_world_changes` 纳入 `_DYNAMIC_LOCATION_LOCK`；`turn_orchestrator._apply_location` 将 AI 新增地点写入存档私有 `character["custom_locations"]`（兼容旧版全局 `location_dynamic.json` 读取）；新增引用计数 `gc_orphan_history_chunks`，并在删除/归档存档时一并清理 `_transactions`、`_upgrades` 与孤立历史分块。
- **SQLite Checkpoints 级联修剪、连接池会话化与无 dotenv 兜底（E-P1-3）**：`_prune_agent_tables` 在清理旧 `npc_agent_jobs` 时级联删除 `checkpoints` 与 `writes` 中对应的 `"agent-v1:" + job_id` 行；`BudgetLedger` 保留 `sqlite_master` 表结构强校验（不引入 inode 缓存）并新增 `enable_session()`/`close()` 线程局部连接池（在 `agent_scheduler` `finally` 中安全释放）；`get_persisted_turn_status` 改由 `asyncio.to_thread` 卸载阻塞查询；`incident_service.load_incident_definitions` 在缺少 `python-dotenv` 时直接回退读取仓库内置 12 章异变 JSON。
- **安全隔离、原子 0600 密钥、CSP 加固与 Pydantic 强校验（E-P1-4）**：封堵两处跨存档泄漏——`POST /api/npcs/add` 拒绝 `scope="save"` 且缺 `character_id` 的请求（前端对话框新增目标存档选择与显式写入全局确认项），`codex_service.record_bond_milestone` 过滤存档私有 `custom_npcs`；`secret_store.py` 改为 `tempfile.mkstemp` + `os.fchmod(0o600)` 原子写入；`settings.py` 测试接口复用当前模型描述符；`security.py` 移除 `script-src 'unsafe-inline'`（保留 Vue 3 所需的 `'unsafe-eval'` 以及 `data:`/`blob:` 图片与音频策略）；全面以 Pydantic 模型替换核心 POST 路由裸 `dict` 参数。
- **打包去 UPX、跨平台构建脚本与动态本地回环 CORS（E-P1-5）**：`api_release.spec` 与 `api_release_onedir.spec` 统一设置 `upx=False` 与跨平台路径；`backend/api.py` 启用 `allow_origin_regex` 放行任意端口 `127.0.0.1`/`localhost`；`desktop_launcher.py` 为 Windows 专用 `ctypes.windll` 添加平台守卫；新增 `scripts/build-release.py`（默认 `onedir`）与 `e2e/gameplay-loops.spec.mjs`。
- **符卡三幕终符爆发、9 系 Boss 专属意图、难度梯度与盟友援护（G-P1-1）**：第三幕宣言「终符」消耗前两幕铺垫（识破/擦弹≥2/特性反制/切卡）触发 `+10..+15` 爆发加成并无视对手适应；修复 `switch_card` 决胜回合熟练度与战报误记原符卡名的缺陷；扩展 9 系角色/风格专属 Boss 意图池（咲夜时停、帕秋莉五行、灵梦/紫结界封锁、魔理沙星弹魔炮等）并保留特性反制协同；`_difficulty` 与对手适应度随 `cycle` 与 `hard_mode` 梯度成长；新增每场限 1 次的在场 `faction_ally`/`confidant`「盟友援护」机制（重置适应、+8 协同分并免伤）与前端快捷按钮。
- **7 处新阵营商铺、4 轨羁绊全部兑现、12 章天气映射与 NG+ 高难/和平模式守卫（G-P1-2）**：新增红魔馆、妖怪之山、地灵殿、命莲寺、虹龙洞集市、白玉楼、月之都 7 处特色商铺与 3 项地点特色服务（红魔下午茶/命莲寺抄经/河童工坊），全线统一应用 `faction_shop_multiplier` 折扣（含永远亭诊治费）；完整兑现 4 条深层羁绊机械收益（知己休息疲劳多恢复 40%、宿敌符卡熟练度 ×1.5、盟友调查进度 +4 与援护、恋心结界共鸣回复与上限提升）；按 `incident_id` 映射全 12 章特色天象（修复第 4 章「反季樱花异变」稳定触发「寒雪」）；修复 NG+ `hard_mode` 跨第 2–12 章继承（0.85x 时限、威胁加速 15%、通关赠「异变征服者·极」与专属结局图鉴），并加固 `peace_mode` 守卫防止日常提及「传闻」意外退出和平模式。
- **5 大区域架构、铜钱中后期消耗出口与世界内容全量补完（G-P1-3）**：将 `location_base.json` 升级为 5 大幻想乡区域并保留全部 20 处地点 ID/名称，同步重构 `REGION_GROUPS` 覆盖全 20 处真实地点且零幽灵地名；新增 3 类中后期铜钱消耗出口（符卡灵力铭刻「破阵/回灵/擦弹增幅」、幻想乡宴请茶会、NPC 定制赠礼）与虹龙洞 7 日轮换稀有能力卡集市（前后端面板同步）；补全剩余 57 名 NPC 的 `story_hook` 与 `initial_attitude`（94/94 满覆盖），扩充 `npc_schedules.json` 至 80 名 NPC，为全部 15 条 `ambient_events` 绑定有效 `activity_id`，新增第 28 日冬季「雪见暖炉会」节庆，并确保既有桌面端旧安装无损回填（不覆盖自定义修改）。
- **专项回归验证**：新增 `tests/regression/test_round3_p1_fixes.py`（全面覆盖 `E-P1-1..5`、`G-P1-1..3` 及 Stage 2 独立审计全部 7 项缺陷与 3 项建议的单元测试、FastAPI `TestClient` 与异步并发测试）。
- **Stage 2 独立审计加固（7 项必改缺陷 + 3 项建议全清）**：
  - `e2e/gameplay-loops.spec.mjs` 替换为 Vue 3 真实选择器（`.th-composer textarea` / `.th-send` / `.th-message`）并对齐健康角色 `/recover_defeat` 400 守卫。
  - `BudgetLedger` 改为 `threading.RLock()` 守护的单一 `check_same_thread=False` 会话连接，消除跨 `asyncio.to_thread` 线程池 `close()` 导致的 `sqlite3.ProgrammingError` 句柄泄漏，保留 `sqlite_master` 表结构校验。
  - `gc_orphan_history_chunks` 纳入 `_deleted/`、`_recovery/`、`_migrations/` 引用扫描并新增 60s `min_age_seconds` 宽限窗口，防止误删软删/恢复备份或正在并发提交的在途分块。
  - `GET /api/ghost/locations/all` 支持可选 `character_id` 并合并存档私有 `custom_locations`（含「探索发现」兜底分区），前端 `game-controller.js` 与 `location.js` 同步传入 `character_id`。
  - `delete_character_endpoint` 与 `archive_character` 改用精确路径 `_transactions/{character_id}.json` 与 `_migrations/{character_id}` 清理/迁移，彻底杜绝前缀通配符误删同名兄弟存档。
  - `TurnCoordinator` 记录 `_closed_streams` 防止迟到 `publish_stream()` 回调复活孤立频道；`world_service_action` 幂等指纹纳入 `spellcard_name` 与 `trait`；`js/api.js:addNPC` 在 `characterId` 为空时仍保留显式 `scope`；`game_rules.py` 限定裸「援护」仅在对决内触发；`secret_store.py` 在 `os.fdopen` 前异常时先关闭原始 `fd`；`location_manager._dir_mtime_signature` 纳入 `st_size`。

### Round 3 P0：核心互动契约对齐、离屏生态与新闻闭环、KV 前缀缓存与连接池、多模式 12 章主线解封与 1v1 对话完整元数据
- **4 个核心互动路由响应契约补齐与前端防连点（E-P0-1）**：为 `POST /api/ghost/travel`、`POST /api/ghost/world_service_action`、`POST /api/ghost/recover_defeat` 与 `POST /api/ghost/incident_command`（全部 4 个分支：庆功宴 / 开启下一章 / 二周目 NG+ / 和平日常）统一返回经 `character_view_service.character_state()` 裁剪的有界 `character` 视图；同步补齐 `js/vue/life-panel.js` 对 `character.time` 的回写及 `js/vue/game-screen.js` `TaskPanel` 后日谈/NG+ 按钮的 `:disabled="busy"` 防连点绑定。
- **离屏 NPC 模拟与《文文。新闻》闭环修复（E-P0-2）**：修正 `world_economy_service.py` 中 `perform_travel` 与 `recover_from_defeat` 调用 `simulate_offscreen_npcs` 的参数错位（改为显式 `elapsed_hours=time_cost` / `elapsed_hours=6.0` 并以告警日志替代静默吞错）；修复 `ensure_aya_news_edition` 读取 `npc_simulation["events"]` 并格式化真实离屏动态（同时向后兼容旧 `recent_events`/`summary`）。
- **KV Prefix Cache 拆分、`AsyncOpenAI` 持久化连接池、流式空包/取消修复与多模型独立超时（E-P0-3）**：新增 `render_prompt_parts()` 并将 `prompts/environment_interact.txt` 与 `prompts/npc_dialogue.txt` 拆分为 100% 静态 `system` 前缀（世界观基座、通用规则、JSON Schema 与示例）+ 动态 `user` 上下文（含按回合动态世界书与 GM 前缀），激活 DeepSeek/OpenAI 自动 KV 前缀缓存；`AIService` 新增按 `(base_url, api_key, loop_id)` 键控的持久化 `AsyncOpenAI` + `httpx.Limits` 连接池并在 FastAPI `lifespan` 与 `/shutdown` 中优雅关闭，同时修复 `call_ai_async` 绑定方法判定 bug（`__func__ is AIService.call`）激活原生异步路径；修复流式空响应/纯空白分片与取消中断误判为 `status="ok"` 的问题，使其统一进入重试与模型回退；为多模型调用提供独立单次超时（45s）与充足外层超时预算（`turn_workflow` 同步放宽至 150s/165s），确保主模型超时后备用模型完整执行。
- **`collaborative` 12 章主线解封与 `retrieval` 双模式玩法对等（G-P0-1）**：扩展 `HostNarration` 契约与 `compact_host_schema` 支持可选 `task_updates` / `new_location` / `open_event`（100% 向后兼容既有最小响应）；在 `collaborative` 与 `retrieval` 中补齐 `preview_turn_ruling`、`narrative_guidance`、`weather_context`、`story_director`、`active_tasks`、`existing_locations`、GM 指令与完整 NPC 档案字段（含 `speech_style`/`ability`/`species`/`faction`/`story_hook`）；为 `retrieval` 启用流式输出，并在 `collaborative` 宿主输出后幂等应用线索/地点/事件更新（修复 `turn_service.apply_task_updates` 对空更新列表误记 `applied_turn_ids` 导致宿主更新被跳过的问题），彻底打通 12 章主线；将 Token 预留估算修正为 `max(1, int(len(prompt) * 0.75))` 并按 `min(max(len(present), len(active)), MAX_PARTICIPANTS)` 动态预留槽位。
- **1v1 `npc_dialogue` 元数据、时间上下文与同行移动/死亡结算对齐（G-P0-2）**：`npc_dialogue` 直接复用 `turn_context_service.format_npcs_for_ai`（补齐 `background` 字段）注入 94 名 NPC 的完整口癖、能力、种族与势力设定，并补充当前天数/时辰/精力/异变剩余时间与已有地点库；在 `DialogueTurnResult`、`turn_orchestrator.py`（`_apply_location`、`_apply_life_state`、`_public_result`）及前端 `js/ghost/modules/dialogue.js` 中统一生效 `new_location` 与 `is_dead`。
- **专项回归验证**：新增 `tests/regression/test_round3_p0_fixes.py`（20 组 FastAPI `TestClient` 与异步单元测试）全覆盖 `E-P0-1..3`、`G-P0-1..2` 及独立对抗审计加固项，严格保持 `save_schema: 14` 与 V8–V14 存档兼容。
- **Stage 1 独立审计加固（5 项必改缺陷 + 3 项建议全清）**：
  - 修复 `dialogue.js`/`location.js`/`chat.js` 场景同步：`switchScene(newScene, { alreadyMoved: true })` 在后端已结算位移时直接刷新视图/在场人物/BGM 而不再重发 `/api/ghost/travel`（消除重复「你本就在X。」），`dialogue.js` 在场景切换前捕获 `dialogueNpcName` 并用 `!data.is_dead` 守卫防止死亡移动与 `exit_dialogue` 空引用异常；后端 `perform_travel` 同步增加死亡状态纵深拒绝。
  - `HostNarration` 增加 `mode="before"` 校验归一化，安全接受 `task_updates: null`、`cited_event_ids: null` 及纯字符串 `new_location`（同步更新 `compact_host_schema`），避免 LLM 返回 `null` 触发 503；`collaborative` 宿主打通异变后立即触发《文文。新闻》号外生成。
  - `turn_workflow._build_workflow` 改为基于 `ai_service.get_outer_timeout()` 动态计算 `gen_timeout` / `entry_timeout`（保证 `>= outer + 20s` 且设安全上限），防止 `TOUHOU_AI_MAX_ATTEMPTS=2..4` 时 LangGraph 提前掐断多模型回退。
  - `ai_service` 改用 `DefaultAsyncHttpxClient(follow_redirects=True, timeout=httpx.Timeout(...), limits=...)`，并发冷启动竞态败者立即异步关闭，`_invalidate_async_clients()` 通过模块级 `_PENDING_CLOSE_TASKS` 强引用避免清理任务被 GC；流式双路径缓冲前导空白分片防止纯空白失败泄漏，`_build_messages` 将 `system_prompt` 纳入总预算并输出 `total_prompt_chars`。
  - `world_economy_service.ensure_aya_news_edition` 去除 `activity` 重复的 `NPC名：` 前缀并将原始 `loc_*`/`region_*` ID 经 `LocationManager` 解析为中文地名（未命中优雅回退「幻想乡各地」）。

## 2026-11-30

### Round 2 P1/P2：资源瘦身、核心重构与性能安全加固、叙事记忆深化、幻想乡多轨成长与沙盒体验
- **静态资源 WebP 化与打包瘦身（E-P1-1）**：将 `avatars/`、`scenes/` 与 `backgrounds/` 下 118 张 PNG 转为 WebP（保留透明 `.png` -> `.webp` HTTP 200 回退路由与 `validate-content.py` 兼容解析，100% 保留原有 URL 契约）；删除未使用的 `backgrounds/hakurei-shrine-hero-v1.png` 并清理 `reports/**/*.png`（同步更新 `.gitignore`）；新增免解压冷启动的 `api_release_onedir.spec` 并完整保留原有 `api_release.spec`。
- **超大模块拆分、日志统一与死代码清理（E-P1-2）**：从 `backend/routes/ghost.py` 抽离 `backend/routes/ghost_helpers.py`，从 `backend/world_manager.py` 抽离 `backend/services/character_fields_service.py`；全量替换 `backend/` 中剩余 `print()` 为 `logging` 并补齐通用 `safe_error_detail()` 错误脱敏；清理 `js/api.js` 中 18 个零引用导出；收紧 `pyproject.toml` Ruff 规则（启用 `E/F/B/UP/SIM`）并修复潜在 `B023`、`B039`、`B904`、`SIM115` 等隐患。
- **SQLite 增量清理、缓存、异步 AI 与前端渲染优化（E-P1-3）**：为 `turn_workflow` 启用 `PRAGMA auto_vacuum = INCREMENTAL` 及历史表修剪 + `incremental_vacuum`；`BudgetLedger` 改为复用 WAL 长连接并安全关闭；`wiki_store` 增加基于目录 mtime 的解析缓存；`memory_retrieval` 改为单趟 MMR 多样性排序；`ai_service` 新增原生 `AsyncOpenAI` 异步调用路径；前端主舞台滚动改为 `requestAnimationFrame` 节流并仅在宽度变化时重建虚拟列表高度缓存。
- **密钥跨平台回退与 LLM 接口 SSRF 防护（E-P1-4）**：`secret_store.py` 在非 Windows 环境优雅回退而不返回 500；`ai_provider_service.py` 的 `normalize_base_url` 封堵非 HTTP(S) 协议、控制字符及云元数据/链路本地地址（如 `169.254.169.254`），同时放行 `127.0.0.1`、`localhost` 及 RFC1918 局域网本地模型端点（Ollama/vLLM/LM Studio）。
- **测试目录治理、契约测试与跨平台 E2E（E-P2-1）**：将根目录全部 52 个 `test_*.py` 按职责归类至 `tests/unit/`、`tests/integration/`、`tests/regression/`（保留 `unittest discover -p "test_*.py"` 全量发现）；新增 `tests/unit/test_api_contract.py` 自动核验全部前端 API 路径与 FastAPI 注册路由一致；`playwright.config.mjs` 改为默认 Chromium（仅 Windows 显式开启 `PW_USE_MSEDGE=1` 时使用 `msedge`）。
- **首屏预设统一、无阻塞到达、顶部精简与快捷操控（G-P1-1）**：前后端统一为 7 套东方开局出身预设；行旅到达切换为「快速到达模式」（展示结构化到达卡片 + 场景在场 NPC 与零耗时「先观察周边 / 与在场人搭话」按钮，不再强制等待 LLM）；顶部工具栏折叠低频入口至 `⋯` 菜单并支持符卡快捷条折叠；新增 `Alt+1..5`、`[`/`]` 切换对话对象与 `Esc` 快捷键；`audio.js` 补齐全部 20 处幻想乡地点曲目映射与 BGM/SFX 独立音量滑块持久化。
- **动态引导、承诺记忆账本、评分闭环与分层上下文预算（G-P1-2）**：新手引导升级为 5 步微引导并动态插值当前出生场景；新增「重要承诺 / 记忆账本」与「叙事风格 / 篇幅 / NPC 主动度」偏好接口与前端管理面板，并与消息赞/踩评分共同注入 AI 提示词；`context_budget_service.py` 升级为 `TIERED_MINIMUMS` 分层硬底线预算，防止静态设定挤占近期对话与 NPC 记忆。
- **内容深度扩充与无损回填（G-P1-3）**：`life_content.json` 扩充至 33 项角色特质、18 项生活计划与 14 项日常活动；`events.json` 为 38/40 项个人事件补齐 `activity_id` 联动并在 `turn_resolution_service.py` 修复联结事件 NPC 匹配；`npc_schedules.json` 扩充至 48 名 NPC 完整四时段日程；`npc_index.json` 全部 21 名异变核心 NPC 补齐 `story_hook` 与 `initial_attitude` 并支持无损桌面升级回填；叙事舞台新增交互式事件卡片（支持直接响应或延迟处理）。
- **多轨深层羁绊与势力生态联动（G-P2-1）**：关系系统新增 4 条显式深层羁绊路线（`confidant` 挚友知己 / `danmaku_rival` 弹幕宿敌 / `faction_ally` 势力盟友 / `romance` 恋慕羁绊），拒绝恋慕后仍可主动发展非恋慕深层路线且不触发被动告白；势力声望新增盟友/宿敌联动波及（`FACTION_RELATIONS`）与专属阵营权益（`FACTION_PERKS`），集市实时展示并与结算严格一致地应用势力折扣。
- **自创符卡、Boss 习得符卡与四季天象（G-P2-2）**：新增符卡工坊（自定义符卡名/消耗/特质，上限 6 张）与对决胜利/识破后习得 Boss 派生符卡机制；符卡特质（集中/扩散/结界/速攻/幻惑）接入弹幕相克加值；新增 14 日四季循环与 6 种幻想乡天象（晴朗、微雨、红雾、浓雾、飘雪、花吹雪），动态影响行旅体力、弹幕对决加值与界面氛围样式。
- **存档隔离自定义 NPC、局内时光快照与跨存档幻想乡图鉴（G-P2-3）**：新增存档级私有自定义 NPC 体系（严禁跨存档泄漏，含严格名称/字段校验与 CRUD 接口）；主界面顶部新增一键手动快照与时光机回溯弹窗；新增跨存档全局图鉴 `codex_service.py`（持久化于 `worlds/profile_codex.json` 并列入 `.gitignore`，自动记录通关异变、收集符卡与羁绊里程碑，绝不收录存档私有自定义 NPC）。
- **严格兼容与全量回归**：保持 `save_schema: 14` 与 V8–V14 旧档零破坏兼容，新增 `tests/regression/test_round2_p1_p2_fixes.py` 与 `tests/unit/test_api_contract.py` 覆盖全部 P1/P2 工程与玩法边界场景。
- **独立对抗复查加固（#1–#13 缺陷全清）**：修复 `ai_service.acall_native()` 解包 `compress_prompt` 元组、重试判定、`stream_options` 真实用量采集与 `ContextVar` 异步任务隔离；补齐 5 项新增 POST 接口（`promises`/`narrative_preferences`/`spellcard/custom`/`bond_track`/`custom_npcs`）与前端字段/枚举/长度/局部更新/`equip_now` 契约一致；封堵 IPv4 映射 IPv6（`[::ffff:169.254.169.254]` / `[::ffff:8.8.8.8]`）SSRF 与明文绕过；消除 `BudgetLedger` SQLite 句柄泄漏与跨线程关闭隐患；对齐符卡特性反制意图与 5 步新手引导全链路；补全战败救护 `summary` 与历史 `message_id`/`role`、图鉴 `incident_history` 同步与防自创卡刷分、历史事件/领悟符卡持久化、自动约定 `status`/`npc_name` 同步、助手 `npc["profile"]` 检索、单一权威 `energy_from_fatigue` 阶梯及存档隔离 `npcAvatarMap` 同步，新增 `tests/regression/test_round2_audit_fixes.py` 全量端到端验证。

### Round 2 P0：工程一致性、安全校验、经济与符卡深度、终章循环与协作流式加固
- **既有桌面用户数据无损升级与同步去重（E-P0-1）**：为 `npc_content_service.py` 新增非破坏性内置元数据回填（按单次原子升级合并缺失的 `species`/`ability`/`faction`/`spellcard_style`/`speech_style` 与 `avatar_url`，绝不覆盖用户或制作人定制编辑）；`world_manager.py` 的 `ensure_worlds_available()` 接入 `life_content.json`（节庆、活动、特质与计划）与 `events.json` 的 `activity_id` 字段级回填，并增加进程级 `(bundled_root, data_root)` 一次性同步守卫（内容保存后自动失效缓存）。
- **请求体 Pydantic 严格校验与负值漏洞封堵（E-P0-2）**：新增 `backend/models/requests.py`，全面替换 `world_service_action`、`incident_command`、`aya_news/read`、`travel`、`add_npc` 与 `recover_defeat` 的裸 `dict` 参数，从源头拦截负数/越界/非法类型 `amount` 及非法 `action`；封堵负数赛钱倒赚铜钱漏洞。
- **音频挂载、未认证路由清理与历史卡片/立绘持久化（E-P0-3）**：移除 `system.py` 中意外暴露在 `GET /api/` 的未注入会话令牌首页路由；新增 `GET /api/bgm/manifest` 与只读 `/bgm/{filename}`（含路径穿越防护与缓存头），前端 `audio.js` 仅加载清单内存在的曲目以消除 404；`turn_history_service.py` 在历史消息上持久化紧凑的符卡/异变卡片，前端 `session.js`/`game-screen.js` 缓存全量 `npcAvatarMap` 并在刷新及上翻加载早期历史时完整恢复卡片与立绘。
- **跨天关系时序、优先级防御、删史复活与前端锁修补（E-P0-4）**：`relationship_service.py` 改为按单调递增的 `absolute_hour = (day - 1) * 24 + current_hour` 排序、截断与回滚（完全兼容旧档条目），并同时支持半角 `()` 与全角 `（）` 关系理由；`turn_service.py` 为 LLM 输出的畸形 `priority` 增加安全解析；`delete_history` 删除含死亡节点的历史尾部时同步持久化复活状态与重伤值回调；修复 `dialogue.js` 在 `exitDialogue` 触发 `callAIAndRespond` 时的嵌套等待锁死，以及 `location.js` 切换场景时残留旧对话上下文的问题。
- **系统助手检索式上下文瘦身与单次建卡（E-P0-5）**：`system_helper` 改为基于关键词与当前场景/任务/关系的确定性检索（Top-8 紧凑 NPC 卡片 + Top-5 地点，Prompt 体积由 >105k 字符降至 ~3k–6k 字符）；`validate_character` 改为本地确定性预检 + 单次 LLM 世界观适配生成，建卡延迟与 Token 开销减半。
- **第 12 章终章编年史、NG+ 二周目完整重置与和平日常模式（G-P0-1）**：通关全部 12 章异变后自动生成终章编年史摘要（总耗时天数、羁绊前三、主力符卡）；修复 `_start_repeat_cycle()` 在开启二周目时未清空 `base_hours`/`escalation_level`/`route_weights`/`banquet` 等字段的问题，并新增「二周目·异变再临（NG+）」「高难二周目（-15% 时限）」与「和平日常模式」；博丽神社庆功宴新增地点校验并支持一键「前往博丽神社并开宴」。
- **符卡对决第 2 幕陷阱修复、敌方意图预告与撤离保护（G-P0-2）**：将 `DUEL_READ_WORDS` 纳入 `PREPARE_WORDS` 并补全第 2/3 幕战术动作增益，消除第 2 幕点击「识破弹道」零收益陷阱；新增 3 种确定性敌方意图预告（`高密度星弹幕`→擦弹、`追踪激光阵`→识破、`结界防反阵`→切卡），成功反制获得额外优势并在 HUD 与卡片展示；纯语言台词与日常闲聊不再误触发强制战斗；新增「停战撤离」按钮、低灵力透支红色警戒，以及对决中行旅的体面撤离与世界状态同步。
- **幻想乡经济闭环、行囊规则、属性软上限统一与东方风战败救护（G-P0-3）**：神社赛钱祈愿新增每日 1 次冷却与 1–100 铜钱区间；永远亭诊治调整为 `药材×1 + 8铜钱` 或 `16铜钱` 并移除附赠恢复药以封堵套利，另设「永远亭炼药委托（药材×2→恢复药×1）」；邻里互惠改为仅限当前在场 NPC；集市商品显式展示节庆 8 折原价与折扣标签；行囊新叠堆严格校验 `capacity`，仅具备 `equip` 属性的物品允许装备；非 GM 灵力/结界共鸣统一采用 160 软上限（保留历史超限存档数值）；新增 `POST /api/ghost/recover_defeat` 东方风昏迷救护循环（救回永远亭或博丽神社休养，推进 6 小时并扣除 15% 铜钱诊费）。
- **协作模式流式反馈、Schema 瘦身与引号容错（G-P0-4）**：协作模式实时推送 SSE `status`（「xxx 正在思索回应…」「主持人正在整理场景叙事…」）与 `agent_event`，并为 Host 最终叙事启用真流式 token 输出；使用紧凑确定性 Schema 替换冗长 `model_json_schema()`（保留完整 Pydantic 校验）；`_unquoted_positions()` 在严格守住多目标/私下互动防泄漏底线的前提下，容错单人普通对话中漏写闭合引号的常见输入。
- **专项回归验证**：新增 `test_round2_p0_fixes.py` 全面覆盖 E-P0-1..5 与 G-P0-1..4 的边界与对抗场景，保持 `save_schema: 14` 与 V8–V14 存档完全向后兼容。

### Phase 1：工程安全、可靠性、路由补齐与 CI 门禁加固
- **安全与权限边界**：收紧本地 CORS 为精确同源白名单（支持通过 `TOUHOU_CORS_ORIGINS` 显式扩展）；为首页与 `/api/*` 补充 `Cache-Control: no-store`、`X-Frame-Options: DENY`、`X-Content-Type-Options: nosniff` 及 `Content-Security-Policy: frame-ancestors 'none'` 安全响应头；全局 500 处理器脱敏，不再向客户端暴露原始异常细节；高权限制作人模式统一改为服务端进程内无超时一次性 `gm_grant` 令牌（新增零 LLM 消耗的 `POST /api/ghost/gm_grant`，覆盖 AI 整理建卡、手动建卡与局内口令开启，关闭高权限与已有 GM 存档均无需新令牌，支持 `TOUHOU_GM_KEYWORD` 及 `TOUHOU_ENABLE_GM` / `TOUHOU_E2E_MOCK_AI` 环境变量开关），拒绝客户端伪造 `profile.gm_mode` 或无令牌局内提权；修复 DeepSeek 主机名校验边界与 `desktop_launcher.py` 本地 URL 校验及互斥锁释放。
- **缺失接口与并发流稳定性**：补齐 `GET /api/ghost/npcs/all` 与 `POST /api/ghost/add_npc`（含路径穿越拦截、写入锁与原子落盘）；前端反馈包导出与制作人诊断下载切换为携带 `X-Touhou-Token` 的认证 `fetch` + `Blob` 下载；将 SSE 客户端断连与后台回合取消彻底解耦，确保瞬时断线不会中止 `asyncio.shield` 保护中的结算，而 `/api/ghost/turn_cancel` 仍可立即终止生成。
- **AI 调用、存储原子性与轻量化检查**：修复 AI 异步超时下的取消信号与并发额度释放泄漏，将 `test_ai_with_key` 阻塞探测移至 `asyncio.to_thread`，为 `response.choices` / `message.content` 增加空值保护；`backend/services/__init__.py` 改为 PEP 562 延迟 `__getattr__` 导入，使无第三方依赖的裸系统 Python 可直接运行 `scripts/validate-content.py`；内容预览复制排除 `sessions/`、`wiki/` 与 `_content_backups/`；为 NPC 调度器增加循环依赖破环保护；删除/归档角色时同步清理 `_tasks.json` 与 `_snapshots`；所有核心 JSON 持久化改为唯一临时文件 + `fsync` + `os.replace`；修复前端监听泄漏、弹窗错误提示、历史搜索分页、`observeNPC` 并发锁与移动端缩放限制。
- **依赖同步与测试对齐**：`requirements.txt` 对齐 `requirements-runtime.txt`，更新 `build_identity.py`；更新 `test_vue_architecture.py` 适配新版宽屏神社全景图并恢复统一主题层标记，非 Windows 环境跳过 DPAPI 用例。

### Phase 2：东方幻想乡玩法、提示词纯化、生态数值与舞台演出升级
- **提示词纯化与叙事-状态同步**：全面清理 6 份 `prompts/*.txt` 中的跨世界观残留（霍格沃茨、修仙境界、魂环、现代枪械、西式酒馆等）并消除关系更新与括号/引号格式冲突；修复 3 处叙事与状态脱节——`turn_context_service.py` 优先读取 `弹幕熟练度` 并向后兼容旧档 `符卡熟练度`，`turn_orchestrator.py` 在守住 NPC 归属隔离的前提下保留 LLM 生成的真实关系变动理由，`life_simulation_service.py` 保留日常活动的文学化叙述并移除硬编码的“食材不足”；补全 `worlds/world_touhou/npcs/npc_index.json` 全部 94 名人物的种族、能力、势力、符卡风格与口癖语气。
- **多阶段符卡弹幕对决与熟练度特质**：升级符卡战为轻量 2–3 幕弹幕战术循环（起手宣言、擦弹逼近、识破弹道跨回合生效、切卡变阵破除对手适应、终符收束及体面认输/边打边谈），并支持按符卡槽模糊匹配卡名；完整实装 4 阶熟练度特质（`Lv.2 稳定展开`、`Lv.5 灵力节制`、`Lv.8 强敌适应`、`Lv.12 幻想收束`）与低灵力透支机制；前端新增对决态势 HUD 与一键符卡槽快捷条。
- **12 章异变全链路与多阶段人物事件**：`incident_service.py` 改为按各异变真实 `base_hours` 计算威胁倒计时，并在威胁度达 80%/100% 时触发异变升级与污染扩散；记录整章累计解决倾向权重；新增异变平息后的「博丽神社庆功宴」与下一章异变开启指令（`POST /api/ghost/incident_command`）；为多阶段人物事件接入 `activity_id` 与追踪任务联动，动态快捷行动建议随当前异变、对决与身心状态自适应切换。
- **沉睡数值激活与幻想乡生态**：全面盘活 `结界共鸣`、`异变污染`、`交涉熟练度`（提升好感收益并降低约会门槛）、`currency`（铜钱/塞钱）、`npc_resources`（邻里互惠交换）、28 天循环节庆（神社茶会 / 人里集市 / 月下赏景）与满月天象；新增零 AI 消耗的神社赛钱祈愿抽签净化、人里集市、永远亭配药净化及无阻塞快速行旅（`POST /api/ghost/travel`，移除 `window.confirm`）；新增定期出刊的《文文。新闻》号外系统与 5 种东方出身开局预设。
- **和风舞台表现与零素材音效**：将既有 `avatars/*.png` 晋升至主叙事舞台对话栏并带关系色环；新增纯 CSS 晨/昼/昏/夜与满月氛围滤镜、结构化符卡宣言横幅与异变平息卷轴卡片，以和风印章标签替代生硬 Emoji；新增零外部素材的 Web Audio 和风音效（翻纸、拍子木、符卡音阶、风铃、神乐铃）及可选静默降级 `/bgm/` 播放与持久化静音开关。
- **严格存档兼容**：保持 `save_schema: 14` 不变，所有新增字段安全默认，完整保留既有 `.png` 资源路径；新增 `test_phase1_fixes.py` 与 `test_phase2_gameplay.py` 验证全部修复及 V8–V14 旧档端到端加载、推进、保存与重载。

## 2026-11-20

### 静态设定 Wiki 试点（未发布）
- 新增 12 页设定草稿：4 人物、3 地点、2 势力、3 规则。字段白名单、逐条出处、来源哈希、可读条件、编译冲突和审核发布分开管理；支持扫描、草稿、验证、差异、发布及撤回。编译完全离线。
- 可选接入既有世界知识查询，默认关闭；与原世界书共用预算，固定回合版本，纠错或撤回优先。未改变 V14、旧档自动升级、0–6 NPC 调度或默认玩法。按用户决定不发布、不重打包。
- 三对固定真实评测共 6 次请求、17,640 Token；两组核心回答均正确，开启组的规则回答更完整，但输入增加 12.9%，不据此推进动态 Wiki。范围、限制与失败记录见 `reports/static-wiki-pilot/README.md`；开发者操作见 `docs/static-wiki-pilot.md`。

## 2026-11-06

### NPC 转向、继续对话与主持人恢复三次复查
- 修复选中甲后“向乙私下说。想了想＋语言”的回退泄漏：独立保存明确受众，已确认的自行动作停顿不会把语言重新交给甲；无法确定受众的后续动作不再恢复 UI 默认对象，有后续台词时要求澄清。未选择人物的独自行动／自言自语仍保持零 NPC 调用。
- `is_continue` 从 NPC 请求传入回合契约，以 `continue_dialogue` 结构化意图绑定当前 NPC，不依赖“等待NPC继续”的提示文字；控制意图不写成玩家发言记忆。浏览器测试额外发现系统摘要会遮掉继续入口，已将“静候对方继续”移到当前对话操作区，生成中和结束对话后隐藏。
- 主持人引用合法性在子任务写入成功检查点之前验证，失败计费保留，手动恢复可只重试主持人并复用有效 NPC 结果与候选结算。增加独立主持人校验策略版本 2，使旧策略缓存不再沿用；不删除历史费用。
- 本次上下文策略升级至 4，受众隔离策略变化会使旧策略 NPC 结果与候选整体失效；这与相同上下文下仅重试主持人不同，恢复仍需用户主动触发。V14 存档格式、既有自动升级、回滚、导入导出及私人资料保留；旧回合缺少 `is_continue` 时默认 false，不批量修改玩家档或删除旧记忆。
- 最终 65 项 Agent＋5 项工作流测试 **70/70 通过**，新增 9 项边界／恢复测试；浏览器专项 **1/1 通过**，包含真实点击、SSE、按回合落盘、桌面／手机边界及退出后隐藏。完整 Python/API 为 **336 项、334 通过、2 失败**，仍是下面记录的场景图尺寸与 CSS 标记旧断言，未放宽；JS、CSS、编译、Ruff、内容及 5 项叙事规则检查通过。
- 本轮未发真实 API 请求、未重打包 EXE/ZIP；自由叙事语义一致性和新版真实 24/60 回合仍未验证。完整过程与未通过项见 `reports/agent-boundaries-2026-11-06.md` 的三次复查，不将专项通过宣称为全部问题修复。

### NPC 隔离与恢复二次复查
- 根据用户补充的三个反例重新检查：上一轮 44/44 仅证明当时的用例通过，不能支持“全部修复”的结论。缺席补位、召回前权限过滤两项保留；以下修改修订上一轮的受众继承、正常对话和恢复预算边界。
- 删除未知动作沿用上一受众或所选人物的兜底。遇到“向甲问好。把蓝色密码悄悄告诉乙”时，甲只收到问好，后句不分发给任何 NPC，也不进入逐人历史证据或记忆；不能据此认为乙已经听见。只有完整引语或明确引用的续接发言可继承已确认受众，未知动作会断开继承；引号外的普通逗号也会分段，名单内逗号保留。
- 保留界面动作与语言字段的边界：“想了想＋不知道”“独自坐下＋你好”中的独立台词重新绑定所选 NPC。直接说话谓词后的“不”“不知道”属于台词内容，“告诉甲不要担心”不会再被当成未执行动作；动作括号后的未标记普通文字不擅自当成语言字段。
- 上下文策略升级至 3。恢复时在同一 SQLite 事务内释放被新计划替代、尚未发送的旧预留，再预留新计划；不删除已发送请求、失败请求或未知消耗，不影响其他回合，超限时整体回滚且仍拒绝请求。
- 重复验证暴露共享数据库在六人并发启动时切换 WAL 的锁竞争，以及初始化取消时未注册连接没有关闭的问题。已在账本初始化时提前启用 WAL，补齐取消初始化的连接关闭；六人检查点及重放连续 20 次通过。
- 最终 Agent 专项 56/56 通过，新增预算原子性、跨回合隔离、未知计费保留及真实 Functional checkpoint 恢复用例；浏览器专项扩展为真实选中灵梦后发送两组动作／台词，核对 SSE 完成、本人回应和按回合 ID 落盘的受众。静态检查及 5 项叙事规则案例通过；完整 Python/API 为 327 项、325 项通过，仍有下面记录的两项视觉旧断言失败，不认定全量质量检查通过。
- 本轮不更改 V14 存档格式，旧档升级和私人资料保留测试通过；不修改正式存档、不发付费请求、不重打包 EXE/ZIP。自由中文识别与主持人自由叙事仍非语义保证，真实 24/60 回合验证不由本次模拟回归代替。详情追加于 `reports/agent-boundaries-2026-11-06.md`。

### NPC 协作收件人隔离与召回修复
- 修复玩家同回合对多人分段交流时的私语泄漏：按引号外的句号、分号、换行、收件人转向及连接词隔离内容；共同问好后单独私语不再合并广播。NPC 对话入口及显式选择人物也执行相同分段，模型请求、逐人历史和候选记忆使用同一份归属结果。
- 互动识别只检查动作头和互动谓词，不再把台词里的“不知道”等否定词当作取消行动；“向某人的方向独自走去”不激活该 NPC。引号内的人名不重新路由；名单残缺、同名无法唯一定位、私语对象不明及引号未闭合时，在发请求前要求澄清。
- 调度改为先筛选服务端确认在场的参与者，再按顺序分配最多六人；缺席者不占用名额，缺席及超额互动仍保留待处理，整回合不同人物总数上限不变。
- 记忆在进入向量化、排序及前 30 条截取之前完成所属人物、时间线、可见范围与证据状态过滤，避免其他时间线或错误归属记录挤掉合法记忆。查询保持只读，使用统计仍在统一提交时记录。
- 上下文策略版本纳入恢复指纹，旧策略下的人物结果和候选不能在本版恢复时直接复用；不新增存档格式，继续使用 V14 与既有增量升级、快照、导入导出，不改正式玩家档和恋爱／身材资料。已写入旧档的错误事实无法仅凭新规则可靠识别，本轮不自动删除旧记忆、摘要或回滚记录。
- 回归中发现重复取消会打断兄弟任务的账本清理等待，已避免二次取消，并补充阻塞清理的确定性测试。

### 本轮验证与未完成项
- Agent 专项由 30 项扩展到 44 项，全部通过，覆盖实际模型输入、后续记忆召回、1–6 人／缺席补位、恢复策略失效及取消清理；浏览器协作专项 1 项通过。均使用模拟 AI 和隔离测试数据，本轮没有真实 API 消耗。
- JavaScript 42 个模块、CSS 8 份、Python 编译、Ruff、内容检查及 5 项叙事规则案例通过。完整 Python/API 回归为 315 项、313 项通过、2 项失败，因此不记为完整质量检查通过。
- 两项失败来自现有前端改版与旧测试断言不一致：`test_vue_architecture.py` 仍要求全部场景图为 1672×941，而新版神社图为 2172×724；另一个用例仍要求旧 CSS“统一主题层”标记。本轮未改这些前端文件或放宽断言，留待视觉测试同步维护。
- 主持人自由叙事的语义一致性仍未保证；分段规则覆盖已定义的显式收件人语法，不是任意自然语言的权限证明。最终补丁的新版 60 回合真实验证仍未完成，旧版 24 回合结果不作为本次补丁的真实复测。本轮未重打包 EXE／ZIP。复现过程、命令和验收边界见 `reports/agent-boundaries-2026-11-06.md`。

### 标题页印象图与视觉重做
- 按要求为标题页单独生成“红白神社、清透雅致”印象图，再生成参道神社背景与透明《东方异变录》书法题字，落实为全幅封面、结绳分界和签牌式存档手札。原图、完整提示词及桌面/手机/夜间/空档实屏保存于 `reports/title-visual-2026-11-06/`，新增运行素材位于 `static/ui/`。
- 移除重复第二层顶栏，将原有连接设置放入封面角落；创建、导入命令前移到存档区上方。桌面三列手札、中屏双列、手机单列；保留继续、时序、导出、转为 NPC 和删除，处理函数不变。书法图保留真实 H1 与高对比度文字替代，功能控件不烘焙进图片。
- 新增 `css/components/title-screen.css` 作为标题页唯一样式归属，从基础及游戏样式中移除 101 个旧标题页选择器，并增加归属检查。辅助命令使用本地 Lucide 图标，许可文件一并保存，不依赖在线 CDN。
- 新增标题页专项，覆盖空档、多档、长名称、创建/导入入口、昼夜、高对比度、320–2560px 与 125% 字号。修复测试发现的平板页角 8px 溢出；CSS 8 份、JS 42 个模块检查通过，完整浏览器回归 22 项通过（1.8 分钟），既有游戏内截图基线无需更新。
- 仅修改视觉与展示结构，不改后端、玩法、提示词、角色资料、存档和迁移；验证使用隔离数据与模拟 AI，无游戏 API 费用。本轮未重打包 EXE/ZIP，原版及此前视觉备份保留。

### 印象图驱动的神社视觉重做
- 按要求先用内置图像工具生成“红白神社、清透雅致”印象图，再生成神社横幅、透明结绳纸垂和花枝页角三份素材；完整提示词与实屏保存在 `reports/visual-concept-2026-11-06/`，运行素材存入 `static/ui/`，原素材不覆盖。
- 将整页背景调整为上方神社横幅与下方无外框白纸叙事区，加入朱红签牌、楷体题字、结绳边界、人物手札花枝和符札式行动按钮；手机端改为两项输入并排、下方横向发送按钮。所有文字、输入和操作仍由真实 Vue 组件承载，不把印象图当作假界面。
- 保留原功能、昼夜及高对比度模式、开发者专属标识、8px 系统提示及底部操作区；不改后端、提示词、角色资料、玩法、存档与迁移。场景图片仍按既有地点匹配机制切换。
- 新素材解码、非空像素及 Alpha 检查通过；CSS 7 份、JS 42 个模块检查通过。更新 5 张输入区基线后，完整浏览器回归 21 项通过（1.6 分钟），覆盖行动、对话、分支、历史位置、恢复、侧栏、昼夜及窄屏/缩放边界。
- 使用隔离存档和模拟 AI 验证，没有消耗游戏 API 额度；原版备份继续保留。本轮未重打包 EXE/ZIP，技术检查不代替用户对美术效果的验收。

### 红白神社视觉返工
- 根据用户否定上一版视觉效果的反馈，按明确选择的“红白神社、清透雅致”返工；本节替代下面首次视觉统一方案，不将技术检查通过等同于美术验收。
- 改为明亮红白与淡粉灰的书简界面，场景画在剧情区展开；新增仅展示当前位置的场景题签，恢复正文的宋体／明朝体气质。NPC 使用圆形肖像与细线名册，工具按钮减弱方框，主要行动保留朱红符札式描边。
- 默认日间主题，尊重浏览器中已经明确保存的昼夜选择；夜间及高对比度选项仍保留。移除大面积实时模糊，使用浅色透明表面表现清透感，减少绘制负担。
- 不修改后端、AI 提示词、角色资料、玩法、存档及迁移；JavaScript 改动仅为默认视觉主题、展示标题与无交互的场景题签。
- 改动前原版依据为提交 `bea67ebab03b49d99b2c16bf259e33ae09a5dbe3`，另存 `reports/visual-redesign-2026-11-06/original-ui-bea67eb.zip`，用于不满意时准确回退，不涉及正式存档。实屏截图保存在同目录，本轮未打包 EXE／ZIP 发布包。
- CSS／JS 检查及分批视觉专项通过；最终桌面／手机截图基线与主题刷新用例单独复测通过。测试过程出现过初始化及整批超时，记录见同目录说明；本次未重跑完整 21 项回归，不将下面上一版的测试结果当成本版全量验收。

### 东方主题视觉统一
- 本轮仅调整前端视觉：使用朱红符札、纸白、墨色和青绿的统一配色，区分日间／夜间主题；复用已有场景插画及角色头像，去除旧样式中的漂浮色斑、过重阴影和胶囊式边框。
- 统一角色选择、顶栏、聊天消息、NPC 列表、地图、线索、日常、状态、输入区及设置弹窗的字体层级、边框与留白。聊天提示保持 8px 圆角、标题／正文左对齐及底部操作区，NPC 头像改为更清晰的竖向小图。
- 手机端将角色摘要与操作按钮排在同一顶栏内的两行，保留所有原有入口；侧栏页签为收起按钮留出空间。高对比度、减少动态效果、字号缩放和开发者专属标识继续保留。
- 短记录的占位高度对齐既有虚拟历史列表的估算值，避免加载更早记录时发生阅读位置偏移；未修改历史列表算法、行动流程、API、游戏规则、模型提示词或存档结构。

### 视觉验证与交付
- 新增昼夜主题专项浏览器测试，检查五个侧栏页签、头像、设置弹窗、关键文字对比度及高对比度模式；核对 320／390／768／1440px、125% 字体、短屏键盘场景与多行系统提示，更新 5 张输入区视觉基线。
- CSS 7 份、JavaScript 42 个模块检查通过；完整浏览器用例分为 4／15／2 三批运行，合计 21 项通过。单批全量执行曾触及既有 150 秒总时限，未通过放宽断言掩盖问题。
- 测试与本机视觉预览使用临时隔离存档和模拟 AI，不消耗真实 API 额度，不修改玩家正式存档。本轮未重新打包或替换 EXE／ZIP，现有发布包不包含本次视觉更新。

## 2026-10-30

### NPC 角色图补齐
- 使用内置图像生成工具补齐 33 张 1254×1254 PNG 角色图，保存至 `avatars/<NPC ID>.png`；当前名册 94/94 均有对应图片，已有 61 张图片不覆盖。
- 31 名已核实角色逐一参考 THBWiki 官方立绘的人设与图片；天独铭、天肱保留项目原创设计，不凭历史英文 ID 误认成三头慧之子或孙美天。提示词、参考来源、生成文件及 SHA-256 见 `docs/avatar-generation-2026-10-29.json`。
- 沿用现有头像匹配规则和稳定 NPC ID，兼容旧名、重复人物历史 ID；不改动玩家存档、NPC 状态或恋爱及身材资料。
- 新增 3 项资源回归测试，30 项头像／身份／人设专项及完整 301 项 Python/API 测试通过；全部 94 张图片解码、非空白、重复哈希及静态资源访问检查通过，旧身份解析后的图片访问正常。
- 已清理本轮下载的 31 张临时 Wiki 参考图，生成原图保留；本轮角色图补齐未重新打包 EXE／ZIP，已有发布包不能视为已包含这批新增图片。

### 可选多 NPC 协作与权限
- 源码及发布版本升级为 `v0.18.0`、存档结构 V14；游戏设置增加原流程、主持人检索增强、独立人物协作三种模式，默认仍保留原流程，按角色保存，可回退。
- 通用人物运行时覆盖全部登记 NPC 和具有稳定 ID 的自定义人物；每回合按真实互动激活 0–6 个不同人物，最多三个并发。仅在场、被提及、离屏日常和闲置不触发 NPC 模型请求；第七人及未完成依赖保留待处理，不由主持人代答。
- 五类证据查询统一执行后端读取者绑定、时间线、可见范围、纠错及待核实状态过滤，再进行相关性排序与预算组装。召回只读，使用统计在成功提交时记录；同名自定义人物按 ID 隔离。
- 玩家对不同人物的输入分段进入上下文、历史和后续记忆，防止首次隔离后又被旧自动记忆流程合并传播。合法转告保留来源，只证明发言与接收，不自动证明内容为真；主持人只获得玩家可见发布资料。

### 规则、恢复与费用
- 增加本人发言、邀约、接受/拒绝/改期、等待、计划、调查、使用/提供/转交物品及关系提议契约；执行者由服务端绑定，拒绝跨人物写入、库存争用和日程冲突，事件去重。转交须对方接受，NPC之间约会到期以轻量规则推进私人札记。
- 旧日程与关系提议接入统一入口，协作回合不再同时执行旧自动人物决定。先形成规则候选，再生成旁白，最后提交同一候选与历史回执；恢复主持人任务不重复结算奖励、物品和时间。
- Functional子任务保存已完成结果、证据和候选，revision、epoch、权限或事实变化使相关旧结果失效。取消后迟到响应不写入，关键人物失败保留待恢复，刷新和断线不自动新增付费请求。
- 请求次数、Token、总时限与必要人物/叙事预留统一记账，未知消耗保守保留。修复异步SQLite阻塞与取消时遗留工作线程；评测数据库对齐正式WAL模式，失败和复测均不重置总预算。
- 针对官方DeepSeek结构化请求增加明确的非思考JSON配置和按动作区分的字段schema，避免短输出预算被思考耗尽；自定义代理不附加专有参数，错误结构仍严格拒绝。

### Vue、旧档与发布
- 游戏顶部提供设置入口，NPC规范决定单独以“本人回应”显示，禁止单独重写成另一份决定；阶段状态、待处理互动及手动恢复入口接入Vue。保留主持人自由叙事，并明确结构审计不能保证语义完全一致。
- V1–V13增量、幂等自动升级V14，保留原始备份、旧剧情摘要、恋爱/身材资料、自定义与未知字段。模式及事件纳入既有快照、导入导出；分支重绑定合法保留记录的epoch并保留来源，不继承未来结果。
- 最终`npm run quality`通过：298项Python/API测试、42个JS模块、7份CSS、内容引用及5项叙事基准；完整Playwright20项通过。补齐旧档导入、分支、0/1/3/6/7人、连锁唤醒上限、私密后续记忆、物品争用、取消、恢复失效及六人真实checkpoint并发/重复恢复测试。
- 重打包并替换根目录`touhou.exe`，发布`release/touhou-test-package.zip`。EXE及解压后ZIP均通过启动、资源指纹、系统环境变量Key、协作调用数和重复回执验证；ZIP使用空Key且不含玩家存档，源码/EXE/ZIP指纹一致。另修复PowerShell 7原子替换的空路径兼容问题。

### 真实评测与已知边界
- 按用户授权的合计5,000,000 Token上限，使用隔离合成存档完成三模式固定案例及24/60回合测试；费用、失败与重试保存在同一账本，未改写玩家正式存档，也未把密钥复制到报告。
- 发布候选固定案例27/27通过。首轮24回合三模式分别24/24、24/24、22/24；60回合分别60/60、60/60、58/60。协作长测中出现严格字段拒绝及一次评测数据库锁冲突，失败证据保留，不能将尝试数当作全部成功。对齐WAL后的24复测23/24，一次空事件回合误引用旧编号被拒绝，随后补入空引用列表契约，最终协作24/24通过；该微调后没有再宣称完成新版60/60。
- 真实调用最终停止于582次请求；供应商报告3,176,604 Token，计入5次未知请求保守消耗后合计3,234,112 Token，低于5,000,000上限。未提供计费单价，不虚构人民币费用；全部原始失败、协议版本和复测保留。
- 协作模式仍是可选首版：复杂循环协商、任意自然语言新地点/任务效果尚未全面等价于原流程；不新增地图门槛。已观察到主持人补写NPC离场和时间描写不一致，正式状态不会跟随其补写，但不能保证自由文本绝不串人或编造动作。
- 机制见`docs/npc-agents-v14.md`，需求验收与剩余项见`docs/project-governor.md`，真实统计与定性复核见`reports/agent-evaluation-2026-10-29/`。人工口吻、连贯、自由度、节奏和关系评分仍待验收，不用自动启发式分数冒充玩家评价。

## 2026-10-29

### NPC 身份与人设修补
- 按“重复与身份映射 → 种族、能力和势力 → 外貌 → 非恋爱性格细节”的顺序修补本轮已核实问题；合并天弓千亦／千亦、豫母都日狭美／日狭美，名册由 96 条减为 94 条，保留主 ID 并兼容旧名、重复 ID。
- 修正八千慧、残无、日狭美、慧之子、美天、纯狐、橙、早苗、菅牧典、寅丸星等身份／能力错误，补入结构化种族、能力与势力供模型使用；同步纠正千亦默认出场地点和集市中有关饭纲丸龙的错误介绍。
- 对 28 名人物修补本轮涉及的人设字段，包括秦心、阿燐、布都、恋、影狼、铃仙、幽幽子、爱丽丝及虹龙洞／兽王园人物的外貌；秦心不再被等同为无感情，恋不再绝对不可见或不能交谈，影狼不再满月必然失控。
- 统一恋爱背景、后台恋爱资料、三围数值与玩家定制内容保留；仅纠正恋爱回应动作中夹带的错误组织名与眼镜道具，不更改恋爱倾向。天独铭、天肱保留并标记官方对应未核实，不凭英文 ID 猜测合并。

### 自动升级与验证
- 已安装名册按已知旧字段值增量升级，先保留原文件字节备份；自定义文字、换装、身材、恋爱后缀及未知字段不覆盖，重复条目和冲突原值留档，重复启动及进程内并发升级保持幂等。
- 身份修补兼容旧档及当前版本存档，合并记忆、摘要、纠错、关系、状态、邀约、约定、札记及已知偏好；数值不相加，已确认关系不因合并退回未确认。加载时继续生成原始备份与迁移报告，不批量修改玩家存档。
- 历史正文和快照原文件不改写；读取历史时保留并规范人物与可见范围 ID，恢复／分支时重新执行身份修补并继承纠错，避免回档重新分裂人物。
- Conda `APITEST` 下新增 17 项专项测试，95 项相关 Python/API 回归通过；补齐当前 V14 迁移中已有剧情摘要的原文备份，当前摘要和自定义字段不重置。最终完整工作区 Python/API 回归 285 项通过，内容 Schema／引用校验与修改范围 Ruff 检查通过；测试为临时夹具与模拟模型，不消耗真实 API 额度。
- 核对依据、修订范围与兼容行为见 `docs/npc-canon-2026-10-29.md`。本轮未重新生成头像、未完成真实模型多回合人设验收，未重新打包或替换 EXE／ZIP。

## 2026-10-27

### 行动结算与日常生活
- 参考本地 eraTW 4.842 的机制组织，按 1–8 完成本轮优化；不复制参考版台词、人物数值或素材，不将其改版私设作为官方设定。
- 行动结算保守区分执行、否定、引语与计划，避免仅在台词中提到休息、调查或战斗就获得对应恢复、经验或战斗结果；复杂自然语言仍不能保证完全识别。
- 新增神社帮工、采集药材、魔法研究、制作便当、湖畔垂钓、制作小人偶六项活动，连接实际地点、材料、耗时、疲劳、报酬、物品和成长；快捷入口与自然语言活动名称共用结算。
- NPC 计划按有效工作时间及地点推进，睡眠、外出暂停；完成后产生 NPC 自己的库存和可选后续事件，不再只累计次数切换描述。离屏更新仍是六小时抽样，不是完整逐分钟仿真。

### 关系与人物差异
- 熟悉、信任、亲近、恋爱意愿、短期心情与旧关系分数并存；高好感不自动确立恋爱，但人物会结合主动、直率、含蓄性格及已确认共同经历，主动邀约、告白或提出更长久的相伴。
- 玩家可在日常界面回应，也可对选定人物明确表达接受；暂不接受和保持朋友影响后续主动行为。接受邀约不等于恋人确认，恋爱确认不等于同意其他亲密行为；既有成年校验与关系边界保留。
- 制作人控制台的显式关系覆盖继续有效，但制作人角色也不会仅因模型返回高分或热恋标签便自动确认恋爱。
- 赠礼增加人物喜欢、不喜、需求、品质及共同经历反馈，保留当天重复衰减；已知偏好随实际反应逐渐展示，空数量物品不能产生赠礼奖励。

### 日历、事件与人物札记
- 增加邀约提议、人物回应、赴约、改期、取消、到场及错过记录；确认的约定影响对应时段的 NPC 地点。日历提供三个周期性日常节事，不使用它们锁定地图或任务通行。
- 事件区分发现、参与、完成、搁置；参与创建可选任务，搁置与恢复同步处理该任务，绑定任务结算后再更新完成状态。仅发现事件不直接推进后续阶段。
- 共同经历与逐人札记绑定持有人 NPC ID、参与者、时间、地点和服务端来源；旁观者不自动获得共同经历，离屏私人札记不当作玩家已知事实公开。
- 通用事件完成仍依赖已接受的任务结果，不把此标记当作模型旁白中每个事实的语义证明，继续保留人物归属与待核实记忆保护。

### Vue 与存档兼容
- Vue 侧栏增加“日常”，提供活动、心意回应、日历约定、事件和札记；输入区增加当地活动建议，NPC 详情增加当前活动、已知偏好及共同经历。自由输入、开放地图和开发者专属技术标识保留。
- 新控件沿用当前主题令牌，采用 6px 小圆角和明确表单标签；检查桌面、320/390/768 宽度及放大字号，更新因快捷行动文字变化而改变的两份截图基线。
- 源码升级为 v0.17.0、存档 Schema V13；V1–V12 增量、幂等升级，原始备份与迁移报告机制保留。旧关系、身材、后台恋爱资料、未知字段、自定义人物和纠错记录不删改。
- 旧恋爱关系保留原阶段；旧事件发现记录可继续参与，不猜测为完成。当前版本的部分存档也补齐缺失默认字段，回档与分支不混入未来活动奖励。
- 新命令使用既有角色队列、操作回执与角色/任务联合事务，重复提交不重复奖励或回应；无效地点、材料或操作不会保存半成品。
- 日常配置加入 Schema、地点/人物引用及数值校验，并提供制作人内容编辑入口；发布配置补入内容 Schema 资源。详细机制与限制见 `docs/life-simulation-v13.md`。

### 验证与交付范围
- Conda `APITEST` 下 `npm run quality` 通过：249 项 Python/API 测试、41 个 JavaScript 模块、7 份 CSS、Python 编译、Ruff、内容引用校验和 5 项叙事基准通过。
- 完整 Playwright 回归 19 项通过，覆盖日常奖励保存、邀约取消、刷新、旧主循环、人物归属保护及桌面/移动布局；另验证命令幂等、事件搁置恢复、关系确认和快照分支隔离。
- 测试使用隔离临时存档和模拟模型，不消耗真实 API 额度，不批量改写玩家已有存档；未进行真实模型长回合质量验收。
- 本轮更新源码、测试、README、CHANGELOG 和机制说明，尚未重打包或替换根目录 EXE、测试 ZIP；旧二进制不能视为 v0.17.0。
- 测试服务与临时运行目录退出清理，未创建 `.codex-*` 补丁文件；用户已有文档、历史备份及原始存档保留。

## 2026-10-02

### 人物归属与历史上下文
- 修复历史被压平为“说话者＋正文”而丢失场景、NPC ID、参与者和可见范围的问题；缺少归属的旧历史明确标为未知，禁止将旧代词自动绑定当前人物。
- 人物资料、逐人状态快照、记忆持有人统一标注姓名和 NPC ID；对话及场景请求中已登记人物的 ID/姓名不一致时拒绝写入，旧 ID、别名及自定义人物继续兼容。
- 新回合历史记录明确的互动参与者和知情范围；浏览器不再重复提交压缩后的历史窗口。消息改写、剧情摘要与隔离评测共用归属格式。
- 分段预算及最终提示词压缩保留完整归属边界；长历史可以截短正文，但不保留脱离人物身份的半截内容。

### 记忆与人物状态防串写
- 删除“没有明确目标就向前两位在场 NPC 写入记忆”的兜底；旁观者不再自动收到私密承诺、礼物、共同经历或计划进展。在场往来统计与亲历记录分开。
- 自动互动记忆仅记录明确对象及玩家原文，不把生成旁白当作已发生结果；确定性赠礼、符卡结算和已接受的关系变化仍可记录。
- 模型生成的 `memory_updates` 保存为待核实提议，不参与自动事实召回、事实覆盖或派生摘要；可在制作人控制台确认/改写。该处理不声称已具备完整自然语言事实校验能力。
- 关系更新仅作用于明确互动对象，保留态度方向及原有数值裁定，不将模型生成的事件原因转写为人物事实。
- 前端不再将待核实提议提示成“某某记住了这件事”；制作人列表显示待核实、来源明确或旧记录未核实状态。

### 旧存档与纠错回档
- 源码升级为 `v0.16.1`，存档 Schema 升级为 V12；V1-V11 旧档自动增量、幂等升级，沿用原始备份机制。角色身材、后台恋爱资料和未知/自定义字段保留，不增加探索门槛。
- 旧活跃记忆、归档和分层记录补充持有人及未核实标记；旧摘要原文保留，不猜测旧代词主语，也不按另一人物姓名批量删除记录。
- 制作人明确删除/纠正记忆时保留纠错原文，清理对应活跃/归档副本和派生缓存；回档、创建分支时继承当前角色的纠错记录，原快照及其校验内容不改写。
- 旧归档定位标识保持稳定，避免升级补元信息后无法恢复同一条档案。纠错前单独导出的旧文件不含后来的纠错记录，无法凭空推断其修正内容。

### 验证与交付范围
- 最终 `npm run quality` 通过：216 项 Python/API 测试、40 个 JavaScript 模块语法、7 份 CSS、Ruff、内容引用及 5 项叙事基准通过；完整 Playwright 回归 16 项通过，包含待核实记忆提示与制作人确认/纠错流程。
- 增加私密互动、跨 NPC 切换、错误模型提议、姓名/ID 错配、上下文截断、V1-V11 无损迁移、归档及实际回档/分支纠错回归。
- 自动验证使用临时角色和模拟模型，不调用真实付费 API；没有批量修改玩家现有存档，也没有把其他项目的人物清理方案套用到本项目。
- 本轮仅更新源码、测试与文档，未重打包 EXE/ZIP；原有二进制不包含此次修复。未创建 `.codex-*` 临时补丁文件。
- 机制、兼容边界与验证命令见 `docs/npc-attribution-v12.md`。

## 2026-09-26

### 回合与剧情联合提交
- 按 `1 → 2 → 3 → 4 → 5 → 6 → 7 → 8` 完成本轮源码优化，版本更新为 `v0.16.0`；存档 Schema 保持 V11，V1-V10 旧档仍沿用自动升级与原始备份，不批量改写玩家存档。
- 新客户端通过 `record_history` 将玩家行动、AI 回复、角色/任务变化及回合回执放入同一次可恢复事务，稳定消息 ID 随响应返回；断线重试不再额外追加一轮消息。
- 提交行动前立即占用发送状态，避免异步准备期间重复提交。旧客户端不传新字段时，原有追加消息接口保持兼容。

### 状态清理与存档健康
- 回合状态表仅淘汰已结束且不再运行的记录，准备、生成、结算、检查点清理及排队中的状态不会因数量上限丢失；空闲角色锁及时释放。
- 存档健康统计包含归档与近期消息，并逐块检查档案是否存在、能否读取、哈希与条数是否一致，不将损坏块当作空历史跳过。
- 恢复前检查快照依赖，自动跳过缺失档案或损坏的快照，选择实际可恢复的版本；异常顶层和元数据不再打断整批检查。原始损坏文件及恢复前备份保留。

### 刷新恢复与取消确认
- 当前未确认行动及原 `turn_id` 保存在浏览器本地；重新进入角色先查询状态，已提交回合直接加载结果，其他情况由玩家主动选择恢复，不自动触发付费生成。
- 修改类操作的 `operation_id` 在同一标签页刷新后继续复用；未确认成功的重试保持原标识。
- 停止按钮等待服务器确认，网络异常或状态未知时保留恢复记录，不假称已取消；结算和检查点清理阶段不再中断已进入提交的回合。
- 检查点查询与清理使用当前时间线 epoch，分支/回退存档重启后不会查询另一条时间线的检查点。

### 长历史性能与质量复核
- 增加可重建的 SQLite 历史检索缓存，支持全部档案的游标分页、关键词检索及分支范围隔离；可用时启用 FTS5，短关键词使用精确子串匹配。
- 不变分块复用索引，缓存损坏可重建、暂时占用不误删；不可用时保留原扫描路径。`_history` 仍是正式剧情数据，不能清理。
- 文本特征增加最多 8192 项的进程内缓存，返回独立副本，修改原文后自动重新计算。
- 本机合成基准：1,000/10,000 条消息首次索引约 95/982 ms，重复查询平均约 21/171 ms；结果仅代表本次测试设备与样本，不设置存档文件大小门槛。
- 隔离评测补充承诺承接、秘密隔离、普通相处和关系后续场景，保留行动与回复原文；增加人物口吻、事实承接、行动自由、剧情节奏、关系自然度五项人工评分，可保存、重开及导出。
- 自动分数与人工评分分开，自动检查仍是启发式筛查，不等同于真实叙事质量认证；真实长回合模型评测仍需制作人主动确认预算。

### 组件样式与发布入口
- 消息、输入区、侧栏、顶栏与主题变量拆入 `css/components/`，清除可确定被覆盖的重复声明；保留现有东方视觉风格和多行系统消息 8px 小圆角。
- 增加 CSS 语法、导入及组件归属检查；修复窄屏弹窗未扣除边距、长字符串不换行，以及顶栏长角色名溢出。
- 增加 320/390/768/1440 宽度、短窗口、125% 字号、长任务和详情/设置弹窗检查，原有输入区截图基线保持通过。
- 增加 `scripts/release.ps1`：`Status` 只读检查，`Exe` 完整验证后替换 EXE，`Package` 再生成并验证干净 ZIP；可选签名在冒烟之前进行。
- 根目录 EXE 和 ZIP 独立报告版本、构建指纹、SHA-256 与验证状态；候选 ZIP 先解压验证再替换正式包，失败候选清理，旧正式包保留。

### 验证与交付范围
- `npm run quality` 通过：195 项 Python/API 测试、40 个 JavaScript 模块语法、7 份 CSS、Ruff、内容引用与 5 项叙事基准通过；PowerShell 脚本语法检查通过。
- 完整 Playwright 回归 15 项通过，覆盖旧档主循环、原子提交、刷新恢复、显式恢复、人工评分保存、历史搜索及桌面/移动布局；测试使用隔离数据与模拟模型，不消耗真实 API 额度。
- 保留旧档未知/自定义字段、角色身材与后台恋爱资料，不新增探索门槛；用户已有文档和备份未改动。
- 本轮更新源码、测试与说明，没有重新构建或替换 EXE/ZIP，也没有对新发布入口执行真实打包：状态逻辑通过合成测试与本机只读检查，完整构建链待下一次发布验收。
- 根目录 EXE 仍为 `v0.15.0`，测试 ZIP 仍为 `v0.14.1`，两者对当前源码均标为旧产物，不能当作本轮最新版分发。
- 测试临时服务和数据目录随测试退出清理，未创建 `.codex-*` 补丁文件。详细行为见 `docs/reliability-v016.md`。

## 2026-09-20

### EXE 重新构建与替换
- 基于当前 `v0.15.0` 源码重新构建并替换根目录 `touhou.exe`，包含 V11 存档兼容与自动升级，以及多行系统提示 8px 小圆角、左对齐修复；玩家已有存档和本地配置不改写。
- `npm run quality` 通过，179 项 Python/API 回归全部通过；完整 Playwright 回归 12 项通过，测试使用隔离数据与模拟 AI，不消耗真实 API 额度。
- EXE 内置 138 个资源与源码哈希一致，新增存档安全、剧情归档和精简响应模块均已打入；包内未发现 `.env`、Key 配置、玩家存档、日志或运行时 checkpoint。
- 隔离冒烟通过：七尺寸图标、启动就绪、前端资源、环境 Key 回退、敏感路径拒绝、创建角色、模拟回合幂等、SQLite checkpoint 与正常关闭；临时测试目录已清理。
- 根目录 EXE 与已验证构建产物 SHA-256 一致：`6C850DFFD363860612E360D90148F02C543FC282D6EB9FC89CF995097055A383`；构建指纹为 `6eddd658354cfee202213410a5bc7165dc1579e785f5ae679e99d38a47ed65ae`。
- 本次仅更新 EXE 和构建验证记录；`release/touhou-test-package.zip` 未重新打包，不能将旧 ZIP 视为本次最新版。

### 多行系统提示布局修复
- “本回合变化”等系统消息改为 8px 小圆角，移除胶囊形边框；标题与正文统一左对齐，共用消息容器内边距，底部“复制／删除”操作区保留。
- 增加 320/390/1440 宽度与 100%/125% 字号的多行提示回归检查；桌面、窄屏截图确认内容不越过内边距，底部操作不与正文重叠。
- 2 项 Playwright 视觉回归通过；仅调整前端样式与测试，不改动存档格式、升级逻辑或回合结算，未重新打包 EXE。

### 存档导入与恢复安全
- 按 `1 → 2 → 3 → 4 → 6 → 5 → 8 → 7` 完成本轮优化；导入不增加文件大小校验或容量上限。
- 增加安全 ID 与最终路径边界检查，阻止目录穿越、Windows 保留名和路径逃逸；异常旧 ID 导入时生成新 ID，并保留来源及原始迁移备份。
- 高于当前 Schema 的存档拒绝降级写入、健康修复及覆盖导入，提示升级程序，不改写原文件。
- 快照签名覆盖角色属性、背包、关系、剧情与任务变化；导入、恢复使用角色/任务联合事务，恢复前保留备份，中断后可重放未完成事务。
- 恢复或创建分支生成独立工作流 epoch，避免将旧时间线的 LangGraph checkpoint 用于回退后的新行动。

### 完整剧情与旧存档升级
- 版本升级为 `v0.15.0`，存档 Schema 升级为 V11；V1-V10 旧档加载时自动增量升级，原始备份与未知/自定义字段保留，角色身材资料及后台恋爱内容不删改。
- 不再在追加消息时截断到 500 条；完整剧情按不可变分块归档，近期显示与 AI 上下文窗口独立管理。
- 剧情区增加“查找往事”，支持检索全部历史；翻页、评分、改写、删除仍按稳定消息 ID 定位，已归档评分继续进入反馈样本。
- 导出角色及反馈快照合并全部剧情，支持跨机器再导入；修改分支旧消息不会改变其他分支引用的原文。
- `_history` 为长期数据，不能当作临时目录删除。手工备份需包含完整数据目录；旧版本已截断且无备份的原文不能凭空恢复。

### 记忆排序与人物身份
- 全局 NPC 记忆从按插入顺序取末尾记录改为跨人物相关度排序；只有真正注入的条目增加使用计数，诊断中保留人物、得分与召回理由。
- 从 NPC 名册建立通用身份映射，统一官方名称、别名、旧 ID、头像地址与日程读取；未知自定义人物继续保留，不按相近姓名强制合并。
- 身份冲突继续保留原始记录，并修补冲突记忆 ID；评测中的灵梦改为正式 `npc_reimu`，不再以错误 ID 退化为空角色资料。

### 长存档性能与按需读取
- 常规状态刷新使用版本化精简响应，不传完整历史、向量索引或回执；原角色详情接口默认完整响应保留，避免破坏旧调用。
- 操作回执不再嵌套完整角色存档；制作人记忆组与历史回合诊断支持分页，玩家档案使用摘要视图。
- 新增 `npm run benchmark:saves`，仅在临时目录生成合成存档。本机样本从 1,000 条增至 10,000 条消息时，主文件约 379 KB / 384 KB，后续保存约 46.3 ms / 43.4 ms，状态响应约 2.5 KB；首次归档另计，结果不代表所有设备。

### 界面与长回合评测
- 修正移动端“宣言行动”文字纵向裁切，增加明确行高、内边距与字号适配；短视口输入聚焦时压缩辅助区域。
- 新增 320/390/768/1440 宽度、100%/125% 字号、短视口输入焦点检查，以及五组输入区截图基线。
- 制作人评测默认保持 4 回合，可选 24/60 回合，覆盖多人物、多地点、承诺召回、关系边界、带伤行动与自由探索。
- 增加 Token 预算、可选费用上限、保守单价、输出限制和停止按钮；评测禁用自动重试/模型回退，预算不足、调用失败或断连后停止后续请求。
- 场景切换属于测试场景设置，文本得分为启发式检查；已发出的请求仍可能产生服务商费用。真实质量评测需制作人主动确认，不因自动测试而调用付费模型。

### 验证与交付范围
- `npm run quality` 通过；最后补充中断恢复与归档评分后，179 项 Python/API 回归全部通过。36 个 JavaScript 模块、Ruff、Python 编译、内容引用检查和 5 项叙事基准通过。
- 11 项 Playwright 回归通过，涵盖主循环、制作人工具、旧接口完整响应、分支重载、完整历史搜索/评分/导入导出和截图基线；额外复测归档消息标准评分流程。
- 24 回合生产处理流程使用模拟模型完成隔离验证，未写入玩家存档、任务或 checkpoint，未消耗真实 API 额度。
- 更新 README、CHANGELOG 与 `docs/long-play-v11.md`。未批量迁移玩家已有存档，未重打包或替换根目录 EXE/测试 ZIP；本轮为源码更新，旧二进制仍是原版本。
- 本轮没有创建 `.codex-*` 临时补丁；浏览器测试临时服务及数据目录由测试脚本退出清理，用户文档与历史备份保留。

## 2026-09-18

### 静态资源访问边界
- `/static` 改为仅挂载素材目录，不再公开项目根目录；`.env`、后端源码、日志、存档和临时文件不再能通过该路径读取。
- 前端素材引用统一为 `/static/`；旧 `/static/static/` URL 保留受限兼容映射，避免缓存页面丢失场景图和标识。

### 帕秋莉身份与旧存档
- NPC 名册与日程只保留一位帕秋莉，旧全名和 `npc_patchouli_n` 兼容映射到主身份；旧名册读取时也自动去重。
- NPC 列表、对话、观察、记忆、关系、日程和离屏活动共用身份规则，避免继续产生双份人物状态。
- 存档升级到 V10：合并两套记忆及摘要，关系数值不累加，有日期的状态优先采用较新记录；冲突原始值保存在 `npc_identity_archive`，原始迁移备份仍沿用现有机制。
- 保留自定义字段、现有角色属性、身材资料及后台恋爱内容，重复加载不重复升级；旧画像 URL 继续兼容。

### 标识、文档与工程清理
- 版本升级为 `v0.14.1`，内容 Schema 保持 V8；README 与 CHANGELOG 同步当前版本和 V10 升级说明。
- 以现有 SVG 为唯一标识来源，新增可重复生成的 PNG 与 16/24/32/48/64/128/256 像素 ICO；EXE 打包明确使用新版 ICO。
- 发布文档明确先签名、再最终冒烟验证、替换根目录程序、打包并验证解压副本；修改或签名后不能沿用旧哈希回执。
- 清理无引用的 Node 安装包和过期构建日志；历史文档生成脚本归档，用户文档、旧存档、历史备份保留。

### 防回归检查
- 新增静态路径越界、旧 URL、重复 NPC、旧名请求、V1-V10 自动迁移、冲突记忆、关系分数、素材哈希、ICO 尺寸与文档版本检查。
- 内容 JSON 增加重复键检查，清理 NPC 与地点名册中重复的 `aliases` 键，原有别名映射不变。
- EXE 冒烟前校验 Windows PE 中实际嵌入的图标数据，避免仅改打包配置而产物仍使用旧图。

### 验证与发布结果
- `npm run quality` 通过，最终复测 164 项 Python/API 回归全部通过；5 项叙事基准、35 个 JavaScript 模块、Ruff、Python 编译和内容引用检查通过。
- 10 项 Playwright 回归通过，覆盖桌面/移动界面、主循环、分支重载、长对话、素材加载、旧头像 URL 和敏感静态路径拒绝；本轮模型调用均为模拟测试，不消耗真实 API 额度。
- V1-V10 合成旧档迁移、帕秋莉冲突记忆及自定义字段保留、真实读档路径的原始备份与重复加载稳定性已验证；未批量改写玩家已有存档，实际读档时自动升级。
- 已重新构建并替换根目录 `touhou.exe`，大小 `227,985,402` bytes，SHA-256 为 `634270D2D8728969E1466894EB974A0C42DC4475C4E337E01D5941D7147D7166`。
- 已更新 `release/touhou-test-package.zip`，大小 `227,618,530` bytes，SHA-256 为 `BF94F0EBF962CCA4FBFAF3E50EBB613BFBCD7C0B5830689F56D94CD72771A358`。
- 构建指纹为 `c4136e0a4f1c414bb9b7641ba670d53333c2d4ead44dc26161cb5a639dcad8a2`。EXE 与 ZIP 解压副本均通过七尺寸内嵌图标、环境 Key 回退、创建角色、模拟回合幂等、检查点、健康接口和服务退出验证。
- ZIP 白名单、空 Key 与逐文件哈希检查通过；仅含 EXE、启动/停止批处理、游玩说明、空 Key 配置及发布清单。测试临时目录已清理，本轮未留下 `.codex-*` 补丁文件。

## 2026-09-13

### 记忆档案与可恢复压缩
- NPC 记忆压缩保留完整原始档案，并生成事实、关系和事件分层摘要；已压缩条目继续参与召回，不再只追加到固定长度的旧摘要末尾。
- 保留旧版长期摘要并纳入召回；去重区分来源、可信度、事实键和争议状态，避免把不同来源的说法合并为同一事实。
- 制作人控制台新增原始档案分页查阅与恢复，恢复操作采用共享队列和持久化回执；召回使用次数变化不会令档案标识失效。
- 自动维护改用回合计数，即使聊天记录达到既有容量上限仍会继续运行；原文档案会随游玩增长，不把摘要压缩等同于删除原文。

### 存档操作协调与重试
- 对话追加、重写、删除、评价、任务编辑、道具、符卡配置、引导及制作人角色编辑接入同角色回合队列，角色与任务使用既有原子事务提交。
- 新增可选 `operation_id`，保留最近 60 条持久化操作回执；网络超时后前端可复用原标识，重复请求不重复消耗道具或重复编辑；同标识不同内容会拒绝覆盖。
- 读档、复活状态更新、切换地点、快照恢复、健康修复和归档沿用既有存储逻辑，但与回合串行执行；旧客户端不传操作标识也仍可调用。

### 连续生产回合评测
- 制作人真实模型评测改为调用实际环境交互与 NPC 对话处理流程，共用生产提示词组装、记忆检索、结构化契约和确定性结算。
- 四个案例在同一隔离角色副本上连续运行，前一回合叙事、状态和记忆进入后一回合上下文；评测不写入玩家存档、任务或 LangGraph 检查点。
- 报告记录提示词指纹、契约和结算断言、前后状态与用量，不输出原始回复正文；真实付费模型仍由制作人主动选择运行，本轮自动测试使用模拟模型。

### 道具、声望与人物计划
- 增加明确的道具定义与效果说明；御札、御守、旅行鞋、魔导书和八卦炉等装备实际影响符卡裁定、伤势、灵力消耗、旅行疲劳或调查经验。
- 旧版背包只迁入一次，避免消耗后又从旧道具字段重新出现；未知自定义物品仍保留，不强行赋予未定义效果。
- 赠礼按人物偏好和共同经历反馈，同日重复赠礼收益递减；高声望求助可获得每日一次的实际协助收益，均不设置探索开放条件。
- 常见 NPC 采用差异化个人计划并记录推进、完成和共同经历；有地点信息的传闻先在当地收取，跨地点传播需要人物联系与时间延迟，并记录来源与可信度衰减。

### 异变变体与长对话阅读
- 后续异变携带此前解决路径、相关人物关系和当地后果，生成不同起始提示及调查或威胁修正；变体随存档保存，重复读取不会再次发放起始加成。
- 跨周期后续异变任务使用周期唯一编号，切换时重置余波计数，尾声记录实际解决经历；自由行动和搁置异变仍然开放。
- 新异变记录已完成任务基线，前一异变的旧线索不再直接计入新异变调查进度。
- Vue 主界面按页加载历史，并以可变高度虚拟列表渲染；翻阅更早记录保持阅读锚点，阅读旧消息时流式追加不会强制滚到底部。
- 评分、删除与重写使用稳定消息 ID；旧存档缺失或重复 ID 自动修补，避免分页和历史容量截断后错操作消息；删除失败保留前端记录。
- 修复移动端发送按钮被遗留最小宽度裁切的问题，补充实际按钮边界验证。

### 构建一致性与旧存档升级
- 应用版本升级为 `v0.14.0`，存档 Schema 升级为 V9，内容 Schema 保持 V8；既有存档继续按顺序增量升级，保留升级前备份与迁移报告。
- 新增字段只在缺失时补齐，既有属性、未知字段、自定义资料、关系、身材数据和后台恋爱内容不删除、不降级。
- EXE 嵌入发布输入的构建指纹；冒烟测试检查接口版本、构建指纹和关键前端文件哈希，干净 ZIP 只接受已通过验证的根目录 EXE。
- 新增 ZIP 白名单、空 Key、逐文件校验和解压副本启动验证脚本；CI 在 EXE 验证后才替换待打包程序，避免将旧根目录 EXE 混入新包。
- 本轮没有创建 `.codex-*` 临时补丁文件；自动测试与 ZIP 验证使用隔离目录，并在完成后清理。

### 验证与发布结果
- 最终 `npm run quality` 通过：154 项 Python/API 回归、5 项叙事基准、34 个 JavaScript 模块、Ruff、Python 编译与内容引用检查全部通过。
- 9 项 Playwright 桌面/移动回归通过，覆盖可玩主循环、消息重写、分支重载、制作人控制台、千条消息虚拟滚动、阅读位置保持和移动端按钮边界。
- 已重新构建并替换根目录 `touhou.exe`；文件大小 `230,121,969` bytes，SHA-256 为 `AEC4907F6448FCF10D5CB7E3CA7291EE54ACA37A426F9570FD512CD860700F25`。
- 已生成 `release/touhou-test-package.zip`；文件大小 `229,758,229` bytes，SHA-256 为 `634FE706BB48AF17E727381D9E45730D9FBA2C765F2DE90520E64984B7EA36AB`。
- EXE 与 ZIP 解压副本均通过隔离冒烟：系统环境变量 Key 回退、创建角色、LangGraph 回合、重复回合幂等、检查点、健康接口和服务关闭均正常，关键前端文件哈希与源码一致。
- 构建指纹为 `7acc0d864892a47c8f39028dbd0fb11d3e9dddef10e0941c444a4022f5083a08`。分发 ZIP 仅含程序、启动/停止批处理、游玩说明、空 Key 配置与发布清单，无已有存档、日志、加密 Key 文件或检查点。

## 2026-09-01

### 运行期可靠性与流式判活
- 桌面服务启动后新增运行期看门狗，持续检查健康接口；连续异常会写入诊断并明确提示，不再让已失效的窗口静默停留。
- 普通请求、流式连接和流式空闲分别设置可配置超时；SSE 每 15 秒发送心跳，网络半断开时可以及时恢复原回合。
- AI 调用采用有界线程池与并发额度，忙碌状态返回可识别错误；同角色回合锁新增超时，失败、取消和各阶段时间均会落入协调器诊断。

### 真实模型回归评测
- 制作人控制台新增可选的真实模型评测入口，固定覆盖灵梦连续性、开放探索、负伤胜利反馈和结构化环境回合四类场景。
- 评测在角色深拷贝上运行，不保存角色、任务或对话变更；报告仅记录上下文指纹、模型、Prompt 版本、耗时、token 与断言结果。
- 真实评测默认不自动运行，避免无意消耗玩家额度；浏览器回归使用模拟模型验证了完整入口与四项结果展示。

### 道具、声望与长期异变循环
- 背包支持使用、丢弃、赠礼、装备和卸下，治疗、疲劳、灵力、关系与装备状态均采用确定性结算；被消耗的装备会自动清理装备栏。
- 声望阶段提供明确但不限制探索的反馈与收益，并进入 AI 成长上下文；所有新增机制均标记为不设置地点、人物或剧情开放条件。
- 异变完成后进入余波阶段；玩家主动寻找新传闻时可开始下一轮异变，任务 ID 按周期唯一生成，完成状态、尾声和历史不会互相覆盖。

### NPC 主动性与关系连续性
- NPC 新增长期目标、离屏活动、传闻收取、最近互动和共享场景社交图；首次相遇与后续对话均可引用其目标和与其他 NPC 的关系。
- 离屏模拟会推进活动、传闻和目标状态，NPC 可基于计划主动邀请玩家；既有关系、恋爱及私密后台内容继续保留并参与连续性计算。

### 制作人控制台
- 内容编辑器新增结构化与 JSON 双模式、集合和记录选择、引用候选、增删记录、顶层差异预览与保存前干跑校验。
- 世界资料、事件、异变、地点、日程与 NPC 内容继续使用固定白名单、Schema 和跨文件引用校验；保存前自动备份，并可在控制台选择备份恢复。
- 新增真实评测、强制记忆维护、回合阶段时间线和隐私安全诊断 ZIP 导出；诊断包排除 API Key、提示词、回复正文、对话和记忆正文。

### 回合诊断与记忆维护
- 每回合记录阶段耗时、失败、回退、模型延迟以及 P50/P95 指标，制作人界面可查看最近回合的准备、生成、结算和提交时间线。
- 长期记忆新增有界去重、元数据补齐、压缩与损坏保护；语义后端或模型变化时会安全失效旧索引，并在后续召回时重建。
- 自动维护按回合限额执行，避免长存档无限膨胀；制作人仍可手动触发，现有“为何召回”诊断继续保留。

### 可选引导与无障碍输入
- 新角色新增可关闭的三步轻引导，依次提示行动、对话和日志入口；引导不锁定地点、NPC、任务或玩法，制作人角色默认跳过。
- 设置面板新增高对比度、减少动态效果、字号、浏览器本地朗读、语速、声音和 Enter/Ctrl+Enter 发送方式。
- 输入框正确识别中文输入法组合状态，不再在候选词确认时误发送；键盘焦点样式和移动端布局同步补齐。

### 旧存档兼容与验证
- 应用版本升级为 `v0.13.0`，存档与内容 Schema 升级为 V8；V1-V7 存档按顺序自动、增量、幂等升级。
- V8 修复会补齐背包、异变周期、NPC 主动性、记忆维护、诊断和引导字段；未知字段、自定义数据、既有属性、关系、身材数据及后台恋爱内容均不删除、不降级。
- 内容校验通过：20 个地点、97 个 NPC、33 份日程、55 个事件、12 个异变和 68 条世界书引用有效。
- 138 项 Python/API 测试与 8 项 Playwright 桌面/移动回归全部通过，覆盖 V8 迁移、道具结算、真实评测入口、制作人编辑恢复、记忆维护、输入法和无障碍设置。

## 2026-08-24

### 叙事质量与长篇导演
- 新增本地叙事质量评测器与固定场景基准，覆盖人物锚点、既有事实承接、重复措辞、内部编号泄漏、系统字段泄漏和自由探索限制。
- 玩家对 AI 消息的好评/改进标记会形成有界的本地评测样本，可随测试反馈包导出；不会额外上传对话。
- 新增长篇故事导演状态，持续记录当前故事弧、开放线索、世界时钟与可选延续方向，并明确保持完全开放探索，不创建地点、人物或剧情开放条件。
- 故事导演按 `turn_id` 幂等结算；恢复分支、重复请求和断线重试不会重复写入剧情节拍。

### 回合架构与统一主题
- 将回合上下文组装提取到独立 `turn_context_service`，将角色快照读写提取到独立 `snapshot_service`，缩小 `ghost` 路由与 `world_manager` 的职责范围。
- `app.css` 仅保留基础令牌和通用组件，东方同人视觉覆写集中到 `vue-game.css` 的唯一主题层。
- 清理主题文件末尾遗留的补丁符号；新增静态断言，避免浏览器静默跳过成长栏、制作人内容编辑器等后续样式。

### NPC 记忆与成长闭环
- NPC 长期记忆新增亲历/听闻/推测/既定事实来源、来源 NPC、可信度、事实键和有效/存疑/已更新状态。
- 同一事实出现冲突时保留历史条目，并依据可信度标记争议或替代关系；召回排序同时考虑可信度与事实状态。
- 旧格式字符串记忆和缺少来源信息的结构化记忆在加载时自动补齐，不覆盖原摘要、标签和模组字段。
- 新增最多 6 张的常用符卡栏、首次符卡/物品/技能等级/势力声望里程碑和逐回合成长提示；符卡栏只影响常用配置，不限制临场宣言或自由探索。

### 制作人内容编辑器
- 制作人控制台新增世界资料、动态世界书、事件池、异变库、NPC 日程、地点库和 NPC 名册的 JSON 编辑器。
- 编辑范围采用固定白名单；保存前执行 JSON Schema 与跨文件引用校验，校验失败不会写入。
- 保存成功前自动建立带时间戳的本地备份，并使用原子替换降低内容文件中途损坏风险。

### AI 服务与存档健康
- AI 层升级为 OpenAI-compatible 服务抽象，支持本地设置兼容接口地址、模型列表和当前模型；DeepSeek 继续作为默认配置。
- 保留 `DEEPSEEK_API_KEY`、加密 Key、本地 `.env` 与系统环境变量的既有读取优先级；自定义地址和模型名拒绝控制字符，避免本地配置注入。
- 新增存档健康检查、修复前快照、角色导入预检、角色导出、存储统计和存档归档接口。
- 可修复的核心字段类型损坏会先保存异常原值到 `recovered_invalid_fields`，再恢复为可升级结构；主存档不可解析时可从最近有效快照恢复。

### 发布工程与桌面诊断
- 新增 Windows GitHub Actions 质量门禁，依次执行前端/Python 静态检查、内容校验、Ruff、叙事基准、Python/API 测试、Playwright 浏览器回归、PyInstaller 构建与 EXE 冒烟测试。
- 新增开发依赖锁定、Ruff 配置、发布文件 SHA-256 清单生成器和可选 Authenticode 签名脚本。
- 桌面启动新增原子 `runtime.json` 与 `startup-diagnostics.json`，记录预检、服务配置、健康等待、窗口和关闭阶段；启动失败时保留原因和日志路径。
- 修复启动预检把 `data_dir` 同时作为位置参数和诊断详情字段传入、导致打包版在服务创建前抛出 `TypeError` 的问题；新增参数冲突回归断言。
- 干净测试包新增包内逐文件清单与 ZIP 外部校验清单，空 `.env` 只包含无密钥的默认兼容服务配置。

### 阅读与无障碍
- 设置面板新增 85%-125% 的玩家字号调节，启动时自动应用本机偏好，不按视口宽度缩放字体。
- 新增默认关闭的浏览器本地剧情朗读与语速调节；文本只交给系统浏览器语音引擎，不发送到额外服务。
- 流式回复的读屏提示改为简洁的“生成并结算中/可以继续行动”状态，避免逐字重复播报；不支持语音输入的浏览器会显示明确禁用态。

### 兼容性与验证
- 存档 Schema 保持 V7；V1-V6 测试存档继续自动增量升级，未知字段、原属性、关系、记忆、模组数据及后台恋爱内容均不删除、不降级。
- 新增字段均采用缺失补齐与幂等更新，不把故事导演、符卡栏、里程碑或任务当作探索开放条件。
- 最终 126 项 Python/API 测试、5 项叙事基准、33 个 JavaScript 模块、内容 Schema/引用校验与 7 项 Playwright 桌面/移动测试全部通过。
- 已重新构建并替换根目录 `touhou.exe`；最终 `v0.12.0` 构建为 `229,833,339` bytes，SHA-256 为 `42D5D3C3CDD9CAB56E5FF5BAAF6A3EBBB30284755C740233144714861B8302AF`。
- 新 EXE 与 ZIP 解压副本均通过隔离冒烟，覆盖系统环境变量 Key 回退、创建角色、LangGraph 回合、重复回合幂等、checkpoint 与正常关闭。
- 已重新生成 `release/touhou-test-package.zip`；包内无存档、日志、config、checkpoint 和已有 API Key，ZIP SHA-256 为 `F296C4E69BFDFD64944C840AF8ED4302DCBF6E07997C0EDC4D36819840D67FD1`。

## 2026-08-23

### 回合细分状态修复
- 修复 `TurnCoordinator.set_state` 中状态写入语句位于提前 `return` 之后、导致代码不可达的问题。
- `preparing`、`generating`、`settling`、`checkpoint_cleanup` 等细分阶段现在会正确更新当前状态、更新时间与阶段时间戳。
- `queued`、`running`、`committed`、`failed`、`cancelled` 等基础状态机、同角色串行和同回合请求共享行为保持不变。
- 新增真实协调器生命周期回归测试，验证从排队到提交的阶段顺序和 `recovered` 附加状态；完整 Python/API 回归测试共 105 项通过，前端 32 个模块语法检查通过。
- 已重新构建并替换根目录 `touhou.exe`；最终 `v0.12.0` 构建为 `230,620,227` bytes，SHA-256 为 `7F47A61169301300EC827D4A9BBC3FC7E7AD6D7C8F99A5A4D94427753014F0F8`。
- 新 EXE 隔离冒烟测试已通过创建角色、LangGraph 环境回合、重复回合幂等、checkpoint、系统环境变量 Key 回退与正常关闭验证。

### 状态接口与恢复体验补记
- 回合状态接口在执行期间不再长期停留于笼统的 `running`，现在可返回准备、生成、结算和清理恢复数据等真实阶段。
- SSE 断线重连与普通请求轮询可依据 `settling`、`checkpoint_cleanup` 正确显示“正在完成结算”，避免玩家误以为回合已经卡死。
- 制作人控制台中的最近回合阶段、更新时间和阶段时间戳恢复可信，可用于定位模型生成、规则结算或 checkpoint 清理环节的耗时。
- 对不存在的角色/回合调用 `set_state` 仍保持安全忽略；`recovered` 等附加状态字段继续按调用方要求更新。

## 2026-08-20

### 系统环境变量 API Key
- 未在游戏内保存 API Key、项目 `.env` 也没有有效 Key 时，自动读取玩家进程环境中的 `DEEPSEEK_API_KEY`。
- 修复空 `.env` 占位符覆盖 Windows 系统环境变量的问题；读取优先级为本机加密存储、旧 `.env` 配置、系统环境变量。
- 系统环境变量中的 Key 仅在当前进程内使用，不写回 `.env`，也不复制到 `config/api_key.dat`。
- 设置面板会显示 Key 来自“系统环境变量”，状态接口只返回掩码和来源，不返回完整 Key。
- 新增配置解析、接口隐私及独立进程回退测试；完整 Python/API 回归测试共 104 项通过，前端 32 个模块语法与内容校验通过。
- 已重新构建并替换根目录 `touhou.exe`；最终 `v0.12.0` 构建为 `230,620,054` bytes，SHA-256 为 `419AEEA4D7F057C232F9A001BD00F46C4AD82C2F0C6418DDBEEF962BAA5A6DFB`。
- 新 EXE 隔离冒烟测试已通过系统环境变量 Key 回退、状态接口隐私、不持久化环境变量 Key、创建角色、LangGraph 回合、checkpoint 与正常关闭验证。

### 配置与打包边界补记
- 启动时先保留操作系统进程环境快照，再读取 `.env`；空占位符不再污染后续配置解析，同时继续兼容旧版非空 `.env`。
- API Key 来源被明确区分为本机加密存储、旧 `.env`、系统环境变量和未配置四种状态，前端只消费来源标识与掩码。
- EXE 冒烟脚本新增系统环境变量 Key 专项验证，自动断言打包版可以识别 Key、接口不会返回完整凭据、运行目录不会生成 `api_key.dat`。
- 冒烟测试结束后恢复原进程环境变量并删除隔离数据目录，避免测试用虚拟 Key 或临时运行状态影响开发环境。

## 2026-08-19

### 唯美主题视觉重做
- 前端整体视觉从「墨黑暗色」迁移为「薄樱·和纸·金繕·月青·藤紫」的东方 Project 唯美浅色主题；应用版本保持 `v0.12.0`，存档结构保持 V7。
- `css/app.css` 新增统一设计令牌：和纸白 `#FBF8F1`、淡墨 `#2A2A2A`、樱粉 `#F8C4D5`、金 `#B78F45`、月青 `#A8D8E8`、藤紫 `#B19CD8`、柔朱 `#C05A68`，以及 8/12/16px 圆角、柔和长投影、`cubic-bezier(.25,.6,.3,1)` 缓动曲线。
- 正文字体统一为明朝/宋体系（Yu Mincho → MS Mincho → SimSun → Songti SC），标题保留衬线印章风格并加大字距。
- 实现方式为「只追加」覆写层：两份 CSS 文件末尾新增唯美覆写段，原有规则与旧变量令牌全部保留，未改动任何 Vue 模板、组件拆分、API 调用与 LangGraph 流程。

### 界面模块焕新
- 对话流：和纸白气泡配金色左边线，玩家气泡为樱粉渐变，NPC 对话气泡为月青，系统旁白为藤紫胶囊居中；行距放宽至 1.9，左侧叙事印记改为圆形樱印。
- 输入区改为白磁底描金细线，快捷建议胶囊化，发送按钮为樱粉渐变并加大字距。
- 地图地点改为「境界札」圆角白卡，当前地点以樱粉边线与樱雾渐变标识；危险度标签改为苔绿/金/柔朱三档细线胶囊。
- NPC 头像改为圆形缘分色描边；缘分录关系值改用藤紫书写；任务卡加入圆形金「札」钉。
- 异变进度条改为圆角胶囊槽与樱粉/金色渐变填充；工具栏徽章全部胶囊化、柔彩化。
- 弹窗统一为 16px 圆角「卷轴」配樱色晕染头部；设置、快照、详情、制作人控制台共用同一套唯美质感。
- 启动画面改为「月下樱散」：和纸底加缓漂樱瓣/藤影径向渐变；英雄横幅遮罩改为晨光渐变，博丽神社场景图自然透出。
- 新增纯 CSS 樱瓣飘零背景层（角色选择屏与游戏舞台），装饰位于内容下层，不影响交互。

### 兼容、主题与验证
- 主题切换保留：默认主题为「薄樱」浅色，`light-theme` 变为更明亮的「晴日」变体。
- hover、键盘 focus-visible、对比度与禁用态全部保留；交互动效统一放缓至 300ms 以上，`prefers-reduced-motion` 继续全局禁用动画。
- V7 存档、NPC 关系、对话历史、任务与地图展示完全兼容；本次 `git diff` 仅涉及 `css/app.css` 与 `css/vue-game.css` 两个文件，无新增依赖。
- 107 项 Python/API 测试通过（另有 5 项关系服务旧测试在本次改动前即已失败，与 CSS 无关）；32 个 JavaScript 模块语法检查通过。
- 7 项 Playwright 端到端测试全部通过，覆盖完整可玩闭环、无副作用改写、V7 分支重载及桌面/移动端视觉截图。
- 二轮打磨：全部红色实底印章改为白底朱文细描边印，对话舞台、侧栏、气泡与顶栏引入磨砂玻璃，滚动条改为细轨圆润滑块；修复「宣言行动」按钮折行。
- 已重新构建并替换根目录 `touhou.exe`；本次 `v0.12.0` 构建为 `230,619,421` bytes，SHA-256 为 `610098949A7259C31B065D5A04328980432F27DF971ED2AC60CCCEBBE01F9EF3`。
- 新 EXE 独立端口冒烟测试通过：版本接口 `v0.12.0`、健康检查与正常关闭均正常，测试数据目录已自动清理。
- 已重新生成 `release/touhou-test-package.zip` 分发测试包，仅含新 EXE、启动/停止脚本、玩前必读与空 Key `.env`，不含存档、世界运行数据或 checkpoint。

## 2026-07-29

### LangGraph 回合编排
- 应用版本升级为 `v0.12.0`，存档与内容结构继续保持 V7。
- 新增 `TurnInput`、`TurnContext`、`TurnOutcome` 可序列化契约，并以 `TurnOrchestrator` 统一环境行动与 NPC 对话的后处理流程。
- 两条回合链改为在内存中完成规则、成长、关系、记忆、事件、任务、异变和后果结算，回合末通过 `save_turn_bundle` 一次提交角色与任务。
- NPC 对话和环境行动均接入 LangGraph Functional API；模型生成与响应契约解析可在异常中断后从本地 checkpoint 恢复。
- 保留 `TOUHOU_LANGGRAPH=0` 兼容回退开关，旧路径与新路径共用相同结算器和存档格式。

### 幂等、隐私与旧存档
- 关系、NPC 记忆、开放事件、动态事件、符卡记录、任务与成长结算均增加 `turn_id` 去重，重复请求不会重复增加数值或内容。
- 旧存档加载时按需补齐关系和规则回合收据字段；旧任务文件按需补齐已应用回合列表。升级只增加缺失字段，不删除或覆盖未知字段、既有属性、关系、记忆、模组数据和后台恋爱内容。
- 角色 JSON、任务 JSON、V7 迁移与快照继续作为唯一游戏状态源；LangGraph SQLite 不写入角色存档，也不改变存档版本。
- checkpoint 保存在本地 `DATA_DIR/runtime/turn_checkpoints.sqlite3`，成功提交后删除对应 thread，只保留被中断的运行用于恢复。
- 默认关闭 LangSmith/LangChain 云端追踪，不上传提示词、回复或角色状态。

### 对照、测试与打包
- 30 回合模拟模型基准确认新旧路径关键结果完全一致；LangGraph 冷启动约 `19.83 ms`，稳定后每回合增加约 `7.04 ms` 本地开销。
- 故障恢复测试确认模型任务完成而解析中断后，同一 thread 恢复不会再次调用模型。
- PyInstaller 打包增加 LangGraph、异步 SQLite 与 checkpoint 依赖；EXE 由 `224,068,108` bytes 增至 `230,622,913` bytes，增加 `6.251 MiB`（`2.925%`）。
- 打包版隔离测试已通过创建角色、环境行动、重复 `turn_id`、SQLite checkpoint、健康接口、版本接口与正常关闭。
- 89 项 Python/API 测试、内容 Schema 与引用校验、JavaScript 语法检查全部通过；7 项 Playwright 浏览器测试覆盖完整主循环、流式失败回退、NPC 对话、分支重载和桌面/移动视觉。
- 当前离屏 NPC 系统仍是轻量确定性模拟，不采用 Graph API；仅在多 AI NPC 并行推演、复杂状态合流或人工中断审核出现后再评估。
- 详细边界、性能数据、回退方式与 Graph API 采用条件记录于 `docs/langgraph-migration.md`。

### 回合并发与事务强化
- 新增按角色串行的回合协调器；同一 `turn_id` 的 SSE、普通请求和断线重试共享同一个在途任务，不会重复调用模型或重复结算。
- 角色与任务增加向后兼容的 `state_revision`；旧存档缺少时自动按 0 补齐，回合提交通过 revision 校验阻止旧快照覆盖较新存档。
- 动态地点改为在内存中暂存，并与角色、任务一同写入可恢复事务日志；事务中断后可幂等补齐三类数据。
- checkpoint 增加输入摘要、模型、工作流版本和 Prompt 契约版本校验；相同 `turn_id` 被用于不同输入时返回冲突，不复用错误结果。
- 环境行动与 NPC 对话统一经由 `TurnRunner` 完成协调、准备、生成、结算、提交和 checkpoint 清理。

### 检查点恢复、隐私与回退
- checkpoint 清理改为尽力执行；清理失败不会把已经提交的成功回合改成错误响应，命中回合收据时也会清理残留 thread。
- 增加 72 小时默认保留期、200 个 thread 上限、WAL、忙等待、首次初始化锁和超期回收。
- SQLite 损坏时会隔离旧文件并重建；LangGraph 或 SQLite 初始化不可用时仅将当前回合回退到直接模型调用。
- LangGraph、aiosqlite 改为延迟导入，`TOUHOU_LANGGRAPH=0` 在依赖缺失时仍可正常启动旧路径。
- 设置面板新增本地回合恢复数据计数与清除入口；清除不影响角色存档。
- 新增白名单式 `scripts/package-test.ps1`，测试包只包含运行文件和空 Key 配置，不包含 checkpoint、存档或运行目录。

### 恢复体验、上下文与制作人诊断
- 新增回合状态与显式取消接口；网络断线时前端按原 `turn_id` 等待恢复，玩家主动点击停止时才取消权威回合。
- 前端会显示“正在恢复本回合”和“正在完成结算”，恢复完成后继续使用原结果，不产生第二次状态变化。
- Prompt 上下文按世界设定、玩家状态、NPC、历史、摘要、任务、记忆、回响和离屏动向分别分配字符与 Token 预算，硬规则优先保留。
- NPC 记忆召回记录关键词、本地语义、向量语义、高重要度和近期等命中原因及边际字符成本。
- 仅制作人控制台显示 Functional API 状态、恢复标志、工作流耗时、checkpoint 数量、最近回合阶段、上下文预算和记忆召回原因。

### 自动评测与最终验证
- 新增 6 个固定模型响应场景，覆盖休息恢复、调查成长、符卡确定性裁定、制作人绝对优势、异变完成后停止倒计时和非法响应无副作用，结果为 `6/6`。
- 新增同回合单飞、同角色串行、SSE 断线、主动取消、revision 冲突、输入摘要冲突、依赖缺失回退、动态地点事务和打包隐私测试。
- V1-V6 测试存档继续自动升级到 V7；迁移保持只追加缺失字段，不删除未知字段、关系、记忆、恋爱后台设定或自定义数据。
- 最终验证通过 101 项 Python/API 测试、32 个 JavaScript 模块语法检查、内容 Schema 校验和 7 项 Playwright 端到端测试。
- 已重新构建并替换根目录 `touhou.exe`；最终 `v0.12.0` 构建为 `230,655,498` bytes，SHA-256 为 `47DA00C765BE0218FE1ADA01A910EB0386F1964763A784C21988F45AC02B576E`。
- 新 EXE 的隔离冒烟测试已通过首页、健康与版本接口、创建角色、LangGraph 环境回合、重复 `turn_id` 幂等、SQLite checkpoint 和正常关闭验证；内置世界资源不含角色存档，构建未包含 `.env`。

## 2026-07-26

### Vue 单架构与后端拆分
- 游戏主界面、聊天消息、NPC 列表、地图、线索板、状态栏和输入区统一由 Vue 组件负责，移除旧 DOM 挂载链与旧 CSS 覆盖链。
- API Key 设置、制作人控制台、角色入口和游戏内模态窗口继续保持 Vue 单根管理；面向开发者的运行标识与调试信息只在高权限角色中可见。
- 将角色记录、任务、快照、关系、反馈与消息操作拆至独立路由，制作人控制台、回合裁定、后果、离屏人物、记忆、关系策略和内容校验分别由领域服务负责。
- 公开路由地址与前端调用方式保持兼容，单世界入口继续固定为 `world_touhou`。

### 旧存档兼容与内容校验
- 存档 V1-V6 测试样本可自动升级到 V7；迁移只追加缺失字段，保留未知字段、自定义内容、既有属性、任务、关系、记忆和后台内容设定。
- 首次升级会在 `_migrations` 写入不可变的原始备份与迁移报告，重复加载不会重复迁移或覆盖原始备份。
- 旧对话消息自动补齐稳定消息 ID、评分字段和改写候选数组；旧存档无需手工处理即可使用新版消息功能。
- 为地点、NPC、日程、事件、异变和世界书增加 JSON Schema、稳定 ID、重复项、别名及跨文件引用校验。
- 当前内容校验覆盖 20 个地点、97 个 NPC、33 份日程、55 个事件、12 组异变和 68 条世界书。

### 世界后果、离屏人物与记忆
- 玩家行动会形成直接世界影响、延迟后果、地点与势力变化、传闻和可追溯记录；这些结果只改变叙事反馈，不增加地点开放条件。
- NPC 按游戏时间进行确定性的离屏活动模拟，支持行程、事件与近期动向注入，同时保留原地点回退，避免侧栏人物被日程清空。
- 长期记忆支持可选本地语义向量；未安装模型、未配置模型或模型加载失败时自动使用离线字符向量检索，不影响游戏启动。
- 制作人控制台可查看当前记忆后端、模型运行状态和最近上下文注入诊断。

### 符卡与关系系统
- 符卡结算新增命中、擦弹、失误、收取、消耗、连胜、熟练等级、符卡特性与对手适应记录；同一输入和状态保持确定性。
- 玩家状态、疲劳、伤势、灵力和熟练度继续实际参与回合裁定；制作人角色保持绝对胜利、无消耗与最高能力。
- 关系推进新增阶段节奏、明确拒绝、边界与冷却处理，避免单回合从初识跳到最高关系。
- 恋爱内容继续保留；更深入的后台内容仅在玩家年龄已验证且 NPC 明确为成年时进入上下文。前端继续使用克制的关系文案。
- 制作人控制台的关系修改保持直接覆盖，不受普通关系节奏限制。

### AI 稳定性与无副作用改写
- 同步与流式模型调用都支持限流、超时和网络错误重试，并可在当前模型不可用时切换备用模型。
- 超长提示词会在本地压缩中段上下文，保留开头硬性规则、关键索引和最近行动；制作人控制台显示实际模型、尝试次数、降级和压缩状态。
- 聊天消息“重写”改为最多 4 个可切换的措辞候选，不再重新执行玩家回合。
- 改写只润色已发生叙事，不改变时间、任务、关系、记忆、物品、战斗、玩家状态、后果链或 NPC 模拟。

### 发布清理与自动测试
- 应用版本升级为 `v0.11.0`，存档与内容结构保持 V7。
- 桌面启动等待由固定 20 秒调整为可配置的 60 秒，兼容首次解压与安全扫描较慢的电脑；服务线程提前退出时会立即显示真实故障，并清理失效运行文件。
- EXE 冒烟测试改用独立随机端口并校验对应运行实例，避免误连残留服务；成功后自动清理测试进程和临时数据。
- 原生 WebView2 初始化失败时自动回退系统浏览器，后端服务与退出清理仍保持正常。
- 清理旧世界一次性生成脚本、过期测试意见和泄露隐藏入口的早期启动草稿，更新正式启动说明。
- 新增干净内置世界同步脚本，构建数据包含正式 Touhou 内容但不包含角色存档。
- 83 项 Python/API 测试、内容 Schema 与引用校验、JavaScript 语法检查全部通过。
- 7 项 Playwright 浏览器测试全部通过，覆盖 Vue 启动、Key 隐私、隐藏模板、主题、20 个地点场景、完整主循环、无副作用改写、V7 分支重载及桌面/移动端视觉检查。
- 根目录 `touhou.exe` 已替换为最终 `v0.11.0` 构建；独立端口首次启动、正式本地数据目录启动、健康接口、首页、会话令牌、关闭流程和零残留进程检查均通过。

## 2026-07-24

### NPC 头像资源补全
- 参考 Touhou Wiki 的角色设定页与官方游戏立绘/精灵图，为露米娅、大妖精、蕾蒂、莉莉白、莉格露、米斯蒂娅、键山雏、今泉影狼和赤蛮奇新增原创同人头像。
- 头像统一为 1254×1254 方形动画风格半身构图，并按角色能力与常驻地点配置独立背景。
- 保留角色关键识别特征，包括露米娅的发侧御札、大妖精的黄色发结与金色翼、莉莉白的白羽翼与红色波纹边饰、莉格露的触角和红里黑披风、键山雏的下颌前发结等。
- 文件分别使用 `npc_rumia.png`、`npc_daiyousei.png`、`npc_letty.png`、`npc_lilyw.png`、`npc_wriggle.png`、`npc_mystia.png`、`npc_kagiyama.png`、`npc_kagerou.png` 和 `npc_sekibanki.png`，可由现有 `/avatars/{npc.id}.png` 规则自动命中。
- 本次仅增加静态头像资源，不修改 NPC ID、角色数据或存档结构，旧存档无需迁移。

### NPC 头像资源补全（第二批）
- 继续参考 Touhou Wiki 的角色设定页与官方游戏、漫画形象，为桑尼·米尔克、露娜·切云德、斯塔·萨菲娅、露娜萨·普莉兹姆利巴、梅露兰·普莉兹姆利巴、莉莉卡·普莉兹姆利巴、梅蒂欣·梅兰可莉、寅丸星和物部布都新增原创同人头像。
- 三月精分别保留红白日光、黑白月相与蓝色星纹设计；骚灵三姐妹分别使用结构完整的小提琴、铜管乐器和带翼键盘，并区分月牙、太阳与流星帽饰。
- 梅蒂欣保留铃兰、毒雾与苏小姐；寅丸星保留虎纹发色、莲花饰、宝塔、连续对齐的长枪和背后布环；物部布都保留乌帽子、彩色结绳、狩衣与瓷盘。
- 文件分别使用 `npc_sunny.png`、`npc_luna_c.png`、`npc_star.png`、`npc_lunasa.png`、`npc_merlin.png`、`npc_lyrica.png`、`npc_medicine.png`、`npc_shou.png` 和 `npc_futo.png`，可由现有 `/avatars/{npc.id}.png` 规则自动命中。
- 本批仍只增加静态头像资源，不修改 NPC ID、角色数据或存档结构，旧存档无需迁移。

## 2026-07-23

### 地点场景资源补全
- 参考 Touhou Wiki 的地点设定与官方游戏场景图，为人间之里、雾雨魔法店、魔法之森、永远亭、白玉楼、地灵殿、命莲寺、妖怪之山、月之都、地狱、太阳花田、神灵庙、后户之国、畜生界、虹龙洞集市和梦境世界新增原创同人场景背景。
- 全部场景统一为 1672×941 的宽屏动画背景，无人物、无文字、无水印，保持现有视觉小说界面的构图和可读性。
- 扩展场景图自动匹配表，20 个基础地点均可按现有中文场景名直接命中独立背景，不再回退到博丽神社；旧存档无需迁移。
- 新增场景资源自动测试，校验全部图片的文件格式、画幅、静态路由响应和实际 CSS 背景应用。
- 完整回归测试通过：59 项 Python/HTTP 测试与 5 项 Playwright 浏览器测试全部成功。

## 2026-07-22

### 世界书与长期剧情记忆
- 世界书内容版本升级到 V6，由 3 条扩充至 68 条，覆盖幻想乡基础规则、符卡规则、20 个主要地点、主要势力与 34 名高频 NPC。
- 世界书召回新增命中总数、排除词、无效条目、互斥组冲突与预算耗尽诊断；仍按场景、NPC、关键词、优先级和字符预算动态注入。
- 新增长期剧情摘要，离线整理近期故事弧、玩家选择、关键事件、未完成线索和关系要点，不额外消耗 AI 请求。
- 删除历史、覆盖快照或建立分支时会从当前历史强制重建摘要，避免旧时间线的未来信息残留。

### 异变、人物事件与自由探索
- 异变内容由 3 组扩充至 12 组，加入春雪、信仰风暴、伪日、梦境泄漏、希望面具、市场所有权、兽灵、后户与四季等后续事件。
- 新增 40 条高频 NPC 个人事件与 15 条地点偶遇，支持事件链、冷却、关键词触发和去重。
- NPC 可依据个人事件、当前异变、临时约定和关系阶段改变行程，也可在不在场时主动来信或发出邀约。
- 所有新增异变与事件仅提供可选线索和叙事钩子，不设置地点开放条件，不限制玩家自由移动或探索。

### 物品、声望与关系闭环
- 新增结构化行囊，支持获得、移除和使用物品；恢复药、食物、茶点和灵力道具可实际改变伤势、疲劳与灵力。
- 旧版 `inventory`、`resources.道具` 和 `resources.药材` 会自动索引到新行囊，不删除原字段。
- 新增势力声望变动与历史记录，完成当地线索、帮助居民或造成破坏会产生确定性影响。
- NPC 关系在保留旧文本关系与历史的同时新增数值和阶段，用于个人事件、主动邀约与 NPC 行程判断。
- 回合变化只显示本轮实际发生的物品、声望、关系和事件变化。

### 后端架构与单世界清理
- 环境互动与 NPC 对话统一使用提示词渲染和回合结算服务，任务、时间、规则、物品、声望与异变只通过同一结算入口写入。
- NPC 工作记忆逻辑迁移到独立服务；制作人控制台迁移到独立路由，并在注册时移除旧路由入口，原 API 地址保持兼容。
- 正式运行接口固定为 `world_touhou`，移除创建、删除、扫描和切换其他世界的公开路由与前端按钮。
- 旧世界索引即使记录了其他当前世界，也会自动回到 TouHou；不会删除磁盘上的旧目录或未知存档字段。
- 清理角色生成与系统助手中的修仙示例，统一替换为幻想乡、结界、符卡和异变语境。

### AI 用量与故障诊断
- 每个角色存档累计 AI 请求次数、输入/输出/总 Token、上下文估算、最近模型、请求时间和最近故障分类。
- 玩家设置窗口新增本存档运行概况；缺少 Key、鉴权失败、限流、余额不足、超时、网络和模型故障显示为可理解提示，不泄露底层异常或 Key。
- 费用估算使用开发者可配置的本地单价；未配置时只显示 Token，不硬编码可能失效的服务价格。
- 制作人控制台继续保留更细的上下文注入与调试数据，普通玩家存档不保存完整提示词和响应。

### 存档 V6 与内容自动升级
- 存档版本升级到 V6，自动追加长期摘要、行囊、声望历史、关系进度、NPC 运行状态、事件标记和用量统计。
- V1-V5 存档首次加载时自动逐级升级；早期测试阶段已标记为 V6 但字段不完整的存档也会自动修复。
- 迁移过程只追加缺失字段，保留未知字段、模组数据、恋爱后台设定、既有属性、任务、关系、记忆、存档历史和自定义内容。
- 官方世界书、异变、日程和事件包按稳定 ID 合并，只补充缺失条目，不覆盖玩家或测试者已经修改的同 ID 内容。

### Vue、版本与自动测试
- 修复 Vue 消息对象引用不变时流式文本和普通请求回退结果显示为空的问题，聊天内容现在随每次增量与最终响应正确刷新。
- E2E 测试数据、Playwright 转译缓存和失败截图分离，避免 Windows 占用日志导致测试进程无法退出；新增总超时与服务器进程树清理。
- E2E 覆盖创建 V6 角色、流式失败回退、完成异变、线索归档、NPC 对话、快照分支和分支重载。
- 新增世界书、长期摘要、动态事件、物品声望、NPC 行程、AI 诊断、单世界接口和统一版本测试；58 项 Python/HTTP 测试与 4 项 Playwright 测试通过。
- 根目录 `version.json` 成为运行版本唯一来源，前端、FastAPI、健康检查、反馈包和 PyInstaller 构建共同使用 `v0.10.0`；`package.json` 与锁文件由一致性测试校验。

## 2026-07-16

### 本地安全与隐私
- 移除前端 `localStorage` 中的完整 API Key；启动时自动清理旧版本遗留的 `touhou_api_key` 明文。
- API Key 只提交给后端并使用 Windows DPAPI 加密保存，Vue 设置窗口关闭后立即销毁输入内容。
- 首页为每次程序启动注入随机会话令牌，所有非公开本地 API 必须携带令牌；健康检查保持可用。
- AI 调试默认不再把完整提示词和响应写入普通玩家存档，仅保留 Token、字符数和上下文统计；制作人角色仍可查看调试内容。
- 默认关闭详细调试输出，新增轮转日志 `logs/touhou.log`，避免日志无限增长。

### Vue 与后端架构
- API Key/模型设置迁移为 Vue 模态组件，不再由字符串拼接与手动事件绑定负责渲染。
- 制作人控制台迁移为 Vue 组件，保留最强状态、传送、关系、数值、资源、异变、事件、NPC 记忆和上下文调试能力。
- AI 设置接口从 `ghost.py` 拆分到独立 `settings` 路由，原 URL 保持兼容。
- 新增世界书服务、存档迁移服务、桌面生命周期服务和安全中间件，进一步缩小路由职责。

### 游戏系统
- 高频 NPC 日程迁移到 `npc_schedules.json`，扩展到博丽神社、守矢神社、红魔馆、永远亭、白玉楼、地灵殿、命莲寺等主要势力角色。
- 日程文件缺失时自动补齐，错误时回退原始地点；不设置地点开放条件，不限制玩家探索。
- 调查、交涉、生存和弹幕熟练度新增经验槽、成长阈值与阶段，旧熟练度数值原样保留。
- 异变完成任务改为同回合结算，新增交涉、符卡、仪式、调查和自由解决路径以及不同余波。
- 世界书升级为地点、NPC、关键词、优先级、排他组与字符预算联合召回；制作人控制台显示本轮实际注入条目。

### 旧存档升级
- 存档版本升级到 V5，显式记录迁移历史、技能经验和异变解决路径。
- 兼容缺少 `world_id` 的更早期存档，自动归入 `world_touhou`。
- 所有迁移只追加缺失字段，不删除未知字段、模组字段、任务、关系、记忆或恋爱后台设定。
- 重复加载不会重复迁移、重复结算异变奖励或重复执行同一回合。

### 自动测试与桌面打包
- 新增 FastAPI 集成测试，覆盖会话令牌、创建角色、旧档加载、行动结算和回合幂等。
- 新增 Playwright + 系统 Edge 端到端测试，覆盖 Vue 启动、旧 Key 清理、设置窗口、主题和受保护 API。
- 自动测试共 43 项 Python/HTTP 测试与 3 项浏览器测试通过。
- 新增最小运行依赖清单，PyInstaller 排除未使用的 NumPy、Pandas、SciPy、Matplotlib 等大型依赖。
- EXE 从约 190.1 MB 降至 129.0 MB，体积减少约 32.1%。
- 桌面版改用原生 WebView 窗口，支持单实例、端口冲突自动回退、无控制台运行和退出时同步关闭后端；缺少 WebView 时自动回退默认浏览器。
- 根目录 `touhou.exe` 已重新构建并替换，原生窗口、首页、会话令牌、受保护 API 与退出流程均通过实际测试。

## 2026-07-10

### AI 稳定性与开发调试
- 环境互动与 NPC 对话新增 Pydantic 响应契约，统一校验任务、记忆、地点变化和符卡结果；格式异常时返回可重试提示，不再写入不完整状态。
- AI 客户端增加自动重试，并统一 JSON 清理与容错解析逻辑。
- 制作人控制台新增实际输入、输出和总 Token 用量；接口未返回用量时保留字符估算作为参考。
- 本地 API 的 CORS 范围收紧为 `localhost` 与 `127.0.0.1`，减少桌面版被外部网页跨域调用的风险。

### 存档一致性与运行数据
- 角色写入新增逐角色锁、回合 ID 幂等收据和角色/任务联合事务日志，流式请求回退时不会重复结算同一回合。
- 联合写入异常中断后会在下次加载时自动恢复，保留原子写入和历史快照机制。
- 打包版默认把世界、存档和配置迁移到 `%LOCALAPPDATA%/TouHou`；保留 `portable.flag` 与 `TOUHOU_PORTABLE=1` 便携模式。
- 旧版 EXE 同目录数据首次启动时自动迁移且不覆盖新数据；旧存档继续自动补齐新增字段。
- Windows 打包版 API Key 改用当前用户 DPAPI 加密保存，旧明文 Key 首次启动时自动迁移并清空 `.env` 对应值。

### 异变、日程与成长闭环
- 异变定义迁移到 `incidents.json`，新增“红雾回响”和“永夜碎片”后续异变，可在前一异变结束后通过自由调查新传闻继续推进。
- 后续异变不设置地点开放条件或探索限制，玩家仍可随时前往所有地点。
- 新增博丽灵梦、雾雨魔理沙、东风谷早苗等高频 NPC 的昼夜日程；未配置日程或旧地点数据始终保留兼容回退，避免侧栏 NPC 为空。
- 新增调查、交涉、生存三类熟练度；对应行动会成长，并影响异变调查、战前准备与行动疲劳。
- 环境互动和 NPC 对话共用时间推进与任务变更服务，完成任务幂等，等待异变期间不再扣减倒计时。

### 架构与测试
- 抽离 AI 契约、回合结算、NPC 日程、密钥存储等后端服务，删除退出运行链的旧 `js/ghost/ui/render.js` 渲染器。
- 新增 AI 契约、运行数据迁移、DPAPI、存档事务、连续异变、NPC 日程、角色成长和回合推进测试。
- 前后端语法检查、本地首页、健康接口、地图与 NPC 查询冒烟测试通过；自动测试共 34 项通过。
- 重新构建并替换根目录 `touhou.exe`；新 EXE 的健康接口与内置网页冒烟测试均返回 200，旧 EXE 和历史测试日志已移入 `release/archive`。

## 2026-07-02

### 记忆、Vue 架构与异变闭环
- 修复长期记忆时间衰减函数对真实 `created_at` 返回空值的问题，兼容普通 ISO、时区和 `Z` 时间格式。
- Vue 游戏界面成为唯一主渲染入口；聊天、NPC、地图、线索和状态刷新统一通过响应式控制器完成，旧 `ghost/ui/render.js` 退出主调用链。
- 新增确定性异变生命周期：调查进展、异变威胁、发现、调查、对决、余波和一次性结算；线索继续保持开放记录，不增加地点或探索限制。
- 环境互动与 NPC 对话会即时同步异变进度；状态变化兼容数值增减和旧版起止值两种返回格式。
- 新增 `incident_state` 自动迁移，保留旧 `time`、任务、属性和记忆字段；已完成异变的旧档不会重复获得结算奖励。
- 统一 `npm test` 自动测试入口，递归检查全部 JavaScript、编译后端 Python，并自动执行全部 `test_*.py` 回归测试。

## 2026-07-01

### 高频 NPC 头像扩充（三）
- 新增上白泽慧音、犬走椛、二岩猯藏、摩多罗隐岐奈、纯狐、赫卡提亚、宇佐见堇子、村纱水蜜和封兽鵺九名角色头像。
- 生成前参考东方 Project Wiki 的人物设定与角色图片，保留慧音的人形态学者帽、椛的枫叶盾、猯藏的圆眼镜与狸尾、隐岐奈的后户、赫卡提亚的三颗世界球、村纱的船锚及鵺的异形翼尾等辨识特征。
- 根据测试反馈再次重绘小野冢小町，强化其成熟丰满的官方同人常见体型特征，并修复手掌与镰刀刀柄错位，确保刀柄从镰刃接头到画面下缘连续共轴。
- 废弃帽饰错误的上白泽慧音初稿，按参考资料改为紧凑低矮的蓝色学者帽，并保留人形态、史书与寺子屋教师意象。
- 新头像统一使用 `/avatars/<npc.id>.png` 命名，可被 Vue 与旧版兼容头像规则自动命中。

### 高频 NPC 头像扩充（二）
- 新增橙、河城荷取、灵乌路空、火焰猫燐、圣白莲、丰聪耳神子、小野冢小町、四季映姬和多多良小伞九名角色头像。
- 生成前参考东方 Project Wiki 的角色设定与图片，核对发色、服装、帽饰、武器、种族特征和标志性道具。
- 灵乌路空保留右臂控制棒、胸前神眼、黑翼与星空披风；火焰猫燐保留双辫、猫耳和两条火焰猫尾。
- 丰聪耳神子保留角状浅发、紫色耳罩、笏板与光剑；多多良小伞保留异色瞳和独眼长舌唐伞。
- 根据测试反馈重绘丰聪耳神子与小野冢小町：神子改为狐狸耳轮廓的尖锐外展发束，小町恢复成熟高挑、丰满体型，同时保留双马尾珠饰、蓝白服、铜钱腰带与镰刀。
- 新头像使用 `/avatars/<npc.id>.png` 命名，可被 Vue 与旧版兼容头像规则自动命中。

## 2026-06-30

### Vue 游戏界面重构
- 游戏主界面、顶部角色状态、聊天消息、NPC 列表、地图、任务栏和行动输入区迁移为真正的 Vue 组件。
- 新增统一的 Vue 游戏状态桥，旧有世界、对话、任务和存档模块只负责业务数据，不再直接拼接主界面 HTML。
- 聊天消息操作、行动建议、NPC 交互、地图移动、任务追踪与输入提交统一使用 Vue 事件，修复重复绑定造成的重复请求风险。
- 新增独立的 `vue-game.css` 主题层，以 `th-` 命名空间隔离主游戏界面，停止依赖旧样式文件后段覆盖前段的 CSS 链。
- 重建朱红、和纸、金色、湖水青与草木绿组成的东方同人视觉体系，并补齐昼夜主题与手机侧栏布局。
- 保留原有后端 API、角色状态结构和存档数据，旧存档无需手动转换即可进入新版界面。

### 高频 NPC 头像扩充
- 新增十六夜咲夜、射命丸文、魂魄妖梦、藤原妹红、芙兰朵露、红美铃、铃仙、洩矢诹访子和八云蓝九名角色头像。
- 生成前逐一参考东方 Project Wiki 的人物设定与角色图片，核对服装、发色、武器、帽饰、种族特征和标志性道具。
- 芙兰朵露使用左右各四枚、总计八枚水晶的黑色枝状翅膀；魂魄妖梦保留半灵与双刀；八云蓝保留九尾；洩矢诹访子保留双眼青蛙帽。
- 新头像沿用 `/avatars/<npc.id>.png` 自动匹配，无需新增前端分支逻辑。

## 2026-06-29

### 存档加载与行动输入修复
- 统一前端内部 ES 模块导入地址，修复同一状态与 DOM 模块被重复实例化的问题。
- 修复旧存档进入游戏后误报“加载角色失败”以及行动输入始终被判定为空的问题。
- API 错误提示支持解析字符串、字段校验数组和结构化错误，不再显示 `[object Object]`。
- 已用两个现有旧存档完成后端兼容测试，并在浏览器中完成加载、输入与提交回归。

### 顶部工具栏整合
- 将角色简述、当前位置、存活状态、游戏时间、反馈导出和返回操作合并到 Vue 顶部栏。
- 删除游戏面板内重复的昼夜按钮，全局只保留一个主题切换入口。
- 补充窄屏换行布局，顶部信息不会再与游戏主体分离。

### 角色头像
- 新增蓬莱山辉夜原创同人头像，并接入 NPC 头像自动匹配规则。
- 补齐帕秋莉、爱丽丝、古明地觉、古明地恋、秦心、八坂神奈子、八意永琳、风见幽香、西行寺幽幽子和蕾米莉亚原创同人头像。
- 根据角色资料修正古明地恋的额头第三眼错误，保留胸前闭合第三眼；秦心改用格纹上衣、特殊纽扣、灯笼裙与希望之面；风见幽香改为自然撑开的标志性洋伞。
- 帕秋莉的两个历史 NPC ID 共用同一头像；新增风见幽香 `npc_yuuka` 索引并绑定太阳花田，使全部头像可被现有 ID 匹配规则直接命中。

## 2026-06-28

### 正式 SSE 流式生成
- 环境交互与 NPC 对话正式接入 SSE，不再等待完整回复后模拟逐字显示。
- 后端在模型生成结构化 JSON 时实时抽取叙事文本，结束后再发送完整任务、关系、记忆和状态结算。
- 行动按钮在生成期间切换为“停止生成”，支持主动中止请求。
- 流式接口异常时自动回退普通请求，保留原有兼容路径。

### 确定性游戏规则
- 新增后端规则服务，统一裁定符卡胜负、疲劳、伤势、灵力消耗和弹幕熟练度成长。
- 符卡结果由角色能力、熟练度、疲劳、伤势、准备行为和对手层级确定，同一状态与行为可重复得到相同结果。
- 规则预裁定会在生成前注入叙事上下文，AI 不得反转后端胜负。
- 制作人模式保持绝对优势，符卡战固定轻松胜利且不会因规则结算受伤。

### 存档时序与分支
- 角色和任务存档改为临时文件加原子替换，降低异常退出造成 JSON 损坏的风险。
- 对话推进自动创建角色与任务联合快照，每个角色保留最近 40 个节点。
- 主存档损坏时会尝试从最近快照自动恢复。
- 新增时序面板，可覆盖恢复旧节点或创建独立分支角色。

### Vue 功能迁移
- 角色记录列表迁移为 Vue 组件，不再依赖字符串拼接和重复事件绑定。
- 角色继续、删除、导出、转为 NPC、创建、导入和时序管理统一由 Vue 响应式状态控制。
- 新增 Vue 时序弹窗和分支命名流程。
- 修复角色删除请求方法与后端路由不一致的问题。

### 角色与场景素材
- 新增博丽灵梦、雾雨魔理沙、东风谷早苗、八云紫和琪露诺五名高频角色头像。
- 新增红魔馆、雾之湖和守矢神社场景背景。
- 游戏聊天背景会根据当前地点自动切换，未配置地点继续使用博丽神社背景。

### NPC 记忆 RAG
- 新增完全离线的中文字符向量与概念词扩展，不需要额外 embedding API Key。
- 记忆召回升级为本地向量相似度、关键词、重要度、使用次数和时间衰减的混合排序。
- 增加相似记忆去重，避免同类记录占满上下文。
- 保留长期摘要和旧格式记忆兼容。

## 2026-06-27

### 东方同人视觉强化
- 角色入口新增原创博丽神社场景背景，加入鸟居、结界与弹幕纹样，作为实际游戏视觉资产使用。
- 入口页从网页卡片式横幅调整为场景图上的异变标题，强化视觉小说与东方同人作品氛围。
- 移除入口页重复的《东方异变录》标题，改为“幻想乡 / 异变记录”场景导航。
- 角色记录改为御札编号与异变档案式视觉，移动端保持两列稳定操作区。
- 对话气泡新增“行 / 话 / 述 / 告”叙事印记，减少不统一的 Emoji 图标。
- NPC 无立绘时使用按角色名称生成的稳定主题色头像，方便快速区分当前遭遇角色。
- 技术运行标识保留，但仅在制作人模式角色进入游戏后显示；普通玩家界面不再展示 Vue 等技术信息。

### Vue 前端基础架构
- 前端入口升级为 Vue 3，由 Vue 管理应用外壳、启动状态、主题切换、全局加载状态和消息提示。
- Vue 运行时改为本地内置资源，不依赖 CDN，保持测试包与 EXE 离线可用。
- 新增游戏视图挂载桥接，原有角色、对话、NPC、任务和制作人控制台模块可在迁移期间继续使用。
- 游戏面板不再直接占用整个页面根节点，统一挂载到 Vue 游戏视图区域。
- 新增启动失败反馈和重新加载入口，避免模块加载异常时只显示空白页面。

### 界面与适配
- 新增统一应用标题栏、主题控制和前端运行状态标识。
- 重做全局加载遮罩与消息提示，统一成功、错误和普通状态的视觉反馈。
- 优化桌面端与移动端高度、滚动、遮罩层级和窄屏标题栏布局。
- 保留原有后端 API、世界数据和存档结构，旧存档无需转换即可继续使用。

## 2026-06-23

### NPC 长期记忆优化
- 新增后端自动记忆捕获，不再完全依赖 AI 主动返回 `memory_updates`。
- 自动记忆捕获覆盖关系变化、线索推进/完成、符卡战斗、自由探索事件、承诺、约定、救助、背叛、赠礼、秘密、称呼、亲密互动、威胁等关键事件。
- NPC 记忆条目新增 `id`、`importance`、`emotion`、`last_used_at`、`used_count` 等字段。
- 新增记忆重要性评分，综合关键词、来源、标签和显式重要度判断记忆权重。
- NPC 记忆召回从单纯关键词/最近记录升级为“关键词匹配 + 重要度 + 使用次数”的综合排序。
- 被注入 prompt 的记忆会更新召回次数和最后使用时间，便于后续保留高价值记忆。
- 新增 NPC 长期印象摘要 `npc_memory_summaries`，当单个 NPC 记忆过多时自动压缩旧记忆，避免旧内容直接丢失。
- 关系变化会自动写入对应 NPC 记忆，使关系来源长期可追溯。

### 前端与制作人调试
- NPC 详情面板新增“长期印象”显示。
- NPC 详情面板中的近期记忆会显示重要度、情绪和召回次数。
- 制作人控制台新增 NPC 长期记忆管理区。
- 制作人控制台支持新增/改写 NPC 记忆。
- 制作人控制台支持按记忆 ID 删除 NPC 记忆。
- 制作人控制台支持手动压缩指定 NPC 的长期记忆。
- 制作人控制台新增 NPC 记忆预览，显示记忆 ID、内容、重要度和情绪，便于调试。

### 兼容性
- 旧存档自动补齐 `npc_memory_summaries`。
- 旧 NPC 记忆自动补齐记忆 ID、重要度、情绪、召回时间和召回次数。
- 旧格式字符串记忆会自动迁移为结构化记忆对象。

### 待办
- 向量检索/RAG 暂不实施，后续在记忆数据结构稳定后再接入本地向量库或 embedding 检索。

## 2026-06-20

### 测试反馈修复
- 修复打包测试版侧边栏 NPC 不显示的问题。
- 修复打包版首次运行时未正确从 exe 内置资源初始化 `worlds` 数据的问题。
- 世界数据初始化逻辑改为检查关键文件：`worlds_index.json`、地点库、NPC 索引、时间线、世界观文件，缺失时自动补齐。
- NPC 查询接口兼容中文地点名、地点 id、父级区域和旧存档场景名。
- NPC 索引读取改为支持 `utf-8-sig`，避免带 BOM 的 JSON 导致解析失败。

### 启动流程修复
- `启动touhou.bat` 改回双击自动启动游戏服务并打开网页前端。
- 移除 BAT 菜单式启动流程，避免测试者误进入 `.env` 编辑。
- BAT 只负责自动创建空 `.env`、启动 `touhou.exe`、打开 `http://127.0.0.1:8000`。
- API Key 输入流程保持在网页前端弹窗中完成。

### 打包与验证
- 重新构建并替换根目录 `touhou.exe`。
- 重新生成 `release/touhou-test-package.zip`。
- 验证测试包解压后不包含 `worlds` 和旧存档。
- 验证 exe 首次启动后会自动生成世界数据。
- 验证 `博丽神社` 和 `loc_hakurei` 均可返回 5 个 NPC。
- 验证测试包 `.env` 不包含 API Key。

## 2026-06-19

### 游戏体验优化
- 新增旁白与 NPC 对话的渐进式文本显示，改善 AI 回复等待体验。
- 玩家疲劳、伤势、符卡熟练度等状态注入 AI 上下文，使状态影响叙事、行动成功率和战斗表现。
- 回合总结增加状态变化展示，便于测试确认数值系统是否生效。
- 修复玩家同时输入动作和台词后，自己的对话框多出空白行的问题。
- 修复线索推进显示内部编号的问题，改为显示线索名称。

### NPC 与世界内容修复
- 删除重复的橙 NPC，只保留 `npc_chen`。
- 修正博丽灵梦外观描述，改为黑色小皮鞋与白袜。
- 保留后台恋爱内容设定，但前端显示文案避免直白出现相关字样。

### 前端与 UI
- 强制网页标题为 `TouHou · 东方异变录`。
- 新增东方主题 favicon，并在页面加载时再次校正标题和图标。
- 新增本地 NPC 头像目录 `avatars`，支持使用 `npc_id.png` 作为头像。
- 头像缺失时自动回退为姓名首字头像。
- 新增版本标识显示。
- 新增“导出反馈”按钮，用于导出测试反馈包。

### 后端与测试工具
- 新增反馈导出接口，可打包角色快照、最近对话、任务、关系、事件和符卡记录。
- 修复 `ghost.py` 中缺少 `re` 导入的潜在运行错误。
- NPC、角色、地点相关数据读取增强兼容性。

### 打包
- 更新 PyInstaller 打包清单，加入 `avatars` 目录。
- 重新构建根目录 `touhou.exe`。
- 重新生成干净测试包。
- 测试包不包含旧存档，不包含开发者 API Key。

## 2026-06-18

### 项目命名与主题统一
- 将项目中面向玩家的旧品牌名称统一替换为 `touhou` / `TouHou`。
- 网页标题由旧名称调整为 `TouHou · 东方异变录`。
- 游戏标题从《幻想乡异变录》调整为《东方异变录》。
- 前端视觉风格向东方 Project 同人主题靠拢。

### 单世界化
- 删除或隐藏其他世界入口，只保留 TouHou / 东方世界。
- 默认世界固定为 `world_touhou`。
- 创建角色与进入游戏流程围绕东方世界重整。

### 创建角色优化
- 新增和调整多个创建模板。
- 增加完全自定义模板。
- 增加游戏制作人专用模板。
- 游戏制作人专用模板能力设定为最高级，便于测试和调试。
- 隐藏游戏制作人模式入口提示，不在普通创建角色流程中展示触发指令。

### 游戏系统优化
- 增加制作人模式专属控制台。
- 增加玩家状态、疲劳、符卡熟练度等可追踪属性。
- 符卡战斗后可影响熟练度或状态变化。
- 异变完成后倒计时状态调整为等待后续异变，避免已完成任务仍显示扩散倒计时。
- 缘分变化提示改为只显示本轮变动项。
- 东风谷早苗位置调整到守矢神社相关区域。

### API Key 与分发
- 改为首次启动由测试者自行填写 API Key。
- `.env` 中清除已有具体 API Key。
- 打包测试版时避免带入开发者 API Key。
- 打包测试版时避免带入已有存档。
- 生成可直接分发测试的 zip 包。

### 兼容性
- 旧存档保留兼容与自动升级逻辑。
- 新增字段缺失时自动补齐，降低旧存档进入新版后的报错风险。
