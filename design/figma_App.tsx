import { useState, useMemo, useEffect, useRef } from 'react'

type Reading = {
  id: number
  systolic: number
  diastolic: number
  pulse: number
  date: string
  time: string
  note: string
}

type Category = {
  label: string
  color: string
  bg: string
  border: string
  description: string
}

function classify(sys: number, dia: number): Category {
  if (sys < 120 && dia < 80)
    return { label: 'Normal', color: '#2ec99e', bg: 'rgba(46,201,158,0.12)', border: 'rgba(46,201,158,0.35)', description: 'Optimal range' }
  if (sys < 130 && dia < 80)
    return { label: 'Elevated', color: '#f5a623', bg: 'rgba(245,166,35,0.12)', border: 'rgba(245,166,35,0.35)', description: 'Monitor closely' }
  if (sys < 140 || dia < 90)
    return { label: 'Stage 1', color: '#f5a623', bg: 'rgba(245,166,35,0.12)', border: 'rgba(245,166,35,0.35)', description: 'Consult physician' }
  if (sys < 180 || dia < 120)
    return { label: 'Stage 2', color: '#e8375a', bg: 'rgba(232,55,90,0.12)', border: 'rgba(232,55,90,0.35)', description: 'Medical attention' }
  return { label: 'Crisis', color: '#e8375a', bg: 'rgba(232,55,90,0.2)', border: 'rgba(232,55,90,0.6)', description: 'Emergency' }
}

const INITIAL_READINGS: Reading[] = [
  { id: 1, systolic: 118, diastolic: 76, pulse: 68, date: '2026-08-13', time: '07:42', note: 'Morning, fasted' },
  { id: 2, systolic: 124, diastolic: 80, pulse: 72, date: '2026-08-12', time: '08:10', note: 'Morning' },
  { id: 3, systolic: 132, diastolic: 84, pulse: 75, date: '2026-08-11', time: '19:30', note: 'After work, stressed' },
  { id: 4, systolic: 121, diastolic: 79, pulse: 65, date: '2026-08-10', time: '07:55', note: '' },
  { id: 5, systolic: 116, diastolic: 74, pulse: 62, date: '2026-08-09', time: '08:05', note: 'After walk' },
  { id: 6, systolic: 128, diastolic: 82, pulse: 70, date: '2026-08-08', time: '20:15', note: 'Evening, tired' },
  { id: 7, systolic: 119, diastolic: 77, pulse: 67, date: '2026-08-07', time: '07:30', note: 'Morning, rested' },
]

function ecgCycle(steps: number): number[] {
  const pts: number[] = []
  for (let i = 0; i < steps; i++) {
    const t = i / steps
    const p = 0.15 * Math.exp(-((t - 0.12) ** 2) / 0.0006)
    const q = -0.08 * Math.exp(-((t - 0.185) ** 2) / 0.00015)
    const r = 1.0 * Math.exp(-((t - 0.22) ** 2) / 0.00012)
    const s = -0.18 * Math.exp(-((t - 0.26) ** 2) / 0.00014)
    const tW = 0.28 * Math.exp(-((t - 0.42) ** 2) / 0.003)
    pts.push(p + q + r + s + tW)
  }
  return pts
}

function ppgCycle(steps: number): number[] {
  const pts: number[] = []
  for (let i = 0; i < steps; i++) {
    const t = i / steps
    const systolic = Math.exp(-((t - 0.2) ** 2) / 0.006)
    const dicrotic = 0.22 * Math.exp(-((t - 0.45) ** 2) / 0.004)
    pts.push(systolic + dicrotic)
  }
  return pts
}

function WaveformCanvas({
  color,
  generator,
  bpm,
  label,
  sublabel,
}: {
  color: string
  generator: (steps: number) => number[]
  bpm: number
  label: string
  sublabel: string
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const offsetRef = useRef(0)
  const rafRef = useRef(0)
  const CYCLE = 200

  useEffect(() => {
    const canvas = canvasRef.current
    if (!canvas) return
    const ctx = canvas.getContext('2d')!
    const cycle = generator(CYCLE)
    const bufLen = CYCLE * 3
    const buf = Array.from({ length: bufLen }, (_, i) => cycle[i % CYCLE])

    const draw = () => {
      const W = canvas.width, H = canvas.height
      ctx.clearRect(0, 0, W, H)

      ctx.strokeStyle = 'rgba(255,255,255,0.04)'
      ctx.lineWidth = 1
      for (let gx = 0; gx < W; gx += 40) {
        ctx.beginPath(); ctx.moveTo(gx, 0); ctx.lineTo(gx, H); ctx.stroke()
      }
      for (let gy = 0; gy < H; gy += 20) {
        ctx.beginPath(); ctx.moveTo(0, gy); ctx.lineTo(W, gy); ctx.stroke()
      }

      const mid = H * 0.55
      const amp = H * 0.38
      const step = W / CYCLE

      const grad = ctx.createLinearGradient(0, 0, W, 0)
      grad.addColorStop(0, color + '26')
      grad.addColorStop(0.65, color)
      grad.addColorStop(1, color)

      ctx.beginPath()
      ctx.strokeStyle = grad
      ctx.lineWidth = 1.8
      ctx.shadowColor = color
      ctx.shadowBlur = 6
      ctx.lineJoin = 'round'
      ctx.lineCap = 'round'

      const off = Math.floor(offsetRef.current) % CYCLE
      for (let x = 0; x < CYCLE; x++) {
        const idx = (off + x) % bufLen
        const y = mid - buf[idx] * amp
        if (x === 0) ctx.moveTo(x * step, y)
        else ctx.lineTo(x * step, y)
      }
      ctx.stroke()
      ctx.shadowBlur = 0

      offsetRef.current += bpm / 120
      rafRef.current = requestAnimationFrame(draw)
    }

    rafRef.current = requestAnimationFrame(draw)
    return () => cancelAnimationFrame(rafRef.current)
  }, [bpm, color, generator])

  return (
    <div style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.07)' }} className="rounded-xl p-3 flex flex-col gap-2">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <div className="w-1.5 h-1.5 rounded-full animate-pulse" style={{ background: color }} />
          <span className="text-xs font-mono uppercase tracking-widest" style={{ color: 'rgba(176,196,216,0.6)' }}>{label}</span>
        </div>
        <div className="flex items-center gap-2">
          <span className="text-xs font-mono" style={{ color: 'rgba(176,196,216,0.35)' }}>{sublabel}</span>
          <span className="text-xs font-mono px-1.5 py-0.5 rounded" style={{ background: 'rgba(255,255,255,0.05)', color, fontSize: '10px' }}>LIVE</span>
        </div>
      </div>
      <canvas
        ref={canvasRef}
        width={800}
        height={72}
        className="w-full rounded"
        style={{ height: '72px' }}
      />
      <div className="flex justify-between" style={{ color: 'rgba(176,196,216,0.25)', fontSize: '10px', fontFamily: 'DM Mono, monospace' }}>
        <span>25 mm/s</span>
        <span>10 mm/mV</span>
        <span>0.05–150 Hz</span>
      </div>
    </div>
  )
}

function GaugeDial({ systolic, diastolic }: { systolic: number; diastolic: number }) {
  const cat = classify(systolic, diastolic)
  const min = 90, max = 180
  const clamp = Math.min(Math.max(systolic, min), max)
  const frac = (clamp - min) / (max - min)
  const startAngle = 220
  const sweep = 260
  const angle = startAngle + frac * sweep
  const r = 72, cx = 90, cy = 96
  const rad = (a: number) => (a * Math.PI) / 180

  const arcPath = (fromDeg: number, toDeg: number, radius: number) => {
    const from = { x: cx + radius * Math.cos(rad(fromDeg)), y: cy + radius * Math.sin(rad(fromDeg)) }
    const to = { x: cx + radius * Math.cos(rad(toDeg)), y: cy + radius * Math.sin(rad(toDeg)) }
    const large = toDeg - fromDeg > 180 ? 1 : 0
    return `M ${from.x} ${from.y} A ${radius} ${radius} 0 ${large} 1 ${to.x} ${to.y}`
  }

  const needleX = cx + (r - 10) * Math.cos(rad(angle))
  const needleY = cy + (r - 10) * Math.sin(rad(angle))

  return (
    <svg viewBox="0 0 180 130" className="w-full">
      <path d={arcPath(startAngle, startAngle + sweep, r)} fill="none" stroke="rgba(255,255,255,0.06)" strokeWidth="12" strokeLinecap="round" />
      <path d={arcPath(startAngle, startAngle + (30 / 90) * sweep, r)} fill="none" stroke="rgba(46,201,158,0.45)" strokeWidth="12" strokeLinecap="round" />
      <path d={arcPath(startAngle + (30 / 90) * sweep, startAngle + (40 / 90) * sweep, r)} fill="none" stroke="rgba(245,166,35,0.45)" strokeWidth="12" />
      <path d={arcPath(startAngle + (40 / 90) * sweep, startAngle + sweep, r)} fill="none" stroke="rgba(232,55,90,0.45)" strokeWidth="12" strokeLinecap="round" />
      <path d={arcPath(startAngle, angle, r)} fill="none" stroke={cat.color} strokeWidth="12" strokeLinecap="round" opacity="0.9" />
      <circle cx={needleX} cy={needleY} r="5" fill={cat.color} />
      <circle cx={cx} cy={cy} r="3" fill={cat.color} opacity="0.4" />
      <text x={cx} y={cy - 16} textAnchor="middle" fill="rgba(255,255,255,0.3)" fontSize="7" fontFamily="DM Mono">mmHg</text>
      <text x={cx} y={cy + 6} textAnchor="middle" fill="white" fontSize="26" fontFamily="DM Mono" fontWeight="500">{systolic}</text>
      <text x={cx} y={cy + 20} textAnchor="middle" fill="rgba(255,255,255,0.45)" fontSize="10" fontFamily="DM Mono">/{diastolic}</text>
    </svg>
  )
}

function MiniChart({ readings }: { readings: Reading[] }) {
  const last14 = readings.slice(0, 14).reverse()
  if (last14.length < 2) return null
  const W = 400, H = 70, pad = 12
  const lo = Math.min(...last14.map(r => r.diastolic)) - 8
  const hi = Math.max(...last14.map(r => r.systolic)) + 8
  const xScale = (i: number) => pad + (i / (last14.length - 1)) * (W - 2 * pad)
  const yScale = (v: number) => H - pad - ((v - lo) / (hi - lo)) * (H - 2 * pad)

  const sysPath = last14.map((r, i) => `${i === 0 ? 'M' : 'L'} ${xScale(i)} ${yScale(r.systolic)}`).join(' ')
  const diaPath = last14.map((r, i) => `${i === 0 ? 'M' : 'L'} ${xScale(i)} ${yScale(r.diastolic)}`).join(' ')
  const areaPath = [
    ...last14.map((r, i) => `${i === 0 ? 'M' : 'L'} ${xScale(i)} ${yScale(r.systolic)}`),
    ...last14.map((r, i) => `L ${xScale(last14.length - 1 - i)} ${yScale(last14[last14.length - 1 - i].diastolic)}`),
    'Z'
  ].join(' ')

  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full" preserveAspectRatio="none">
      <defs>
        <linearGradient id="ag" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor="#4a9eff" stopOpacity="0.12" />
          <stop offset="100%" stopColor="#4a9eff" stopOpacity="0.01" />
        </linearGradient>
      </defs>
      <path d={areaPath} fill="url(#ag)" />
      <path d={sysPath} fill="none" stroke="#e8375a" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" />
      <path d={diaPath} fill="none" stroke="#4a9eff" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" opacity="0.7" />
      {last14.map((r, i) => (
        <circle key={r.id} cx={xScale(i)} cy={yScale(r.systolic)} r="2" fill="#e8375a" />
      ))}
    </svg>
  )
}

function StatPill({ label, value, unit, color }: { label: string; value: number; unit: string; color: string }) {
  return (
    <div style={{ background: 'rgba(255,255,255,0.04)', border: '1px solid rgba(255,255,255,0.07)' }} className="rounded-lg px-3 py-2.5 flex flex-col gap-0.5">
      <span style={{ color: 'rgba(176,196,216,0.5)', fontSize: '10px', fontFamily: 'DM Mono, monospace', letterSpacing: '0.08em', textTransform: 'uppercase' }}>{label}</span>
      <div className="flex items-end gap-1">
        <span className="text-xl font-mono font-medium" style={{ color }}>{value}</span>
        <span className="font-mono mb-0.5" style={{ color: 'rgba(176,196,216,0.4)', fontSize: '11px' }}>{unit}</span>
      </div>
    </div>
  )
}

export default function App() {
  const [readings, setReadings] = useState<Reading[]>(INITIAL_READINGS)
  const [tab, setTab] = useState<'dashboard' | 'log' | 'add'>('dashboard')
  const [form, setForm] = useState({ systolic: '', diastolic: '', pulse: '', note: '' })
  const [formError, setFormError] = useState('')
  const [added, setAdded] = useState(false)

  const latest = readings[0]
  const latestCat = classify(latest.systolic, latest.diastolic)

  const avg = useMemo(() => {
    const n = Math.min(readings.length, 7)
    const slice = readings.slice(0, n)
    return {
      systolic: Math.round(slice.reduce((s, r) => s + r.systolic, 0) / n),
      diastolic: Math.round(slice.reduce((s, r) => s + r.diastolic, 0) / n),
      pulse: Math.round(slice.reduce((s, r) => s + r.pulse, 0) / n),
    }
  }, [readings])

  const handleAdd = () => {
    const sys = parseInt(form.systolic)
    const dia = parseInt(form.diastolic)
    const pul = parseInt(form.pulse)
    if (!sys || !dia || !pul || sys < 60 || sys > 250 || dia < 40 || dia > 150 || pul < 30 || pul > 200) {
      setFormError('Valid ranges: SYS 60–250, DIA 40–150, Pulse 30–200')
      return
    }
    const now = new Date()
    setReadings([{
      id: Date.now(), systolic: sys, diastolic: dia, pulse: pul,
      date: now.toISOString().slice(0, 10),
      time: now.toTimeString().slice(0, 5),
      note: form.note,
    }, ...readings])
    setForm({ systolic: '', diastolic: '', pulse: '', note: '' })
    setFormError('')
    setAdded(true)
    setTimeout(() => { setAdded(false); setTab('dashboard') }, 1200)
  }

  const formatDate = (d: string) =>
    new Date(d + 'T12:00:00').toLocaleDateString('en-US', { month: 'short', day: 'numeric' })

  const now = new Date()
  const timeStr = now.toLocaleTimeString('en-US', { hour: '2-digit', minute: '2-digit', hour12: false })
  const dateStr = now.toLocaleDateString('en-US', { weekday: 'short', month: 'short', day: 'numeric' })

  return (
    <div
      className="flex h-screen overflow-hidden"
      style={{ background: '#050c1a', fontFamily: "'DM Sans', sans-serif" }}
    >
      {/* ── Sidebar ── */}
      <aside
        className="flex flex-col shrink-0 h-full"
        style={{ width: '180px', borderRight: '1px solid rgba(255,255,255,0.07)', background: 'rgba(255,255,255,0.015)' }}
      >
        {/* Logo */}
        <div className="px-4 pt-5 pb-4" style={{ borderBottom: '1px solid rgba(255,255,255,0.06)' }}>
          <div className="flex items-center gap-2.5 mb-1">
            <div style={{ background: 'rgba(232,55,90,0.15)', border: '1px solid rgba(232,55,90,0.3)' }} className="w-7 h-7 rounded-lg flex items-center justify-center shrink-0">
              <svg width="14" height="14" viewBox="0 0 24 24" fill="none">
                <path d="M12 21.593c-5.63-5.539-11-10.297-11-14.402 0-3.791 3.068-5.191 5.281-5.191 1.312 0 4.151.501 5.719 4.457 1.59-3.968 4.464-4.447 5.726-4.447 2.54 0 5.274 1.621 5.274 5.181 0 4.069-5.136 8.625-11 14.402z" fill="#e8375a"/>
              </svg>
            </div>
            <div>
              <div className="text-xs font-semibold" style={{ color: '#eaf2f8', lineHeight: 1.2 }}>BP Monitor</div>
            </div>
          </div>
          <div className="text-xs font-mono mt-2" style={{ color: 'rgba(176,196,216,0.3)' }}>{timeStr}</div>
          <div style={{ color: 'rgba(176,196,216,0.25)', fontSize: '10px', fontFamily: 'DM Mono, monospace' }}>{dateStr}</div>
        </div>

        {/* Nav */}
        <nav className="flex flex-col px-3 py-4 gap-1">
          {([
            { key: 'dashboard', icon: '⬡', label: 'Dashboard' },
            { key: 'log', icon: '≡', label: 'History' },
            { key: 'add', icon: '+', label: 'Record' },
          ] as const).map(({ key, icon, label }) => (
            <button
              key={key}
              onClick={() => setTab(key)}
              className="flex items-center gap-2.5 px-3 py-2.5 rounded-lg text-left transition-all text-xs font-mono"
              style={{
                background: tab === key ? 'rgba(232,55,90,0.12)' : 'transparent',
                color: tab === key ? '#eaf2f8' : 'rgba(176,196,216,0.4)',
                border: tab === key ? '1px solid rgba(232,55,90,0.25)' : '1px solid transparent',
              }}
            >
              <span style={{ color: tab === key ? '#e8375a' : 'rgba(176,196,216,0.3)', fontSize: '14px', lineHeight: 1 }}>{icon}</span>
              {label}
            </button>
          ))}
        </nav>

        {/* Status badge at bottom */}
        <div className="mt-auto px-3 pb-5">
          <div
            className="rounded-lg px-3 py-2 text-center"
            style={{ background: latestCat.bg, border: `1px solid ${latestCat.border}` }}
          >
            <div className="text-xs font-mono font-medium" style={{ color: latestCat.color }}>{latestCat.label}</div>
            <div style={{ color: 'rgba(176,196,216,0.4)', fontSize: '10px', fontFamily: 'DM Mono, monospace' }}>{latestCat.description}</div>
          </div>
          <div className="mt-2 flex items-center gap-1.5 px-1">
            <div className="w-1.5 h-1.5 rounded-full animate-pulse" style={{ background: '#2ec99e' }} />
            <span style={{ color: 'rgba(176,196,216,0.3)', fontSize: '10px', fontFamily: 'DM Mono, monospace' }}>Monitoring</span>
          </div>
        </div>
      </aside>

      {/* ── Main content ── */}
      <div className="flex-1 flex flex-col min-w-0 overflow-hidden">

        {/* Top bar */}
        <header
          className="flex items-center justify-between px-5 py-3 shrink-0"
          style={{ borderBottom: '1px solid rgba(255,255,255,0.07)' }}
        >
          <span className="text-xs font-mono uppercase tracking-widest" style={{ color: 'rgba(176,196,216,0.4)' }}>
            {tab === 'dashboard' ? 'Patient Overview' : tab === 'log' ? 'Reading History' : 'New Reading'}
          </span>
          <div className="flex items-center gap-4">
            <span className="text-xs font-mono" style={{ color: 'rgba(176,196,216,0.3)' }}>
              {formatDate(latest.date)} · {latest.time} — last reading
            </span>
            <div style={{ background: 'rgba(46,201,158,0.1)', border: '1px solid rgba(46,201,158,0.25)' }} className="flex items-center gap-1.5 px-2.5 py-1 rounded-full">
              <div className="w-1.5 h-1.5 rounded-full" style={{ background: '#2ec99e' }} />
              <span className="text-xs font-mono" style={{ color: '#2ec99e' }}>Live</span>
            </div>
          </div>
        </header>

        {/* Page body */}
        <main className="flex-1 overflow-auto p-4">

          {/* ── DASHBOARD ── */}
          {tab === 'dashboard' && (
            <div className="h-full grid gap-4" style={{ gridTemplateColumns: '220px 1fr', gridTemplateRows: 'auto 1fr' }}>

              {/* Left column */}
              <div className="flex flex-col gap-3" style={{ gridRow: '1 / 3' }}>
                {/* Gauge card */}
                <div style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.07)' }} className="rounded-xl p-4 flex flex-col items-center gap-1">
                  <span className="text-xs font-mono uppercase tracking-widest self-start mb-1" style={{ color: 'rgba(176,196,216,0.45)' }}>Latest</span>
                  <GaugeDial systolic={latest.systolic} diastolic={latest.diastolic} />
                  <div className="flex gap-4 mt-1 w-full justify-center">
                    <div className="text-center">
                      <div className="text-base font-mono font-medium" style={{ color: '#e8375a' }}>{latest.systolic}</div>
                      <div style={{ color: 'rgba(176,196,216,0.35)', fontSize: '10px', fontFamily: 'DM Mono, monospace' }}>SYS</div>
                    </div>
                    <div className="text-center">
                      <div className="text-base font-mono font-medium" style={{ color: '#4a9eff' }}>{latest.diastolic}</div>
                      <div style={{ color: 'rgba(176,196,216,0.35)', fontSize: '10px', fontFamily: 'DM Mono, monospace' }}>DIA</div>
                    </div>
                    <div className="text-center">
                      <div className="text-base font-mono font-medium" style={{ color: '#eaf2f8' }}>{latest.pulse}</div>
                      <div style={{ color: 'rgba(176,196,216,0.35)', fontSize: '10px', fontFamily: 'DM Mono, monospace' }}>BPM</div>
                    </div>
                  </div>
                </div>

                {/* 7-day averages */}
                <div style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.07)' }} className="rounded-xl p-3 flex flex-col gap-2">
                  <span className="text-xs font-mono uppercase tracking-widest" style={{ color: 'rgba(176,196,216,0.45)' }}>7-Day Avg</span>
                  <StatPill label="Systolic" value={avg.systolic} unit="mmHg" color="#e8375a" />
                  <StatPill label="Diastolic" value={avg.diastolic} unit="mmHg" color="#4a9eff" />
                  <StatPill label="Pulse" value={avg.pulse} unit="bpm" color="#2ec99e" />
                </div>

                {/* BP ranges reference */}
                <div style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.07)' }} className="rounded-xl p-3 flex flex-col gap-2">
                  <span className="text-xs font-mono uppercase tracking-widest" style={{ color: 'rgba(176,196,216,0.45)' }}>Ranges</span>
                  {[
                    { label: 'Normal', range: '< 120/80', color: '#2ec99e' },
                    { label: 'Elevated', range: '120–129/<80', color: '#f5a623' },
                    { label: 'Stage 1', range: '130–139/80–89', color: '#f5a623' },
                    { label: 'Stage 2', range: '≥140/≥90', color: '#e8375a' },
                    { label: 'Crisis', range: '>180/>120', color: '#e8375a' },
                  ].map(row => (
                    <div key={row.label} className="flex items-center justify-between">
                      <div className="flex items-center gap-1.5">
                        <div className="w-1.5 h-1.5 rounded-full shrink-0" style={{ background: row.color }} />
                        <span className="text-xs" style={{ color: '#d4e2ef' }}>{row.label}</span>
                      </div>
                      <span style={{ color: 'rgba(176,196,216,0.4)', fontSize: '10px', fontFamily: 'DM Mono, monospace' }}>{row.range}</span>
                    </div>
                  ))}
                </div>
              </div>

              {/* Right column — waveforms + trend */}
              <div className="flex flex-col gap-3 min-w-0">
                {/* ECG */}
                <WaveformCanvas
                  color="#2ec99e"
                  generator={ecgCycle}
                  bpm={latest.pulse}
                  label="ECG — Lead II"
                  sublabel={`${latest.pulse} bpm`}
                />

                {/* PPG */}
                <WaveformCanvas
                  color="#4a9eff"
                  generator={ppgCycle}
                  bpm={latest.pulse}
                  label="PPG — Plethysmogram"
                  sublabel="SpO₂ 98%"
                />

                {/* Trend */}
                <div style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.07)' }} className="rounded-xl p-4 flex-1 flex flex-col gap-3 min-h-0">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-mono uppercase tracking-widest" style={{ color: 'rgba(176,196,216,0.45)' }}>14-Day Trend</span>
                    <div className="flex gap-3" style={{ color: 'rgba(176,196,216,0.4)', fontSize: '11px', fontFamily: 'DM Mono, monospace' }}>
                      <span className="flex items-center gap-1"><span className="w-3 h-px inline-block" style={{ background: '#e8375a', display: 'inline-block', verticalAlign: 'middle' }}></span>SYS</span>
                      <span className="flex items-center gap-1"><span className="w-3 h-px inline-block" style={{ background: '#4a9eff', display: 'inline-block', verticalAlign: 'middle' }}></span>DIA</span>
                    </div>
                  </div>
                  <div className="flex-1 min-h-0">
                    <MiniChart readings={readings} />
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* ── LOG ── */}
          {tab === 'log' && (
            <div className="flex flex-col gap-2 max-w-3xl">
              <p className="text-xs font-mono uppercase tracking-widest mb-2" style={{ color: 'rgba(176,196,216,0.35)' }}>{readings.length} readings</p>
              {readings.map(r => {
                const cat = classify(r.systolic, r.diastolic)
                return (
                  <div key={r.id} style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.07)' }} className="rounded-xl px-5 py-3 flex items-center gap-6">
                    <div className="flex flex-col min-w-[52px]">
                      <span className="text-xs font-mono" style={{ color: 'rgba(176,196,216,0.4)' }}>{formatDate(r.date)}</span>
                      <span style={{ color: 'rgba(176,196,216,0.25)', fontSize: '11px', fontFamily: 'DM Mono, monospace' }}>{r.time}</span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <span className="text-2xl font-mono font-medium" style={{ color: '#e8375a' }}>{r.systolic}</span>
                      <span className="font-mono text-lg" style={{ color: 'rgba(255,255,255,0.2)' }}>/</span>
                      <span className="text-2xl font-mono font-medium" style={{ color: '#4a9eff' }}>{r.diastolic}</span>
                      <span className="text-xs font-mono ml-1" style={{ color: 'rgba(176,196,216,0.35)' }}>mmHg</span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <span className="text-base font-mono" style={{ color: '#eaf2f8' }}>{r.pulse}</span>
                      <span style={{ color: 'rgba(176,196,216,0.35)', fontSize: '11px', fontFamily: 'DM Mono, monospace' }}>bpm</span>
                    </div>
                    <div className="flex-1 text-xs" style={{ color: 'rgba(176,196,216,0.4)' }}>{r.note}</div>
                    <div style={{ color: cat.color, background: cat.bg, border: `1px solid ${cat.border}` }} className="px-2.5 py-0.5 rounded-full text-xs font-mono shrink-0">
                      {cat.label}
                    </div>
                  </div>
                )
              })}
            </div>
          )}

          {/* ── ADD ── */}
          {tab === 'add' && (
            <div className="flex items-center justify-center h-full">
              {added ? (
                <div className="flex flex-col items-center gap-4">
                  <div style={{ background: 'rgba(46,201,158,0.15)', border: '1px solid rgba(46,201,158,0.4)' }} className="w-16 h-16 rounded-full flex items-center justify-center">
                    <svg width="28" height="28" viewBox="0 0 24 24" fill="none"><path d="M5 13l4 4L19 7" stroke="#2ec99e" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round"/></svg>
                  </div>
                  <p className="text-sm font-mono" style={{ color: '#2ec99e' }}>Reading saved</p>
                </div>
              ) : (
                <div style={{ background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.07)', width: '480px' }} className="rounded-2xl p-7 flex flex-col gap-5">
                  <h2 className="text-sm font-mono uppercase tracking-widest" style={{ color: 'rgba(176,196,216,0.6)' }}>New Reading</h2>

                  <div className="grid grid-cols-3 gap-4">
                    {[
                      { key: 'systolic', label: 'Systolic', placeholder: '120', unit: 'mmHg' },
                      { key: 'diastolic', label: 'Diastolic', placeholder: '80', unit: 'mmHg' },
                      { key: 'pulse', label: 'Pulse', placeholder: '70', unit: 'bpm' },
                    ].map(({ key, label, placeholder, unit }) => (
                      <div key={key} className="flex flex-col gap-1.5">
                        <label className="text-xs font-mono uppercase tracking-widest" style={{ color: 'rgba(176,196,216,0.5)' }}>{label}</label>
                        <input
                          type="number"
                          placeholder={placeholder}
                          value={form[key as keyof typeof form]}
                          onChange={e => setForm(f => ({ ...f, [key]: e.target.value }))}
                          className="w-full px-3 py-2 rounded-lg text-sm font-mono outline-none"
                          style={{ background: 'rgba(255,255,255,0.06)', border: '1px solid rgba(255,255,255,0.12)', color: '#eaf2f8' }}
                        />
                        <span className="text-xs font-mono" style={{ color: 'rgba(176,196,216,0.3)' }}>{unit}</span>
                      </div>
                    ))}
                  </div>

                  {form.systolic && form.diastolic && !isNaN(parseInt(form.systolic)) && !isNaN(parseInt(form.diastolic)) && (() => {
                    const sys = parseInt(form.systolic), dia = parseInt(form.diastolic)
                    if (sys >= 60 && sys <= 250 && dia >= 40 && dia <= 150) {
                      const cat = classify(sys, dia)
                      return (
                        <div style={{ background: cat.bg, border: `1px solid ${cat.border}` }} className="rounded-lg px-4 py-2 flex items-center justify-between">
                          <span className="text-xs font-mono" style={{ color: cat.color }}>{cat.label}</span>
                          <span className="text-xs" style={{ color: 'rgba(176,196,216,0.6)' }}>{cat.description}</span>
                        </div>
                      )
                    }
                    return null
                  })()}

                  <div className="flex flex-col gap-1.5">
                    <label className="text-xs font-mono uppercase tracking-widest" style={{ color: 'rgba(176,196,216,0.5)' }}>Note (optional)</label>
                    <input
                      type="text"
                      placeholder="e.g. Morning, fasted"
                      value={form.note}
                      onChange={e => setForm(f => ({ ...f, note: e.target.value }))}
                      className="w-full px-3 py-2 rounded-lg text-sm outline-none"
                      style={{ background: 'rgba(255,255,255,0.06)', border: '1px solid rgba(255,255,255,0.12)', color: '#eaf2f8' }}
                    />
                  </div>

                  {formError && <p className="text-xs font-mono" style={{ color: '#e8375a' }}>{formError}</p>}

                  <button
                    onClick={handleAdd}
                    className="w-full py-3 rounded-xl text-sm font-mono font-medium hover:opacity-90 active:scale-[0.98] transition-all"
                    style={{ background: '#e8375a', color: 'white' }}
                  >
                    Save Reading
                  </button>
                </div>
              )}
            </div>
          )}
        </main>
      </div>
    </div>
  )
}
