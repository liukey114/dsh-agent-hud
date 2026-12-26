window.__ModuleLoader__.load({
  id: '@local/agent-hud-control',
  factory(require) {
    const React = require('react')
    const { useState, useEffect, useCallback } = React
    const h = React.createElement
    const API = '/api/agent-hud-control'
    const WHALE_PATH = 'M22.9168 1.43018C22.6713 1.31018 22.5658 1.53918 22.4223 1.65519C22.3733 1.69269 22.3318 1.74169 22.2903 1.78669C21.9317 2.1697 21.5127 2.42121 20.9657 2.39121C20.1657 2.34621 19.4827 2.59771 18.8787 3.20973C18.7502 2.45521 18.3236 2.0047 17.6746 1.71569C17.3351 1.56568 16.9916 1.41518 16.7536 1.08867C16.5876 0.856163 16.5421 0.597155 16.4591 0.341647C16.4061 0.187643 16.3536 0.0301382 16.1761 0.00363739C15.9836 -0.0263635 15.9081 0.135141 15.8326 0.270145C15.5306 0.822162 15.4136 1.43018 15.4251 2.0462C15.4516 3.43174 16.0366 4.53527 17.1991 5.3203C17.3311 5.4103 17.3651 5.5003 17.3236 5.63181C17.2441 5.90231 17.1501 6.16482 17.0671 6.43533C17.0141 6.60784 16.9351 6.64584 16.7501 6.57033C16.1121 6.30383 15.5611 5.90931 15.074 5.4328C14.2475 4.63328 13.5 3.75075 12.568 3.05973C12.349 2.89822 12.13 2.74822 11.9034 2.60522C10.9524 1.68169 12.028 0.923165 12.277 0.833162C12.5375 0.739159 12.3675 0.41615 11.5259 0.42015C10.6844 0.42365 9.91439 0.705658 8.93286 1.08117C8.78935 1.13767 8.63835 1.17867 8.48384 1.21267C7.59332 1.04367 6.66829 1.00617 5.70226 1.11517C3.88321 1.31768 2.43016 2.1777 1.36213 3.64575C0.0790928 5.4103 -0.222916 7.41536 0.146595 9.50642C0.535106 11.7105 1.66014 13.535 3.38869 14.9616C5.18125 16.4406 7.24581 17.1657 9.60138 17.0266C11.0319 16.9441 12.6245 16.7526 14.421 15.2321C14.874 15.4576 15.3496 15.5476 16.1381 15.6151C16.7456 15.6716 17.3306 15.5851 17.7836 15.4911C18.4931 15.3411 18.4441 14.6841 18.1876 14.5636C16.1081 13.595 16.5646 13.9891 16.1496 13.67C17.2061 12.42 18.8202 10.1979 19.3182 7.17235C19.3672 6.83834 19.4297 6.36783 19.4222 6.09732C19.4182 5.93231 19.4562 5.86831 19.6447 5.84931C20.1657 5.78931 20.6712 5.64681 21.1357 5.3913C22.4833 4.65528 23.0268 3.44624 23.1548 1.9972C23.1738 1.77569 23.1508 1.54668 22.9168 1.43018ZM11.1749 14.4736C9.15936 12.889 8.18184 12.3675 7.77832 12.39C7.40081 12.4125 7.46881 12.8445 7.55182 13.126C7.63882 13.404 7.75182 13.5955 7.91033 13.8396C8.01983 14.0011 8.09533 14.2411 7.80083 14.4216C7.15181 14.8231 6.02327 14.2866 5.97027 14.2601C4.65673 13.4865 3.5587 12.4655 2.78467 11.069C2.03715 9.72493 1.60314 8.28289 1.53164 6.74384C1.51264 6.37233 1.62214 6.24082 1.99215 6.17332C2.47916 6.08332 2.98118 6.06432 3.46769 6.13582C5.52476 6.43633 7.27581 7.35586 8.74385 8.8129C9.58188 9.64243 10.2159 10.634 10.8689 11.6025C11.5634 12.631 12.3105 13.611 13.262 14.4146C13.598 14.6961 13.866 14.9101 14.1225 15.0681C13.349 15.1546 12.058 15.1731 11.1749 14.4746L11.1749 14.4736ZM12.141 8.25988C12.141 8.09488 12.273 7.96338 12.439 7.96338C12.4765 7.96338 12.5105 7.97088 12.541 7.98188C12.5825 7.99688 12.6205 8.01938 12.6505 8.05338C12.7035 8.10588 12.7335 8.18088 12.7335 8.25988C12.7335 8.42489 12.6015 8.55639 12.4355 8.55639C12.2695 8.55639 12.141 8.42489 12.141 8.25988ZM15.1415 9.79893C14.949 9.87793 14.7565 9.94544 14.5715 9.95294C14.2845 9.96794 13.9715 9.85143 13.8015 9.70893C13.5375 9.48742 13.3485 9.36342 13.2695 8.97691C13.2355 8.8119 13.2545 8.55639 13.2845 8.40989C13.3525 8.09438 13.277 7.89187 13.0545 7.70787C12.8735 7.55786 12.643 7.51636 12.39 7.51636C12.2955 7.51636 12.209 7.47486 12.1445 7.44136C12.039 7.38886 11.9519 7.25735 12.035 7.09585C12.0615 7.04335 12.19 6.91584 12.22 6.89334C12.5635 6.69784 12.9595 6.76184 13.326 6.90834C13.6655 7.04735 13.9225 7.30236 14.292 7.66287C14.6695 8.09838 14.7375 8.21838 14.9525 8.54539C15.1225 8.8009 15.277 9.06341 15.3831 9.36392C15.4471 9.55142 15.3641 9.70493 15.1415 9.79893Z'

    const CSS = `
      .ahc-wrap{min-height:100%;display:flex;align-items:flex-start;justify-content:center;padding:28px 24px;box-sizing:border-box;font-family:Inter,"Segoe UI","Microsoft YaHei UI","Microsoft YaHei",sans-serif}
      .ahc-card{width:min(480px,100%);padding:24px;border-radius:22px;color:#eef4ff;background:linear-gradient(155deg,#111a2c 0%,#0b1220 100%);border:1px solid rgba(125,178,255,.2);box-shadow:0 22px 56px rgba(0,0,0,.38),inset 0 1px 0 rgba(255,255,255,.06);box-sizing:border-box}
      .ahc-head{display:flex;align-items:center;gap:14px}
      .ahc-logo{width:52px;height:52px;border-radius:50%;flex:none;display:grid;place-items:center;background:radial-gradient(circle at 35% 28%,#203454,#0a101c 70%);border:1px solid rgba(140,202,255,.45);box-shadow:0 0 0 3px rgba(112,180,255,.09),0 0 22px rgba(94,170,255,.22)}
      .ahc-logo svg{display:block}
      .ahc-titles{min-width:0;flex:1}
      .ahc-title{font-size:19px;font-weight:700;letter-spacing:.01em;line-height:1.25;color:#f5f9ff}
      .ahc-sub{font-size:12px;color:#8da2bf;margin-top:4px;line-height:1.45}
      .ahc-state{display:inline-flex;align-items:center;justify-content:center;gap:6px;font-size:12px;font-weight:600;white-space:nowrap;border-radius:999px;padding:6px 11px;border:1px solid rgba(131,148,174,.28);background:rgba(131,148,174,.1);color:#aab8cc}
      .ahc-state i{width:7px;height:7px;border-radius:50%;background:#8d9bb0;display:block}
      .ahc-state.on{border-color:rgba(60,220,146,.38);background:rgba(60,220,146,.1);color:#69e5aa}
      .ahc-state.on i{background:#49e394;box-shadow:0 0 10px rgba(73,227,148,.8)}
      .ahc-stage{position:relative;margin-top:20px;padding:16px 18px;border-radius:18px;border:1px solid rgba(142,183,255,.18);background:linear-gradient(135deg,#17243b 0%,#0f1626 100%);overflow:hidden}
      .ahc-stage::before{content:"";position:absolute;left:12px;right:12px;top:0;height:2px;border-radius:0 0 4px 4px;background:linear-gradient(90deg,transparent 0%,#ffd98a 42%,#fff3cf 58%,transparent 100%);opacity:.85}
      .ahc-stage-row{display:flex;align-items:center;gap:10px;font-size:14px;font-weight:650;color:#f2f6ff}
      .ahc-mini-dot{width:8px;height:8px;border-radius:50%;background:#3ee095;box-shadow:0 0 10px rgba(62,224,149,.65)}
      .ahc-stage-sub{margin-top:10px;font-size:13px;line-height:1.55;color:#bccbe0;min-height:20px}
      .ahc-rows{margin-top:16px;display:grid;gap:8px}
      .ahc-row{display:flex;align-items:center;justify-content:space-between;font-size:13px;color:#9eb1cb;padding:9px 12px;border-radius:12px;background:rgba(255,255,255,.035);border:1px solid rgba(136,168,214,.1)}
      .ahc-row b{font-weight:600;color:#c7d4e7;display:inline-flex;align-items:center;gap:7px}
      .ahc-row b i{width:6px;height:6px;border-radius:50%;background:#7c8ea8;display:block}
      .ahc-row b.on{color:#7ce9b4}.ahc-row b.on i{background:#48e192}
      .ahc-row span{font-variant-numeric:tabular-nums;color:#92a6c1;font-size:12px}
      .ahc-actions{display:flex;align-items:center;gap:10px;margin-top:18px}
      .ahc-start{flex:1;height:44px;border:0;border-radius:14px;cursor:pointer;font-family:inherit;font-size:14px;font-weight:700;letter-spacing:.02em;color:#1d1506;background:linear-gradient(180deg,#ffe5a6 0%,#ffc85d 100%);box-shadow:0 8px 22px rgba(255,196,84,.24),inset 0 1px 0 rgba(255,255,255,.55);transition:filter .16s ease,transform .12s ease,opacity .16s ease}
      .ahc-start:hover:not(:disabled){filter:brightness(1.06)}
      .ahc-start:active:not(:disabled){transform:translateY(1px)}
      .ahc-start:disabled{cursor:default;opacity:.48;box-shadow:none}
      .ahc-start.running{background:linear-gradient(180deg,#20324d 0%,#18263d 100%);color:#a8c8ee;box-shadow:inset 0 0 0 1px rgba(130,178,238,.25)}
      .ahc-refresh{height:44px;padding:0 14px;border-radius:14px;border:1px solid rgba(140,170,210,.22);background:rgba(255,255,255,.04);color:#a9bbd2;font-family:inherit;font-size:12px;cursor:pointer;white-space:nowrap}
      .ahc-refresh:hover:not(:disabled){background:rgba(255,255,255,.08)}
      .ahc-refresh:disabled{opacity:.5;cursor:default}
      .ahc-hint{margin-top:13px;font-size:12px;line-height:1.6;color:#8094b0}
      .ahc-error{margin-top:12px;padding:9px 11px;border-radius:10px;border:1px solid rgba(255,110,104,.28);background:rgba(255,95,90,.09);color:#ffb7b1;font-size:12px;line-height:1.55}
      .ahc-foot{display:flex;justify-content:space-between;align-items:center;margin-top:14px;font-size:11px;color:#657993}
      .ahc-shimmer{display:inline-block;width:36px;height:4px;border-radius:2px;background:linear-gradient(90deg,transparent,#8dbdff,transparent);background-size:200% 100%;animation:ahc-sh 1.1s linear infinite}
      @keyframes ahc-sh{from{background-position:200% 0}to{background-position:-200% 0}}
      @media (prefers-reduced-motion:reduce){.ahc-shimmer{animation:none}}
    `

    function WhaleLogo(props) {
      const size = typeof props.size === 'number' ? props.size : 28
      return h('svg', {
        width: size, height: Math.round(size * 0.736), viewBox: '0 0 23.16 17.04',
        role: 'img', 'aria-label': 'DeepSeek', style: { display: 'block', flex: 'none' },
      },
      h('defs', null, h('linearGradient', { id: 'ahc-whale-grad', x1: '0', y1: '0', x2: '0.85', y2: '1' },
        h('stop', { offset: '0', stopColor: '#F4FBFF' }),
        h('stop', { offset: '0.38', stopColor: '#B9E9FF' }),
        h('stop', { offset: '0.72', stopColor: '#7ED0FF' }),
        h('stop', { offset: '1', stopColor: '#55B4FF' }))),
      h('path', { d: WHALE_PATH, fill: 'url(#ahc-whale-grad)' }))
    }

    function ControlIcon(props) {
      return h(WhaleLogo, { size: props && typeof props.size === 'number' ? props.size : 22 })
    }

    async function request(method, endpoint) {
      let response
      try {
        response = await fetch(API + endpoint, { method, credentials: 'same-origin', headers: {} })
      } catch (error) {
        throw new Error('无法连接控制服务：' + (error && error.message ? error.message : '未知错误'))
      }
      let data = null
      try { data = await response.json() } catch (error) { /* handled below */ }
      if (!response.ok || !data || data.ok === false) {
        throw new Error((data && data.error) || ('控制服务返回 HTTP ' + response.status))
      }
      return data
    }

    function ControlPanel() {
      const [state, setState] = useState(null)
      const [loading, setLoading] = useState(true)
      const [starting, setStarting] = useState(false)
      const [error, setError] = useState('')

      const refresh = useCallback(async (quiet) => {
        try {
          const data = await request('GET', '/status')
          setState(data)
          if (!quiet) setError('')
          else setError(prev => (prev && prev.startsWith('无法连接') ? '' : prev))
        } catch (err) {
          if (!quiet) setError(String(err && err.message ? err.message : err))
        } finally {
          setLoading(false)
        }
      }, [])

      useEffect(() => {
        let stopped = false
        refresh(false)
        const timer = setInterval(() => { if (!stopped) refresh(true) }, 1500)
        return () => { stopped = true; clearInterval(timer) }
      }, [refresh])

      const start = useCallback(async () => {
        if (starting) return
        setStarting(true)
        setError('')
        try {
          const data = await request('POST', '/start')
          setState(data)
          if (!data.hud || !data.hud.running) {
            setError('启动超时：请再点一次“启动 HUD”，或检查启动脚本是否存在。')
          }
        } catch (err) {
          setError(String(err && err.message ? err.message : err))
        } finally {
          setStarting(false)
        }
      }, [starting])

      const hudOn = !!(state && state.hud && state.hud.running)
      const watchOn = !!(state && state.watcher && state.watcher.running)
      const busy = starting || loading

      return h('div', { className: 'ahc-wrap', 'data-agent-hud-control': 'true' },
        h('style', null, CSS),
        h('section', { className: 'ahc-card', 'aria-label': 'DSH Agent HUD 控制卡' },
          h('div', { className: 'ahc-head' },
            h('div', { className: 'ahc-logo' }, h(WhaleLogo, { size: 30 })),
            h('div', { className: 'ahc-titles' },
              h('div', { className: 'ahc-title' }, 'DSH Agent HUD'),
              h('div', { className: 'ahc-sub' }, '桌面悬浮任务胶囊 · 从边栏一键启动')),
            h('div', { className: 'ahc-state' + (hudOn ? ' on' : '') },
              h('i'), hudOn ? '运行中' : '未启动')),
          h('div', { className: 'ahc-stage' },
            h('div', { className: 'ahc-stage-row' },
              h('span', { className: 'ahc-mini-dot', style: { opacity: hudOn ? 1 : 0.28 } }),
              hudOn ? '正在跑的任务 · 悬浮窗已置顶' : '悬浮窗尚未启动'),
            h('div', { className: 'ahc-stage-sub' },
              hudOn ? '屏幕顶部应该已经能看到鲸鱼胶囊了；如果它正在安静隐藏，晃一下鼠标就会回来。' : '点下面的按钮，悬浮窗和只读观察器会一起准备好，不用打开终端。')),
          h('div', { className: 'ahc-rows' },
            h('div', { className: 'ahc-row' },
              h('b', { className: hudOn ? 'on' : '' }, h('i'), '悬浮窗 HUD'),
              h('span', null, hudOn ? ('PID ' + state.hud.pid) : '未运行')),
            h('div', { className: 'ahc-row' },
              h('b', { className: watchOn ? 'on' : '' }, h('i'), '只读观察器'),
              h('span', null, watchOn ? ('PID ' + state.watcher.pid) : '未运行 · 启动 HUD 时会一起启动'))),
          error ? h('div', { className: 'ahc-error', role: 'alert' }, error) : null,
          h('div', { className: 'ahc-actions' },
            h('button', {
              className: 'ahc-start' + (hudOn ? ' running' : ''),
              disabled: busy || hudOn,
              onClick: start,
              type: 'button',
            }, starting ? '正在启动…' : (hudOn ? 'HUD 已在运行' : '启动 HUD')),
            h('button', {
              className: 'ahc-refresh', disabled: busy, onClick: () => refresh(false), type: 'button',
            }, loading ? '读取中…' : '刷新状态')),
          h('div', { className: 'ahc-hint' },
            '启动后窗口会始终置顶显示在桌面上。要用右键菜单退出 HUD 后，回到这张卡再点一次即可；重复启动不会多开。'),
          h('div', { className: 'ahc-foot' },
            h('span', null, '只做启动与状态查询 · 不接管模型请求'),
            h('span', null, loading ? h('span', { className: 'ahc-shimmer' }) : '每 2 秒自动刷新')))
      )
    }

    return {
      inject: ['slots'],
      apply(ctx) {
        ctx.slots.inject('main', () => ctx.slots.register({
          name: 'main', key: 'agent-hud-control', label: () => 'HUD 控制卡',
        }, ControlPanel))
        ctx.slots.inject('sidebar.panellist', () => ctx.slots.register({
          name: 'sidebar.panellist', id: 'agent-hud-control', order: 31, label: () => 'HUD 控制卡',
        }, ControlIcon))
      },
    }
  },
})
