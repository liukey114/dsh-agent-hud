<div align="center">

# DSH Agent HUD

**给 DeepSeek Harness 的桌面悬浮任务胶囊**

不用切回 DSH，抬头一眼就知道它正在做什么、做到哪一步、花了多少。

![Platform](https://img.shields.io/badge/platform-Windows%2011-0078D4)
![Python](https://img.shields.io/badge/Python-3.10%2B-3776AB?logo=python&logoColor=white)
![Tkinter](https://img.shields.io/badge/UI-Tkinter%20%2B%20Pillow-2F6F8F)
![License](https://img.shields.io/badge/license-MIT-green)

[功能亮点](#功能亮点) · [界面预览](#界面预览) · [快速开始](#快速开始) · [接上-DSH](#接上-dsh实时进度) · [配置](#配置与自定义) · [FAQ](#faq)

</div>

---

![DSH Agent HUD 详细版](docs/images/hero-detailed.png)

> 图中为实机渲染的详细版胶囊（测试数据）。简略版与详细版可以随时在右键菜单或设置里切换。

## 这是什么

**DSH Agent HUD** 是一个常驻桌面的轻量任务浮窗，用来实时查看 DeepSeek Harness（DSH）的任务进度。

它由两部分组成，互不打扰：

- **悬浮窗** `agent_hud.py`：单个 Python 文件，Tkinter + Pillow，无边框、置顶、可拖动、不抢焦点。
- **只读旁路观察器** `watch_dsh.ps1` + `dsh_snapshot.mjs`：只读取本机 DSH 会话日志，拼出一份 `progress.json` 给浮窗看。

浮窗不依赖本地大模型，也不会为了刷新进度去调用模型或 DSH 的接口。**默认的 `local` 摘要不消耗任何 API Token。**

> [!IMPORTANT]
> 仓库根目录里的 `index.js` / `client.js` / `tracker.js` / `cordis.patch.yml` / `package.json` 是早期的 DSH 内置插件原型，**现已停用、不推荐启用**：在部分 DSH 版本上它会拖慢侧边栏并引起模型重连。现在推荐的是上面的“独立浮窗 + 只读旁路”方案。可以把它当历史代码忽略。

## 功能亮点

### 两种外观，一份任务数据

| 简略版（默认） | 详细版 |
| --- | --- |
| 实心黑鲸鱼圆章 + 当前步骤小框，**只保留真正需要抬头看的东西** | 上下双胶囊：任务标题、状态点、最后更新时间、项目、模型、当前步骤、步数、耗时、Token、缓存命中率、费用、后台任务数、错误 |
| 小框上方一条同宽的**静态流光进度条**，按任务完成比例填充 | 顶栏外沿的**液态柔光描边**：主、副两道拖尾沿胶囊轮廓顺时针流动，圆角处平滑过渡 |
| 任务结束先全亮停留，再收起成一个静下来的鲸鱼圆章；点一下圆章就唤回 | 顶部可折叠**任务目录**：总进度条 + 任务列表（可切换成左右两列展开视图） |
| 不显示日志入口、统计数字、设置齿轮；右键才有菜单 | 可选择显示**子智能体面板**：`N 个 · K 个进行中 / 全部结束`，最多展示 3 行（结束后显示最近的已完成项） |

### 它知道你“在干什么”，而不只是“调了什么工具”

当前步骤摘要按以下优先级生成：

1. **模型自报**（可选）：接上 `@local/agent-hud-prompt` 小插件后，模型会在开始任务或切换阶段时自己说一句，例如“把 DSH Agent HUD 自报插件装进 DSH，并验证提示词已经生效”“正在重做任务摘要表达”。
2. **任务目录**：优先取任务树里正在进行的那一项。
3. **实时事件**：思考 / 调用工具 / 运行命令 / 等后台 / 完成 / 报错。

详细版和简略版都能用。没有接自报插件时，也会自动回退到任务目录和工具事件，不影响使用。

### 安静、有分寸

- **任务结束后停留**：完成或空闲后先保持一致的全亮片刻（默认 **8 秒**，可调 0–30 秒），然后**一次性**切换为“隐藏成小鲸鱼圆章”或“淡化为半透明”——不是慢慢渐变。
- **点一下回来**：隐藏成圆章后，点击圆章即可唤回完整小框，并保持全亮 **12 秒**。
- **鼠标晃动隐藏**：鼠标在胶囊附近快速左右晃两下，浮窗自动收成鲸鱼圆章；移开鼠标（或点击圆章）就恢复。触发摆幅、时间窗、监控边距都能在设置里调。
- **安静模式三选一**：`淡化` / `隐藏（收成小鲸鱼）` / `始终显示`。

### 提醒与服务联动

- **心跳超时**：超过 10 秒 `progress.json` 没更新，状态点变灰/黄并显示“最后更新 X 秒前 · 心跳超时”。
- **报错高亮**：`status=error` 时描边转红/黄红警示，右下显示红色错误胶囊，悬停可看完整错误。
- **任务完成 / 有问题在等你**：如果本机装了会写 `%APPDATA%\AgentHUD\alert.json` 的辅助观察（例如 DSH 的声音提醒联动），鲸鱼圆章和步骤框会临时“接管”显示一句提醒，点击一下确认后恢复正常任务显示：

| 任务完成 | 有问题在等你 |
| --- | --- |
| ![完成提醒](docs/images/completion-reminder.png) | ![等待回答](docs/images/question-reminder.png) |

- **日志浮层**：详细版点击“查看日志 ›”，可看最近 N 行，滚轮滚动、拖右下角加宽、一键复制、Esc / 关闭退出。
- **右键菜单**：设置、切换简略/详细版、在详细版顶部显示/隐藏任务目录、摘要模式、透明度、日志行数、打开日志浮层、Flash 摘要设置、吸附到角落、退出。

### 外观完全可调

右键鲸鱼或点齿轮打开 **Agent HUD 设置**，所有个性化选项都在这里，保存后即时生效：

- **外观模式**：详细版 / 简略版。
- **流光**：琥珀金、冰川蓝、星云紫、薄荷青四个预设；也可以直接输入 `#RRGGBB` 自定义头部亮色与尾部拖色。
- **流动速度 · 滑动变阻器**：0.30×–3.00×，往右更快，实时显示一圈用时。
- **拖尾长度 · 拽尾**：6%–85%，拖尾越长，流动光带越宽。
- **动画帧率**：8–24 fps。
- **线条粗细**：1.4–5.0 px；**线条亮度**：30%–100%。
- **安静行为**：淡化 / 隐藏 / 始终显示；任务结束后停留、淡化程度、整体不透明度。
- **晃动幅度**：启用开关、触发摆幅（px）、时间窗（秒）、监控边距（px），底部有“恢复默认”。

| 设置面板 | 晃动幅度设置 |
| --- | --- |
| ![设置面板](docs/images/settings-dialog.png) | ![晃动设置](docs/images/shake-dialog.png) |

> 简略版与详细版的布局示意（带静态流光进度条的方案）：

![简略版 + 静态流光进度条布局示意](docs/images/simple-progress-layout.png)

### 轻量

- 纯 Python + Tkinter + Pillow，**无 Electron、无浏览器内核、无本地大模型**。
- 流光由独立渲染子进程预渲染，通过**匿名管道**（stdin/stdout）送给 Tk 主线程；**不在 `%TEMP%` 落帧文件**，也不持有 GIL 拖慢界面。
- 实测（Windows 11，2880×1920 @200%，详细版运行中）：稳态约 **3%–5% 单核 CPU**，工作集约 120–130 MB。静态或隐藏状态 CPU 更低。
- 高 DPI 适配；多显示器/吸附角落时自动夹取到屏幕工作区。

## 界面预览

上面展示的是真实渲染的详细版胶囊、设置面板、晃动幅度设置、任务结束/等待回答提醒，以及简略版 + 静态流光进度条的布局示意。详细版展开后的“任务目录两列视图”与“子智能体面板”会在实际运行中随进度出现：目录展开时浮窗自动加宽为左右两列，子智能体面板在步骤胶囊下方显示 `N 个 · K 个进行中 / 全部结束`，最多展示 3 行。

## 快速开始

### 环境要求

- Windows 11（主要适配目标；Windows 10 较新版本可能可用）
- Python 3.10+，带 Tkinter（官方安装包自带），并安装 Pillow：`python -m pip install pillow`
- PowerShell 5.1+（Windows 自带）
- Node.js 18+（仅旁路观察器 `dsh_snapshot.mjs` 需要；没有的话观察器会回退到 PATH 里的 `node`）
- DeepSeek Harness 桌面版（可选，只在接真实进度时需要）

### 1. 先看效果（不需要 DSH）

把仓库放到任意目录（例如 `D:\DSH\AgentHUD`），然后：

```powershell
python -m pip install pillow

# 终端 A：启动浮窗（保持窗口开着）
python agent_hud.py

# 终端 B：跑一轮模拟任务：running -> waiting_background -> done
python demo_progress.py
```

默认读写的文件都在 `%APPDATA%\AgentHUD\`：

- `config.json`：所有外观、安静行为、晃动、Flash 设置（没有就自动生成默认值）
- `progress.json`：浮窗读取的进度数据
- `alert.json`：可选的提醒联动数据（没有也不影响）

也可以把 `progress.json` 放在别处：

```powershell
python agent_hud.py --workspace D:\some\workspace
# 或者
python agent_hud.py --progress D:\some\progress.json
```

想用后台无窗口方式常驻：

```powershell
Start-Process pythonw.exe -ArgumentList '-u', 'D:\DSH\AgentHUD\agent_hud.py' -WindowStyle Hidden
```

### 2. 自己写进度

任何语言、任何脚本都能写进度，只需要两步：**写临时文件 → 用原子替换覆盖 `progress.json`**。

最方便的是用自带的 Python 写入端：

```powershell
python progress_writer.py --status running --summary "正在整理素材库" --step 2 --total-steps 5 --project "台风素材库" --model "deepseek-chat" --tokens 123456 --cache-hit 94.0 --cost 0.42 --background-tasks 0 --log "启动任务"
python progress_writer.py --status done --summary "全部完成" --step 5
```

或者通过 `--json` / `--stdin` 传入部分字段；未传的字段保留上次的值。也可以直接按下面的结构原子写 JSON：

```json
{
  "status": "running",
  "summary": "正在整理 48 个素材文件",
  "step": 3,
  "total_steps": 8,
  "project": "台风素材库",
  "model": "deepseek-chat",
  "elapsed_sec": 125,
  "tokens": 123456,
  "cache_hit_pct": 94.0,
  "cost": 0.42,
  "background_tasks": 1,
  "updated_at": 1766500000,
  "error": "",
  "logs": ["启动任务", "扫描工作区：找到 48 个素材文件"]
}
```

| 字段 | 说明 |
| --- | --- |
| `status` | `running` / `thinking` / `waiting_background` / `done` / `error` / `idle` |
| `summary` | 当前步骤的一句话摘要；过长单行省略，悬停可看全文 |
| `step` / `total_steps` | 当前步 / 总步数（未知可填 0 或省略） |
| `project` / `model` | 顶栏显示的项目名、模型名 |
| `elapsed_sec` | 已跑秒数；没有时按任务开始到现在的真实时间估算 |
| `tokens` / `cache_hit_pct` / `cost` | Token 用量、缓存命中率（0–100）、本会话费用 |
| `background_tasks` / `error` | 后台任务数 / 错误文本（有 `error` 时高亮） |
| `updated_at` | 写入时的 Unix 秒；超过 10 秒没变会触发心跳超时显示 |
| `logs` | 最近 N 行日志（默认最多保留 200 行） |
| `tree` | 可选。任务目录结构（由观察器生成） |
| `subagents` | 可选。子智能体状态列表（由观察器生成） |

字段缺失、类型不对、文件写到一半、JSON 格式坏掉——读取端都会静默容错，用上一次的有效数据或离线状态兜底，不崩溃。

## 接上 DSH（实时进度）

把浮窗开着，再启动**只读旁路观察器**：

```powershell
# 在仓库目录下
powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File .\watch_dsh.ps1
```

它会：

1. 找到本机 DSH 最新/指定会话的本地日志（默认 `%USERPROFILE%\.dsh\sessions`，以 `-SessionId` 指定特定会话）；
2. 通过 `dsh_snapshot.mjs` 解析主会话与它派生的子智能体会话，汇总任务目录、当前轮次步骤、Token、缓存命中率、费用、子智能体状态；
3. **原子写入** `%APPDATA%\AgentHUD\progress.json`，浮窗每秒读取并刷新。

常用参数：

```powershell
# 只跑一次，打印/写入当前快照
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\watch_dsh.ps1 -Once

# 指定会话、每 1.2 秒刷新
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\watch_dsh.ps1 -SessionId <session-id> -IntervalMs 1200
```

说明与边界：

- 观察器**只读** DSH 会话日志，不连接 DSH 端口、不修改 DSH 文件、不向模型发请求；浮窗卡不卡、DSH 连不连模型，跟它没关系。
- 默认只跟随**主会话**，子智能体由快照脚本从父轮次读取，不会误跟到某个子智能体自己的日志。
- 新版 DSH 会以新的一轮用户消息重置本轮步数、Token 与计时；不同 DSH 版本的会话日志结构可能变化，如果不再更新，请先跑 `-Once` 看输出，必要时更新 `dsh_snapshot.mjs`。
- 停止观察器：`Stop-Process -Id (Get-Content "$env:APPDATA\AgentHUD\watch.pid")`；日志在 `%APPDATA%\AgentHUD\watch.log`。

### 在 DSH 边栏一键启动（HUD 控制卡）

![DSH 边栏 HUD 控制卡](docs/images/dsh_sidebar_control_card.jpg)

不想输命令，也可以从 DSH 左侧边栏的 **HUD 控制卡** 启动：

1. 这是一个独立的小插件 `@local/agent-hud-control`，位于 `control-plugin/`；它只注册一个侧边栏卡片和下面两个只读/启动接口，**不订阅任何 DSH 模型/会话事件**，也不随 DSH 启动自动拉起 HUD：

   | 接口 | 作用 |
   | --- | --- |
   | `GET /api/agent-hud-control/status` | 读 `hud.pid` / `watch.pid`，返回悬浮窗与只读观察器是否在运行及 PID |
   | `POST /api/agent-hud-control/start` | 仅在 HUD 未运行时调用 `start_hud.vbs`；已在运行则直接返回当前状态，不会多开 |

2. 安装到本机 DSH desktop profile（只需一次）：

   ```powershell
   $profileDir = Join-Path $USERPROFILE '.dsh\profiles\desktop'
   # 1) 在 $profileDir\package.json 的 dependencies 加：
   #    "@local/agent-hud-control": "link:D:/DSH/AgentHUD/control-plugin"
   #    并在 dsh.profile.bundles 末尾加 "@local/agent-hud-control"
   # 2) 给 profile 建本地链接（Windows 目录联结）：
   New-Item -ItemType Junction -Path "$profileDir\node_modules\@local\agent-hud-control" -Target "D:\DSH\AgentHUD\control-plugin"
   ```

3. 打开/重载 DSH 后，侧边栏会出现 **HUD 控制卡**：卡片会显示悬浮窗、只读观察器各自的运行状态和 PID，并每 2 秒自动刷新；需要时点 **启动 HUD** 即可（等同双击 `start_hud.vbs`）。HUD 用右键菜单退出后，回到卡片再点一次即可重新打开；重复点击不会多开窗口。修改卡片源码后运行 `node tools/build_control_client.mjs` 重新生成 `control-plugin/client.js`。

### 可选：让模型自己说“我在干什么”

自报插件由一小段固定系统提示词组成，让模型在开始多步任务、明显切换阶段后执行一次：

```powershell
python D:\DSH\AgentHUD\hud_intent.py "正在重做任务摘要表达"
```

写成一句用户看得懂的话，不套模板；纯闲聊时不调用。HUD 会把这句话优先显示为当前步骤。

<details>
<summary>怎么安装 @local/agent-hud-prompt（手动，3 步）</summary>

1. 在 DSH profile（例如 `%USERPROFILE%\.dsh\profiles\desktop`）的 `node_modules\@local\` 里创建目录联接，指向本仓库的 `prompt-plugin`：

   ```powershell
   New-Item -ItemType Junction -Path "$env:USERPROFILE\.dsh\profiles\desktop\node_modules\@local\agent-hud-prompt" -Target "D:\DSH\AgentHUD\prompt-plugin"
   ```

2. 编辑 profile 的 `package.json`：在 `dependencies` 增加 `"@local/agent-hud-prompt": "link:D:/DSH/AgentHUD/prompt-plugin"`，并把 `@local/agent-hud-prompt` 加进 `dsh.profile.bundles`。改前先备份该文件。
3. 在 DSH 插件管理里确认 `@local/agent-hud-prompt` 已启用。它只注入这一段提示，没有面板、没有网络请求、不记录任何东西。

不需要时在 DSH 里禁用它即可，HUD 会自动回到任务目录 / 工具事件摘要。

</details>

> [!NOTE]
> 早期把浮窗直接塞进 DSH 插件进程（`@local/agent-hud`）的路线已经废弃，仓库根目录的旧插件文件保持禁用即可。新方案让浏览器/DSH 与桌面 HUD 彻底解耦。

## 配置与自定义

推荐直接在浮窗上操作：**右键 → 设置…**，或详细版点击齿轮。保存后写入 `%APPDATA%\AgentHUD\config.json` 并热更新到浮窗。完整默认结构见 [`config.example.json`](config.example.json)。

| 配置段 | 关键项 | 默认 / 说明 |
| --- | --- | --- |
| `progress_path` | 进度文件路径 | 空字符串 = `%APPDATA%\AgentHUD\progress.json` |
| `opacity` | 整体不透明度 | `1.0`；右键“透明度”可快速调 |
| `log_lines` | 日志保留/展示行数 | `200`；写入端和浮窗都跟随 |
| `summary_mode` | `local` / `flash` | `local` 纯本地规则，不发请求；`flash` 可选，默认关闭 |
| `appearance.mode` | `simple` / `detailed` | 默认 `simple` |
| `appearance.show_tasks` | 详细版顶部任务目录 | `true` |
| `appearance.tasks_collapsed` | 任务目录收起成细条 / 两列展开 | `true` |
| `theme.preset` | `amber` / `frost` / `violet` / `mint` / `custom` | 配色预设；`custom` 时读下面的色值 |
| `theme.running` | `head`、`tail`、`fps`、`period`、`trail`、`width`、`alpha` | 执行/思考时流光；`period` 是一圈秒数（速度变阻器改它），`trail` 0.06–0.85 |
| `theme.waiting` / `theme.error` | 同上 | 等后台（慢速流动/静止）与报警/警示状态 |
| `quiet.mode` | `hide` / `fade` / `always` | 安静行为：收成小鲸鱼 / 淡化 / 始终显示 |
| `quiet.delay_sec` | 完成任务后停留秒数 | `8.0`（0–30） |
| `quiet.fade_opacity` | 淡化模式的目标不透明度 | `0.20`（0.05–0.6） |
| `shake.enabled` | 启用鼠标晃动隐藏 | `true` |
| `shake.leg_px` | 单次摆幅阈值 | `16.0` px；越小越灵敏（10–80） |
| `shake.window_sec` | 两次反向摆动的时间窗 | `0.5` 秒（0.2–1.5） |
| `shake.margin_px` | 胶囊外扩监控边距 | `32.0` px（12–200） |
| `flash.*` | `enabled`、`api_key`、`base_url`、`model`、`timeout_sec`、`min_interval_sec`、`max_chars` | 默认关闭；开启后仅对**新日志**请求一次并按最小间隔限流，失败/超时自动回退 local；Key 只存在本机 config，不写入日志 |

快捷键/交互小抄：

- 左键拖动移动位置（松手才会吸附到最近的屏幕工作区，不会拖出屏幕）。
- 详细版收起按钮 `⌄` 可收成小圆胶囊；简略版左键点击圆章唤回步骤框。
- 右键任何位置都能打开菜单；设置里“恢复默认”可重置外观/流光/安静行为等选项。
- 日志浮层支持滚轮、点击正文区域后按 Esc 关闭、拖右下角加宽、复制会给出“已复制 N 行”反馈。

## 工作原理

```text
DSH 主会话 / 子智能体会话日志（只读）
        │
        ▼
  watch_dsh.ps1 ──► dsh_snapshot.mjs（解析、汇总、计算）
        │                    │
        │                    ├──► progress.json（原子替换）
        │                    └──► alert.json（如接入声音提醒）
        ▼
  agent_hud.py（Tkinter 主线程）
        ├─ 每秒读取 progress.json / alert.json / config.json（能容错）
        ├─ 设置窗、右键菜单、日志浮层：在 Tk 主线程内完成
        └─ flow-worker 子进程（Pillow 预渲染柔光帧）──匿名管道──► Tk 显示
```

- **流光渲染**：圆角轮廓用高倍超采样路径生成，光带由“头部高光 + 尾部渐隐 + 两层高斯外发光”合成；帧按主题和阶段缓存，改颜色/速度/拖尾时重新生成，运行中主线程只做贴图与推送。
- **为什么用独立进程渲染**：Tk 主循环保持轻，避免动画和窗口拖动/点击互相卡；帧只在内存里传递，不写临时文件。
- **单实例**：浮窗有全局互斥，多个启动命令只会留下一个 HUD。
- **原子写**：写入端先写 `.tmp` 再替换；读取端遇损坏/半截 JSON 静默忽略。

## 目录结构

```text
agent_hud.py            悬浮窗主程序（Tkinter + Pillow；动画/主题/设置窗/右键菜单/日志浮层）
progress_writer.py      进度写入端：原子更新、日志截断、CLI/JSON/stdin
demo_progress.py        模拟写入端：running → waiting_background → done
watch_dsh.ps1           只读旁路观察器（PowerShell）
dsh_snapshot.mjs        把 DSH 会话日志投影成 progress/alert 数据
start_hud.vbs           Windows 静默一键启动 HUD + 观察器（开机自启也指向它）
hud_intent.py           模型自报当前步骤的小工具
prompt-plugin/          可选 DSH 提示词插件 @local/agent-hud-prompt（只注入一段固定提示）
control-plugin/         DSH 边栏 HUD 控制卡插件 @local/agent-hud-control（仅状态查询与一键启动）
tools/                  构建脚本（含 build_control_client.mjs）
config.example.json     全部配置项与默认值
progress.example.json   进度数据示例
assets/                 官方 DeepSeek 鲸鱼图形素材（PNG/SVG）与图标
design/                 UI 布局草图/离线视觉稿
tests/                  Python 单测 + Node 投影/提醒/自报单测
docs/images/            README 用的效果图与示意图
```

根目录的 `index.js`、`client.js`、`tracker.js`、`package.json`、`cordis.patch.yml` 属于已停用的旧内置插件原型，不要与当前旁路方案混用。

## 开发与测试

```powershell
# Python：读取容错、配置边界、安静行为停留、主题/设置逻辑等
python -m unittest discover -s tests -v

# Node：会话投影、子智能体折叠、提醒联动、自报摘要与优先级
node tests/subagents_projection.test.mjs
node tests/sound_alert_link.test.mjs
node tests/test_intent_summary.mjs
```

- 没有安装依赖时：`python -m pip install pillow`；Node 脚本只用标准库和本地运行时。
- 主题/结构的实机截图由 `qa/` 下的脚本辅助生成；这些验收脚本与本地截图不进入公开仓库，避免带入个人桌面与聊天信息。
- 代码不依赖任何本机个人目录写死的路径：运行路径、Python/Node 探测都支持环境变量或 PATH 回退，日志数据始终写到当前用户的 `%APPDATA%\AgentHUD`。

## 隐私与安全

- 所有数据都在本机 `%APPDATA%\AgentHUD\`：`progress.json`、`config.json`、`alert.json`、日志与 PID 文件。**没有遥测、没有云同步、不会上传日志。**
- Flash 摘要是唯一可选的联网功能，默认关闭；开启后会把最近日志节选发送到你配置的 API 地址。API Key 只存本机配置文件，不写入日志/截图/进度文件。
- 发布到 GitHub 前请勿提交 `%APPDATA%\AgentHUD` 下的个人配置、日志或截图中的隐私信息；仓库已用 `.gitignore` 忽略常见本地产物。

## FAQ

**Q：这个软件叫什么？仓库名叫什么？**
A：软件名 **DSH Agent HUD**；GitHub 仓库叫 **`dsh-agent-hud`**。

**Q：任务跑完后为什么过一会儿鲸鱼小框不见了？**
A：默认 `quiet.mode = hide`：完成/空闲后先全亮停留 8 秒，再一次性收成小鲸鱼圆章（不占空间）。点一下圆章就回来；右键 → 设置可以改成“淡化”“始终显示”或调整停留秒数。

**Q：为什么有时候它收起来了？**
A：检查是否触发了“鼠标晃动隐藏”（鼠标在胶囊附近快速左右晃两下），或者任务已经结束超过停留时间、心跳超时。移开鼠标或点击圆章、设置里关掉晃动隐藏即可。

**Q：怎么切换简略版 / 详细版？**
A：右键鲸鱼圆章或胶囊 → “切换到简略版/详细版”；也可以打开“设置… → 01 外观模式”。

**Q：详细版顶部的任务目录怎么展开或隐藏？**
A：点目录栏右侧的 `V` / `>` 或右键菜单“在详细版顶部显示任务目录”；展开后会变成左右两列。简略版不显示任务目录、日志、统计和设置齿轮，只有圆章、步骤框和静态进度条。

**Q：当前步骤怎么不是具体内容，只写“正在处理本轮任务”？**
A：摘要优先级是“模型自报 > 任务目录进行项 > 工具事件”。在“思考中”且没有新工具调用的瞬间会显示通用描述；接入 `@local/agent-hud-prompt` 后模型会主动写明阶段意图，切换工具时也会显示具体的动作摘要。

**Q：为什么曾听说它会让 DSH 变卡/重连？**
A：那是早期把浮窗嵌进 DSH 插件进程的版本造成的，所以本仓库已弃用那条路线并保持旧插件禁用。现在用的是独立浮窗 + 只读旁路观察器；如果还有 DSH 自身的连接问题，可以先停掉 `watch_dsh.ps1` 和 `agent_hud.py` 排除。

**Q：耗电/占内存高吗？**
A：无模型、无浏览器内核；详细版运行中单核实测约 3%–5%，工作集约 120–130 MB；简略版/静态状态更低。动画帧率、亮度、拖尾都可在设置里调低。

**Q：能开机自启或打包成 exe 吗？**
A：开机自启已内置：`start_hud.vbs` 会无窗口拉起悬浮窗和只读观察器，在「启动」文件夹（`shell:startup`）放一个指向 `wscript.exe "D:\DSH\AgentHUD\start_hud.vbs"` 的快捷方式即可；两者都带单实例保护，重复启动不会多开。目前仍是 Python 脚本，尚未打包成独立 exe。

**Q：如何暂时停止观察器而不关浮窗？**
A：`Stop-Process -Id (Get-Content "$env:APPDATA\AgentHUD\watch.pid")`。停止后浮窗仍显示最后一次数据，超过 10 秒进入心跳超时。

## 致谢与声明

- 感谢 DeepSeek Harness 提供的本地会话、任务树与子智能体会话数据，以及官方品牌鲸鱼图形素材；鲸鱼图形与 DeepSeek / DeepSeek Harness 相关商标权益归其权利人所有。
- DSH Agent HUD 是社区爱好者工具，不是 DeepSeek 官方产品，也不代表官方立场。
- 依赖：[Python](https://www.python.org/) / Tkinter / [Pillow](https://python-pillow.org/)、Windows PowerShell、DeepSeek Harness 本地运行时（可选）。
## 许可证

本项目采用 [MIT License](LICENSE) 开源。
