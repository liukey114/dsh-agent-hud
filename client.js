window.__ModuleLoader__.load({
  id: '@local/agent-hud',
  factory(require) {
    const React = require('react')
    const { useState, useEffect, useRef, useCallback, useId } = React
    const h = React.createElement
    const API = '/api/agent-hud'
    const WHALE_PATH = '__WHALE_PATH__'

    const PRESETS = {
      amber: {
        preset: 'amber',
        running: { head: '#FFF0C4', tail: '#E8A33D', fps: 15, period: 4.6, trail: 0.62, width: 3.0, alpha: 0.95 },
        waiting: { head: '#ECC26E', tail: '#B48948', fps: 10, period: 9.0, trail: 0.40, width: 2.4, alpha: 0.72 },
        error: { head: '#FF8A80', tail: '#FFB054', fps: 15, period: 2.4, trail: 0.55, width: 3.2, alpha: 1.0 },
      },
      frost: {
        preset: 'frost',
        running: { head: '#E4F8FF', tail: '#4FAEFF', fps: 15, period: 4.6, trail: 0.62, width: 3.0, alpha: 0.95 },
        waiting: { head: '#B7DDF6', tail: '#6B9CC7', fps: 10, period: 9.0, trail: 0.42, width: 2.4, alpha: 0.72 },
        error: { head: '#FF9B8A', tail: '#FF6578', fps: 15, period: 2.4, trail: 0.55, width: 3.2, alpha: 1.0 },
      },
      violet: {
        preset: 'violet',
        running: { head: '#F6D2FF', tail: '#8F6BFF', fps: 15, period: 4.4, trail: 0.62, width: 3.0, alpha: 0.95 },
        waiting: { head: '#D8BDEE', tail: '#8F76B8', fps: 10, period: 9.0, trail: 0.42, width: 2.4, alpha: 0.72 },
        error: { head: '#FF8AB8', tail: '#FF5E82', fps: 15, period: 2.4, trail: 0.55, width: 3.2, alpha: 1.0 },
      },
      mint: {
        preset: 'mint',
        running: { head: '#D6FFEA', tail: '#38D6A0', fps: 15, period: 4.4, trail: 0.62, width: 3.0, alpha: 0.95 },
        waiting: { head: '#B9EAD3', tail: '#69B998', fps: 10, period: 9.0, trail: 0.42, width: 2.4, alpha: 0.72 },
        error: { head: '#FFA38C', tail: '#FF6270', fps: 15, period: 2.4, trail: 0.55, width: 3.2, alpha: 1.0 },
      },
    }
    const PRESET_ORDER = ['amber', 'frost', 'violet', 'mint']
    const PRESET_LABELS = { amber: '琥珀金', frost: '冰川蓝', violet: '星云紫', mint: '薄荷青' }
    const MODES = [
      { id: 'running', label: '执行 / 思考', dot: '#47E08F', hint: '主、副两道柔光沿圆角轮廓缓缓滑过：尾部融进暗边，前端化成高光，像液态金属流过去；心跳超时后停成一圈主题色暗边。' },
      { id: 'waiting', label: '等待后台', dot: '#F5C451', hint: '流光放慢、变柔、拖尾收短，提示正在等后台任务。' },
      { id: 'error', label: '报错', dot: '#FF5D62', hint: '警示红光加快扫过，状态点与错误标签同时变红。' },
    ]
    // Nominal lap time at speed 1.00x for each mode. The console edits the
    // stored period (seconds/lap) but presents it as a rheostat-like speed
    // multiplier, so dragging right always means faster flow.
    const FLOW_BASE_PERIOD = { running: 4.6, waiting: 9.0, error: 2.4 }
    const FIELDS = [
      { key: 'period', label: '流动速度 · 滑动变阻器', unit: '', step: 0.05, speed: true },
      { key: 'trail', label: '拖尾程度 · 拽尾', unit: '', step: 0.01, fmt: v => Math.round(v * 100) + '%' },
      { key: 'fps', label: '动画帧率', unit: 'fps', step: 1, fmt: v => Math.round(v) + ' fps' },
      { key: 'width', label: '线条粗细', unit: 'px', step: 0.1, fmt: v => Number(v).toFixed(1) + ' px' },
      { key: 'alpha', label: '线条亮度', unit: '', step: 0.01, fmt: v => Math.round(v * 100) + '%' },
    ]
    const STATUS_LABEL = {
      running: '执行中', thinking: '思考中', waiting_background: '等待后台', done: '已完成',
      error: '报错', idle: '空闲休眠', offline: '未连接',
    }

    const CSS = `
.ahud-root{--ahud-bg:#0b1120;--ahud-card:rgba(23,32,51,.86);--ahud-line:rgba(124,156,215,.18);--ahud-text:#e8eefb;--ahud-muted:#8fa1c0;--ahud-blue:#7cc4ff;box-sizing:border-box;min-height:100%;height:100%;overflow:auto;padding:24px 26px 46px;color:var(--ahud-text);font-family:"Segoe UI Variable Text","Segoe UI","Microsoft YaHei UI","PingFang SC",system-ui,sans-serif;background:radial-gradient(900px 400px at 12% -10%,rgba(70,142,255,.20),transparent 62%),radial-gradient(700px 350px at 100% 0%,rgba(255,196,102,.08),transparent 60%),#0b1120}
.ahud-root *{box-sizing:border-box}
.ahud-shell{max-width:1040px;margin:0 auto}
.ahud-head{display:flex;align-items:center;justify-content:space-between;gap:18px;flex-wrap:wrap;margin-bottom:16px}
.ahud-brand{display:flex;align-items:center;gap:13px;min-width:0}
.ahud-logo{width:52px;height:52px;border-radius:16px;display:flex;align-items:center;justify-content:center;background:linear-gradient(145deg,#16233c,#0c1629);border:1px solid rgba(126,196,255,.28);box-shadow:0 10px 26px rgba(0,0,0,.28),inset 0 1px 0 rgba(255,255,255,.08);flex:none}
.ahud-brand h1{font-size:21px;line-height:1.25;margin:0;letter-spacing:.2px;font-weight:650}
.ahud-brand p{margin:4px 0 0;color:var(--ahud-muted);font-size:12.5px}
.ahud-head-actions{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.ahud-run{display:inline-flex;align-items:center;gap:7px;padding:6px 11px;border-radius:999px;font-size:12px;border:1px solid var(--ahud-line);background:rgba(255,255,255,.035);color:var(--ahud-muted);white-space:nowrap}
.ahud-run i{width:7px;height:7px;border-radius:50%;background:#7b8ba5;display:inline-block}
.ahud-run.on{color:#bbf5d7;border-color:rgba(71,224,143,.28);background:rgba(71,224,143,.08)}
.ahud-run.on i{background:#47e08f;box-shadow:0 0 10px rgba(71,224,143,.75)}
.ahud-run.off{color:#ffb1a8;border-color:rgba(255,120,110,.28);background:rgba(255,110,100,.07)}
.ahud-run.off i{background:#ff786e}
.ahud-btn{border:1px solid rgba(124,196,255,.30);background:rgba(96,166,255,.12);color:#dcecff;font:inherit;font-size:12.5px;font-weight:600;padding:8px 13px;border-radius:10px;cursor:pointer;transition:background .15s,border-color .15s,transform .08s;white-space:nowrap}
.ahud-btn:hover{background:rgba(96,166,255,.21);border-color:rgba(124,196,255,.5)}
.ahud-btn:active{transform:translateY(1px)}
.ahud-btn:disabled{opacity:.5;cursor:default}
.ahud-btn.ghost{background:rgba(255,255,255,.035);border-color:var(--ahud-line);color:#c5d2e8}
.ahud-btn.ghost:hover{background:rgba(255,255,255,.08)}
.ahud-btn.warm{border-color:rgba(255,203,120,.32);background:rgba(255,196,102,.12);color:#ffe4b0}
.ahud-btn.warm:hover{background:rgba(255,196,102,.2)}
.ahud-task{display:flex;align-items:center;gap:10px;flex-wrap:wrap;padding:11px 15px;border-radius:14px;background:rgba(10,17,32,.62);border:1px solid var(--ahud-line);margin-bottom:16px;font-size:12.5px;color:var(--ahud-muted)}
.ahud-task b{color:#dce8fb;font-weight:600}
.ahud-task .ahud-task-dot{width:8px;height:8px;border-radius:50%;background:#6d7e99;flex:none}
.ahud-task .ahud-task-sum{color:#dfe8f8;flex:1;min-width:160px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.ahud-conn{color:#ffb1a8}
.ahud-card{background:var(--ahud-card);border:1px solid var(--ahud-line);border-radius:18px;padding:17px 19px 18px;margin-bottom:14px;box-shadow:0 14px 34px rgba(0,0,0,.20),inset 0 1px 0 rgba(255,255,255,.035)}
.ahud-card-head{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-bottom:12px}
.ahud-card h2{font-size:14px;margin:0;font-weight:650;letter-spacing:.3px;display:flex;align-items:center;gap:8px}
.ahud-card h2::before{content:"";width:3px;height:13px;border-radius:3px;background:linear-gradient(#9bd8ff,#5b9eff)}
.ahud-card-sub{font-size:11.5px;color:var(--ahud-muted);margin:0 0 12px;line-height:1.6}
.ahud-presets{display:flex;align-items:center;gap:7px;flex-wrap:wrap}
.ahud-preset{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--ahud-line);background:rgba(255,255,255,.03);color:#c7d3e7;border-radius:999px;padding:5px 10px 5px 7px;font:inherit;font-size:11.5px;cursor:pointer}
.ahud-preset i{width:16px;height:16px;border-radius:50%;display:inline-block;border:1px solid rgba(255,255,255,.2)}
.ahud-preset:hover{border-color:rgba(124,196,255,.4);color:#fff}
.ahud-preset.active{border-color:rgba(124,196,255,.65);background:rgba(90,160,255,.15);color:#fff}
.ahud-modes{display:flex;gap:7px;flex-wrap:wrap;margin:10px 0 13px}
.ahud-mode{display:inline-flex;align-items:center;gap:7px;border:1px solid transparent;background:rgba(255,255,255,.035);color:#aebbd0;border-radius:10px;padding:7px 11px;font:inherit;font-size:12px;cursor:pointer}
.ahud-mode i{width:6px;height:6px;border-radius:50%;display:inline-block}
.ahud-mode:hover{color:#eaf2ff}
.ahud-mode.active{background:rgba(96,166,255,.14);border-color:rgba(124,196,255,.36);color:#fff;font-weight:600}
.ahud-preview{display:flex;align-items:center;gap:15px;flex-wrap:wrap;margin-bottom:14px}
.ahud-preview-pill{--ahud-angle:0deg;position:relative;flex:1;min-width:250px;max-width:560px;display:flex;align-items:center;gap:12px;padding:14px 18px;border-radius:999px;background:linear-gradient(180deg,rgba(37,48,72,.92),rgba(22,31,50,.94));overflow:hidden;isolation:isolate}
.ahud-preview-pill::before{content:"";position:absolute;inset:0;border-radius:inherit;padding:2px;background:conic-gradient(from var(--ahud-angle),transparent 0deg,color-mix(in srgb,var(--ahud-tail) 20%,transparent) 100deg,color-mix(in srgb,var(--ahud-tail) 58%,transparent) 238deg,color-mix(in srgb,var(--ahud-head) 96%,transparent) 322deg,transparent 360deg),conic-gradient(from calc(var(--ahud-angle) + 155deg),transparent 0deg,color-mix(in srgb,var(--ahud-head) 30%,transparent) 78deg,transparent 180deg);-webkit-mask:linear-gradient(#000 0 0) content-box,linear-gradient(#000 0 0);-webkit-mask-composite:xor;mask:linear-gradient(#000 0 0) content-box,linear-gradient(#000 0 0);mask-composite:exclude;animation:ahud-spin var(--ahud-period) linear infinite;opacity:var(--ahud-alpha);pointer-events:none}
.ahud-preview-pill::after{content:"";position:absolute;inset:2px;border-radius:inherit;background:linear-gradient(180deg,rgba(34,45,68,.95),rgba(22,31,50,.97));z-index:-1}
.ahud-preview-dot{width:9px;height:9px;border-radius:50%;background:var(--ahud-head);box-shadow:0 0 12px var(--ahud-head);flex:none}
.ahud-preview-pill strong{display:block;font-size:13.5px;font-weight:650;color:#f0f5ff}
.ahud-preview-pill small{display:block;margin-top:2px;font-size:11px;color:#9fb0cc;line-height:1.4}
.ahud-preview-meta{display:flex;gap:12px;flex-wrap:wrap;font-size:11px;color:var(--ahud-muted);font-family:ui-monospace,"Cascadia Code",Consolas,monospace}
.ahud-preview-meta span{display:inline-flex;align-items:center;gap:5px}
.ahud-preview-meta i{width:10px;height:10px;border-radius:3px;border:1px solid rgba(255,255,255,.25);display:inline-block}
.ahud-hint{font-size:11.5px;line-height:1.55;color:var(--ahud-muted);margin:0 0 12px}
.ahud-colors{display:flex;gap:14px;flex-wrap:wrap;margin-bottom:13px}
.ahud-color{flex:1;min-width:190px;display:flex;align-items:center;gap:9px;background:rgba(8,14,26,.48);border:1px solid var(--ahud-line);border-radius:11px;padding:7px 9px}
.ahud-color label{font-size:11.5px;color:var(--ahud-muted);white-space:nowrap}
.ahud-color input[type=color]{width:32px;height:28px;padding:0;border:0;background:transparent;cursor:pointer;flex:none}
.ahud-color input[type=color]::-webkit-color-swatch-wrapper{padding:0}
.ahud-color input[type=color]::-webkit-color-swatch{border-radius:7px;border:1px solid rgba(255,255,255,.25)}
.ahud-hex{width:86px;background:rgba(255,255,255,.05);border:1px solid var(--ahud-line);border-radius:7px;color:#e9f1ff;font:12px ui-monospace,"Cascadia Code",Consolas,monospace;padding:5px 7px;outline:none;letter-spacing:.4px}
.ahud-hex:focus{border-color:rgba(124,196,255,.65)}
.ahud-sliders{display:grid;grid-template-columns:repeat(auto-fit,minmax(270px,1fr));gap:11px 20px}
.ahud-slider{display:flex;flex-direction:column;gap:5px}
.ahud-slider-top{display:flex;justify-content:space-between;align-items:baseline;gap:8px}
.ahud-slider-top label{font-size:12px;color:#c1cde2}
.ahud-slider-top output{font:11.5px ui-monospace,"Cascadia Code",Consolas,monospace;color:#b9dcff;background:rgba(96,166,255,.10);border-radius:6px;padding:2px 6px}
.ahud-slider input[type=range]{width:100%;height:18px;margin:0;accent-color:#7cc4ff;cursor:pointer;background:transparent}
.ahud-slider small{font-size:10.5px;color:#798aa6}
.ahud-row{display:flex;align-items:center;justify-content:space-between;gap:15px;flex-wrap:wrap;padding:11px 0;border-top:1px solid rgba(124,156,215,.11)}
.ahud-row:first-of-type{border-top:0;padding-top:0}
.ahud-row-info{min-width:170px;flex:1}
.ahud-row-info b{display:block;font-size:12.5px;font-weight:600;color:#dce7f9;margin-bottom:3px}
.ahud-row-info small{font-size:11px;line-height:1.55;color:var(--ahud-muted)}
.ahud-control{display:flex;align-items:center;gap:9px;flex-wrap:wrap}
.ahud-range-wrap{display:flex;align-items:center;gap:9px}
.ahud-range-wrap input[type=range]{width:180px;max-width:36vw;accent-color:#7cc4ff;cursor:pointer}
.ahud-range-val{font:11.5px ui-monospace,"Cascadia Code",Consolas,monospace;color:#c5e3ff;min-width:42px;text-align:right}
.ahud-select{background:#111b2e;color:#e4eefc;border:1px solid var(--ahud-line);border-radius:8px;padding:6px 9px;font:12px inherit;outline:none}
.ahud-select:focus{border-color:rgba(124,196,255,.55)}
.ahud-seg{display:inline-flex;padding:3px;gap:2px;border-radius:10px;background:rgba(8,14,26,.55);border:1px solid var(--ahud-line)}
.ahud-seg button{border:0;background:transparent;color:#9aabc4;font:inherit;font-size:12px;padding:5px 11px;border-radius:7px;cursor:pointer}
.ahud-seg button.active{background:rgba(96,166,255,.20);color:#fff;font-weight:600}
.ahud-warn{color:#ffc48c;font-size:11px;line-height:1.5;margin-top:5px;max-width:430px}
.ahud-foot{display:flex;align-items:center;justify-content:space-between;gap:12px;flex-wrap:wrap;margin-top:4px;padding:4px 2px 0}
.ahud-save{display:flex;align-items:center;gap:7px;font-size:12px;color:var(--ahud-muted);min-height:22px}
.ahud-save i{width:7px;height:7px;border-radius:50%;background:#7d8da8;display:inline-block}
.ahud-save.saved{color:#a9e6c6}.ahud-save.saved i{background:#47e08f;box-shadow:0 0 8px rgba(71,224,143,.6)}
.ahud-save.saving{color:#bcd9ff}.ahud-save.saving i{background:#7cc4ff;animation:ahud-pulse 1s ease-in-out infinite}
.ahud-save.error{color:#ffaaa3}.ahud-save.error i{background:#ff786e}
.ahud-foot-btns{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.ahud-loading{display:flex;align-items:center;justify-content:center;min-height:260px;color:var(--ahud-muted);font-size:13px;gap:10px}
.ahud-spinner{width:16px;height:16px;border-radius:50%;border:2px solid rgba(124,196,255,.22);border-top-color:#7cc4ff;animation:ahud-spin 0.9s linear infinite}
.ahud-errbox{max-width:560px;margin:34px auto;padding:18px 20px;border-radius:16px;background:rgba(255,110,100,.08);border:1px solid rgba(255,120,110,.3);color:#ffd1cb;font-size:13px;line-height:1.7}
.ahud-errbox b{display:block;font-size:14px;color:#fff;margin-bottom:5px}
@keyframes ahud-spin{to{--ahud-angle:360deg}}
@keyframes ahud-pulse{0%,100%{opacity:.4}50%{opacity:1}}
@media (prefers-reduced-motion:reduce){.ahud-preview-pill::before{animation:none}.ahud-spinner{animation:none}}
`

    function cloneTheme(theme) { return JSON.parse(JSON.stringify(theme)) }

    function editable(config) {
      return {
        opacity: config.opacity,
        log_lines: config.log_lines,
        summary_mode: config.summary_mode,
        theme: cloneTheme(config.theme),
      }
    }

    async function api(method, endpoint, body) {
      const options = { method, credentials: 'same-origin', headers: {} }
      if (body !== undefined) {
        options.headers['Content-Type'] = 'application/json'
        options.body = JSON.stringify(body)
      }
      let response
      try {
        response = await fetch(API + endpoint, options)
      } catch (error) {
        throw new Error('网络请求失败（' + (error && error.message ? error.message : '未知错误') + '）')
      }
      let data = null
      try { data = await response.json() } catch (error) { /* handled below */ }
      if (!response.ok || !data || data.ok === false) {
        throw new Error((data && data.error) || ('控制服务返回 HTTP ' + response.status))
      }
      return data
    }

    function WhaleLogo(props) {
      const rawId = useId()
      const id = 'ahud-whale-' + String(rawId).replace(/[^a-zA-Z0-9_-]/g, '')
      const size = typeof props.size === 'number' ? props.size : 20
      return h('svg', {
        width: size, height: Math.round(size * 0.83), viewBox: '0 0 23.16 17.04',
        role: 'img', 'aria-label': 'DeepSeek', style: { display: 'block', flex: 'none' },
      }, h('defs', null, h('linearGradient', { id, x1: '0', y1: '0', x2: '0.85', y2: '1' },
        h('stop', { offset: '0', stopColor: '#F4FBFF' }),
        h('stop', { offset: '0.38', stopColor: '#B9E9FF' }),
        h('stop', { offset: '0.72', stopColor: '#7ED0FF' }),
        h('stop', { offset: '1', stopColor: '#55B4FF' }))),
      h('path', { d: WHALE_PATH, fill: 'url(#' + id + ')' }))
    }

    function AgentHudIcon(props) {
      return h(WhaleLogo, { size: props && typeof props.size === 'number' ? props.size : 22 })
    }

    function HexInput(props) {
      const [text, setText] = useState(props.value)
      useEffect(() => { setText(props.value) }, [props.value])
      function commit(raw) {
        let s = String(raw || '').trim()
        if (!s.startsWith('#')) s = '#' + s
        if (/^#[0-9a-fA-F]{6}$/.test(s)) props.onChange(s.toUpperCase())
        else setText(props.value)
      }
      return h('input', {
        className: 'ahud-hex', value: text, maxLength: 7, spellCheck: false, 'aria-label': props.label,
        onChange: event => setText(event.target.value),
        onBlur: event => commit(event.target.value),
        onKeyDown: event => { if (event.key === 'Enter') { commit(event.currentTarget.value); event.currentTarget.blur() } },
      })
    }

    function Preview(props) {
      const spec = props.theme[props.mode]
      const meta = MODES.find(m => m.id === props.mode) || MODES[0]
      const pillStyle = {
        '--ahud-head': spec.head, '--ahud-tail': spec.tail,
        '--ahud-period': Number(spec.period).toFixed(2) + 's', '--ahud-alpha': String(spec.alpha),
      }
      return h('div', { className: 'ahud-preview' },
        h('div', { className: 'ahud-preview-pill', style: pillStyle },
          h('span', { className: 'ahud-preview-dot' }),
          h('div', null,
            h('strong', null, '正在跑的任务'),
            h('small', null, meta.label + ' · ' + meta.hint))),
        h('div', { className: 'ahud-preview-meta' },
          h('span', null, h('i', { style: { background: spec.head } }), '头色 ' + spec.head),
          h('span', null, h('i', { style: { background: spec.tail } }), '尾色 ' + spec.tail)))
    }

    function AgentHudPanel() {
      const [server, setServer] = useState(null)
      const [draft, setDraft] = useState(null)
      const [connError, setConnError] = useState('')
      const [save, setSave] = useState({ kind: 'idle', text: '设置会自动保存并即时生效' })
      const [mode, setMode] = useState('running')
      const [actionBusy, setActionBusy] = useState(false)
      const [saveNonce, setSaveNonce] = useState(0)
      const mountedRef = useRef(true)
      const dirtyRef = useRef(false)
      const skipRef = useRef(false)
      const loadedRevRef = useRef('')
      const seqRef = useRef(0)
      const draftRef = useRef(null)

      const adopt = useCallback((config) => {
        const next = editable(config)
        draftRef.current = next
        dirtyRef.current = false
        skipRef.current = true
        setDraft(next)
      }, [])

      const refresh = useCallback(async (initial) => {
        try {
          const data = await api('GET', '/state')
          if (!mountedRef.current) return
          setConnError('')
          setServer(prev => (prev ? { ...prev, ...data } : data))
          if (initial || (!dirtyRef.current && data.rev !== loadedRevRef.current)) {
            loadedRevRef.current = data.rev
            adopt(data.config)
          }
        } catch (error) {
          if (!mountedRef.current) return
          setConnError(String(error && error.message ? error.message : error))
        }
      }, [adopt])

      useEffect(() => {
        mountedRef.current = true
        refresh(true)
        const timer = setInterval(() => { refresh(false) }, 1600)
        return () => {
          mountedRef.current = false
          clearInterval(timer)
        }
      }, [refresh])

      const saveDraft = useCallback(async (snapshot) => {
        const seq = ++seqRef.current
        setSave({ kind: 'saving', text: '正在同步到悬浮窗…' })
        try {
          const data = await api('POST', '/config', {
            opacity: snapshot.opacity,
            log_lines: snapshot.log_lines,
            summary_mode: snapshot.summary_mode,
            theme: snapshot.theme,
          })
          if (seq !== seqRef.current || !mountedRef.current) return
          loadedRevRef.current = data.rev
          dirtyRef.current = false
          setConnError('')
          setServer(prev => ({ ...(prev || {}), ...data }))
          const now = new Date()
          const stamp = [now.getHours(), now.getMinutes(), now.getSeconds()].map(n => String(n).padStart(2, '0')).join(':')
          setSave({ kind: 'saved', text: '已实时应用到悬浮窗 · ' + stamp })
        } catch (error) {
          if (seq !== seqRef.current || !mountedRef.current) return
          dirtyRef.current = true
          setSave({ kind: 'error', text: '应用失败：' + String(error && error.message ? error.message : error) })
        }
      }, [])

      useEffect(() => {
        if (!draft) return undefined
        if (skipRef.current) { skipRef.current = false; return undefined }
        dirtyRef.current = true
        const timer = setTimeout(() => { saveDraft(draft) }, 300)
        return () => clearTimeout(timer)
      }, [draft, saveNonce, saveDraft])

      const edit = useCallback((updater) => {
        setDraft(prev => {
          if (!prev) return prev
          const next = updater(prev)
          draftRef.current = next
          dirtyRef.current = true
          return next
        })
      }, [])

      const editMode = useCallback((field, value) => {
        edit(prev => ({
          ...prev,
          theme: {
            ...prev.theme,
            preset: 'custom',
            [mode]: { ...prev.theme[mode], [field]: value },
          },
        }))
      }, [edit, mode])

      function applyPreset(id) {
        edit(prev => ({ ...prev, theme: cloneTheme(PRESETS[id]) }))
      }

      function restoreDefaults() {
        if (!server) return
        const d = server.defaults
        edit(prev => ({
          ...prev,
          opacity: d.opacity,
          log_lines: d.log_lines,
          summary_mode: d.summary_mode,
          theme: cloneTheme(d.theme),
        }))
      }

      async function runAction(action) {
        setActionBusy(true)
        try {
          const data = await api('POST', '/action', { action })
          loadedRevRef.current = data.rev
          dirtyRef.current = false
          setServer(prev => ({ ...(prev || {}), ...data }))
          setSave({ kind: 'saved', text: action === 'stop' ? '已停止悬浮窗' : '悬浮窗已启动' })
        } catch (error) {
          setSave({ kind: 'error', text: '启动失败：' + String(error && error.message ? error.message : error) })
        } finally {
          setActionBusy(false)
        }
      }

      function renderHeader() {
        const runtime = server && server.runtime ? server.runtime : { running: false, pid: null }
        return h('header', { className: 'ahud-head' },
          h('div', { className: 'ahud-brand' },
            h('span', { className: 'ahud-logo' }, h(WhaleLogo, { size: 34 })),
            h('div', null,
              h('h1', null, 'Agent HUD 控制台'),
              h('p', null, 'DSH 任务悬浮胶囊 · 在侧边栏直接调外观'))),
          h('div', { className: 'ahud-head-actions' },
            h('span', { className: 'ahud-run ' + (runtime.running ? 'on' : 'off') },
              h('i'), runtime.running ? ('悬浮窗运行中 · PID ' + runtime.pid) : '悬浮窗未运行'),
            h('button', {
              className: 'ahud-btn ghost', disabled: actionBusy, title: '重新启动悬浮窗并重载配置',
              onClick: () => runAction('restart'),
            }, actionBusy ? '处理中…' : (runtime.running ? '重启悬浮窗' : '启动悬浮窗'))))
      }

      function renderTask() {
        const r = server ? server.runtime : null
        const p = server ? server.progress : null
        const running = r && r.running
        const dot = p ? (p.status === 'running' || p.status === 'thinking' ? '#47E08F' : p.status === 'error' ? '#FF5D62' : p.status === 'waiting_background' ? '#F5C451' : '#7b8ba5') : '#6d7e99'
        return h('div', { className: 'ahud-task' },
          h('span', { className: 'ahud-task-dot', style: { background: dot } }),
          h('b', null, running ? 'HUD 在线' : 'HUD 离线'),
          p ? h('span', { className: 'ahud-task-sum', title: p.summary }, '[' + (STATUS_LABEL[p.status] || p.status || '未知') + '] ' + (p.summary || '暂无摘要') + (p.total_steps ? ' · ' + p.step + '/' + p.total_steps : '')) : h('span', { className: 'ahud-task-sum' }, '等待 progress.json 数据…'),
          p && p.project ? h('span', null, '项目 ' + p.project) : null,
          p && p.model ? h('span', null, p.model) : null,
          connError ? h('span', { className: 'ahud-conn', title: connError }, '控制服务连接中断，正在重试…') : null)
      }

      function renderThemeCard() {
        const theme = draft.theme
        const limits = server.limits || {}
        const spec = theme[mode] || theme.running
        const modeMeta = MODES.find(m => m.id === mode) || MODES[0]
        const lim = limits[mode] || { fps: [8, 24], period: [0.8, 8], trail: [0.06, 0.5], width: [1.4, 5], alpha: [0.3, 1] }
        return h('section', { className: 'ahud-card' },
          h('div', { className: 'ahud-card-head' },
            h('h2', null, '跑马灯流光'),
            h('div', { className: 'ahud-presets' },
              h('span', { style: { fontSize: '11px', color: '#899bb8', marginRight: '2px' } }, '预设'),
              PRESET_ORDER.map(id => h('button', {
                key: id, className: 'ahud-preset' + (theme.preset === id ? ' active' : ''),
                onClick: () => applyPreset(id), title: '套用「' + PRESET_LABELS[id] + '」配色',
              }, h('i', { style: { background: 'linear-gradient(135deg,' + PRESETS[id].running.head + ',' + PRESETS[id].running.tail + ')' } }), PRESET_LABELS[id])))),
          h('div', { className: 'ahud-modes' },
            MODES.map(item => h('button', {
              key: item.id, className: 'ahud-mode' + (mode === item.id ? ' active' : ''),
              onClick: () => setMode(item.id),
            }, h('i', { style: { background: item.dot } }), item.label))),
          h(Preview, { theme, mode }),
          h('p', { className: 'ahud-hint' }, modeMeta.hint),
          h('div', { className: 'ahud-colors' },
            h('div', { className: 'ahud-color' },
              h('label', null, '头部亮色'),
              h('input', { type: 'color', value: /^#[0-9A-Fa-f]{6}$/.test(spec.head) ? spec.head : '#FFE08A', 'aria-label': '头部亮色', onChange: event => editMode('head', event.target.value.toUpperCase()) }),
              h(HexInput, { value: spec.head, label: '头部亮色十六进制', onChange: value => editMode('head', value) })),
            h('div', { className: 'ahud-color' },
              h('label', null, '尾部拖尾色'),
              h('input', { type: 'color', value: /^#[0-9A-Fa-f]{6}$/.test(spec.tail) ? spec.tail : '#F2A93E', 'aria-label': '尾部拖尾色', onChange: event => editMode('tail', event.target.value.toUpperCase()) }),
              h(HexInput, { value: spec.tail, label: '尾部拖尾色十六进制', onChange: value => editMode('tail', value) }))),
          h('div', { className: 'ahud-sliders' },
            FIELDS.map(field => {
              const range = lim[field.key] || [0, 1]
              const value = Number(spec[field.key])
              const base = FLOW_BASE_PERIOD[mode] || 4.6
              const speedRange = [base / range[1], base / range[0]]
              const shownValue = field.speed ? base / Math.max(0.05, value) : value
              const shownText = field.speed
                ? shownValue.toFixed(2) + '× · 一圈 ' + value.toFixed(1) + ' s'
                : field.fmt(value)
              const helpText = field.speed
                ? '往右拖 = 流光更快（按各模式基准速度换算倍率）；松手自动保存并实时生效'
                : field.key === 'trail'
                  ? '数值越大，拽出来的尾巴越长；范围 ' + Math.round(range[0] * 100) + '% – ' + Math.round(range[1] * 100) + '%'
                  : '可调范围 ' + range[0] + ' – ' + range[1]
              return h('div', { className: 'ahud-slider', key: field.key },
                h('div', { className: 'ahud-slider-top' },
                  h('label', { htmlFor: 'ahud-' + field.key }, field.label),
                  h('output', null, shownText)),
                h('input', {
                  id: 'ahud-' + field.key, type: 'range',
                  min: field.speed ? speedRange[0] : range[0],
                  max: field.speed ? speedRange[1] : range[1],
                  step: field.step, value: shownValue,
                  'aria-label': field.label,
                  onChange: event => {
                    const next = Number(event.target.value)
                    editMode(field.key, field.speed ? Number((base / Math.max(0.05, next)).toFixed(3)) : next)
                  },
                }),
                h('small', null, helpText))
            })))
      }

      function renderDisplayCard() {
        const flashState = server.config.flash
        return h('section', { className: 'ahud-card' },
          h('div', { className: 'ahud-card-head' }, h('h2', null, '显示与摘要')),
          h('div', { className: 'ahud-row' },
            h('div', { className: 'ahud-row-info' },
              h('b', null, '悬浮窗透明度'),
              h('small', null, '整套胶囊的不透明度；跑马灯亮度请在上面单独调。')),
            h('div', { className: 'ahud-range-wrap' },
              h('input', {
                type: 'range', min: 60, max: 100, step: 1, value: Math.round(draft.opacity * 100),
                'aria-label': '悬浮窗透明度', onChange: event => edit((prev) => ({ ...prev, opacity: Number(event.target.value) / 100 })),
              }),
              h('span', { className: 'ahud-range-val' }, Math.round(draft.opacity * 100) + '%'))),
          h('div', { className: 'ahud-row' },
            h('div', { className: 'ahud-row-info' },
              h('b', null, '日志浮层保留行数'),
              h('small', null, '在 progress.json 中只保留最近这么多行，避免文件越来越大。')),
            h('select', {
              className: 'ahud-select', value: draft.log_lines, 'aria-label': '日志浮层保留行数',
              onChange: event => edit((prev) => ({ ...prev, log_lines: Number(event.target.value) })),
            }, (server.log_line_choices || [50, 100, 200, 400, 600, 1000]).map(n => h('option', { key: n, value: n }, n + ' 行')))),
          h('div', { className: 'ahud-row' },
            h('div', { className: 'ahud-row-info' },
              h('b', null, '摘要模式'),
              h('small', null, 'local 用本地规则截断，不联网、不花 Token；flash 仅在悬浮窗的 Flash 摘要设置里启用并填好 Key 后才会联网，失败会自动回退 local。'),
              draft.summary_mode === 'flash' && (!flashState.enabled || !flashState.has_key)
                ? h('div', { className: 'ahud-warn' }, !flashState.has_key ? '还没有填写 API Key：当前会回退为本地摘要。请在悬浮窗右键 → Flash 摘要设置里完成配置。' : 'Flash 摘要尚未启用：请在悬浮窗右键 → Flash 摘要设置里勾选启用。')
                : null),
            h('div', { className: 'ahud-control' },
              h('div', { className: 'ahud-seg' },
                h('button', { className: draft.summary_mode === 'local' ? 'active' : '', onClick: () => edit((prev) => ({ ...prev, summary_mode: 'local' })) }, 'local · 本地'),
                h('button', { className: draft.summary_mode === 'flash' ? 'active' : '', onClick: () => edit((prev) => ({ ...prev, summary_mode: 'flash' })) }, 'flash · 联网')))))
      }

      if (!server && !draft) {
        return h('div', { className: 'ahud-root', 'data-agent-hud-console': 'true' },
          h('style', null, CSS),
          connError
            ? h('div', { className: 'ahud-errbox' },
              h('b', null, '暂时连不上 Agent HUD 控制服务'),
              connError,
              h('div', { style: { marginTop: '8px', color: '#b7c5dc' } }, '确认插件已启用；这个页面会每 1.6 秒自动重试。'))
            : h('div', { className: 'ahud-loading' }, h('span', { className: 'ahud-spinner' }), '正在连接 Agent HUD 控制服务…'))
      }

      return h('div', { className: 'ahud-root', 'data-agent-hud-console': 'true' },
        h('style', null, CSS),
        h('div', { className: 'ahud-shell' },
          renderHeader(),
          renderTask(),
          draft ? renderThemeCard() : null,
          draft ? renderDisplayCard() : null,
          draft ? h('footer', { className: 'ahud-foot' },
            h('div', { className: 'ahud-save ' + save.kind }, h('i'), h('span', null, save.text)),
            h('div', { className: 'ahud-foot-btns' },
              h('button', { className: 'ahud-btn ghost', onClick: restoreDefaults, title: '恢复琥珀金默认外观、100% 透明度、200 行日志与本地摘要' }, '恢复默认'),
              h('button', { className: 'ahud-btn warm', onClick: () => setSaveNonce(n => n + 1) }, '立即应用'))) : null))
    }

    return {
      inject: ['slots'],
      apply(ctx) {
        ctx.slots.inject('main', () => ctx.slots.register({
          name: 'main', key: 'agent-hud', label: () => 'Agent HUD',
        }, AgentHudPanel))
        ctx.slots.inject('sidebar.panellist', () => ctx.slots.register({
          name: 'sidebar.panellist', id: 'agent-hud', order: 30, label: () => 'Agent HUD',
        }, AgentHudIcon))
      },
    }
  },
})
