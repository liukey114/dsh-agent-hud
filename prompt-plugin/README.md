# Agent HUD Prompt Companion

`@local/agent-hud-prompt` 是 Agent HUD 的配套 **纯宿主端** DSH 插件，只通过 `ctx.systemPrompt.section()` 往系统提示词里注册一段固定文字，告诉模型在开始多步任务、切换阶段或更换目标时，用一句话自己写下当前意图：

```
<python> "D:\DSH\AgentHUD\hud_intent.py" "一句你自己的话"
```

- 不启动任何进程、不开路由、不监听会话事件、不带客户端 UI，也不发网络请求。
- 注册的段名是 `agent-hud:step-intent`，`order: 180`，`interpolate: false`；文本在插件加载时构建一次，整个生命周期保持不变，避免让系统提示词每步变化而破坏缓存。
- 它只是把 `hud_intent.py` 的入口写进提示词，最坏情况下模型忘了调用，HUD 仍会回退到 `dsh_snapshot.mjs` 的本地规则/任务目录标题。
- 自报文件是 `%APPDATA%\AgentHUD\intent.json`，当前轮有效，最多 30 分钟内被快照采用；新的一轮自动失效。
- Python 解释器按 `AGENT_HUD_PYTHON`、`DSH_PYTHON`、`~/.dsh/dsh-runtimes/dsh-primary-runtime/dependencies/python/python.exe` 的顺序探测，最后回退到 `python`。

## 启用 / 停用

它作为独立依赖包安装在 DSH 的 `desktop` profile 里，和旧的 `@local/agent-hud` 插件互不依赖。停用它只需在 DSH 插件设置里关掉 `agent-hud-prompt`，或从 profile 的 `dsh.profile.bundles` 移除；HUD 本身不受影响。
