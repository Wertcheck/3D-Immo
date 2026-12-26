import { useCallback, useEffect, useImperativeHandle, useLayoutEffect, useRef, useState, type ReactNode, type Ref } from 'react'
import type { Point } from '../model/types'
import { Button } from '../ui/kit'

/** Bildschirm = (x * s + tx, -y * s + ty); Modell in mm mit y nach oben. */
export interface View { s: number; tx: number; ty: number }
export interface Screen { view: View; at: (p: Point) => Point; mm: (px: number) => number }
export interface Grab { move: (p: Point) => void; end: () => void; cancel: () => void }
export interface CanvasHandle { fit: () => void; show: (p: Point) => void }
type Box = { x0: number; y0: number; x1: number; y1: number }

interface Props {
  label: string
  /** Wird beim ersten Anzeigen und mit "Einpassen" gezeigt. */
  box: Box
  className?: string
  /** Inhalt in mm. */
  children?: ReactNode
  /** Inhalt in Pixeln über dem Plan. */
  overlay?: (screen: Screen) => ReactNode
  onTap: (p: Point, radius: number) => void
  onHover?: (p: Point | null, radius: number) => void
  /** Liefert einen Griff, wenn an der Stelle etwas verschoben werden kann; sonst bewegt sich die Ansicht. */
  onGrab?: (p: Point, radius: number, mouse: boolean) => Grab | null
  /** Pfeiltaste für die Auswahl; true, wenn verarbeitet. */
  onArrow?: (delta: Point) => boolean
  /** Ansage für die Tastaturbedienung. */
  describe?: (p: Point, radius: number) => string
  step?: number
  ref?: Ref<CanvasHandle>
}

/** Plan-Leinwand: Zoom, Verschieben, Fingergesten und ein Fadenkreuz für die Tastatur. */
export function Canvas({ label, box, className, children, overlay, onTap, onHover, onGrab, onArrow, describe, step = 100, ref }: Props) {
  const svg = useRef<SVGSVGElement>(null)
  const [size, setSize] = useState({ w: 0, h: 0, top: 0 })
  const [view, setView] = useState<View | null>(null)
  const [cross, setCross] = useState<Point | null>(null)
  const pointers = useRef(new Map<number, Point>())
  /** Zweiter Klick eines Doppelklicks, der woanders begann, etwa auf dem Knopf, der diese Ansicht öffnet. */
  const clicks = useRef({ count: 0, stray: false })
  const gesture = useRef<{ start: Point; moved: boolean; grab: Grab | null; mouse: boolean } | null>(null)

  useLayoutEffect(() => {
    const el = svg.current!
    const watch = new ResizeObserver(() => setSize({ w: el.clientWidth, h: el.clientHeight, top: el.getBoundingClientRect().top }))
    watch.observe(el)
    return () => watch.disconnect()
  }, [])

  const fit = useCallback(() => {
    if (!size.w) return
    const pad = Math.min(56, size.w * 0.08, size.h * 0.08)
    const [w, h] = [Math.max(500, box.x1 - box.x0), Math.max(500, box.y1 - box.y0)]
    const s = Math.min((size.w - 2 * pad) / w, (size.h - 2 * pad) / h, 0.5)
    setView({ s, tx: size.w / 2 - ((box.x0 + box.x1) / 2) * s, ty: size.h / 2 + ((box.y0 + box.y1) / 2) * s })
  }, [size, box])
  useEffect(() => {
    if (!view && size.w) fit()
  }, [view, size, fit])
  // Rückt die Leinwand unter einer Werkzeugleiste nach unten, bleibt der Plan am Fleck; sonst bleibt die Mitte stehen
  const before = useRef(size)
  useEffect(() => {
    const old = before.current
    before.current = size
    if (old.w && size.w) setView((v) => v && { ...v, tx: v.tx + (size.w - old.w) / 2, ty: v.ty + (size.top === old.top ? (size.h - old.h) / 2 : old.top - size.top) })
  }, [size])
  useImperativeHandle(ref, () => ({
    fit,
    show: (p) => setView((v) => {
      if (!v) return v
      const [x, y] = [p.x * v.s + v.tx, -p.y * v.s + v.ty]
      return x > 40 && y > 40 && x < size.w - 40 && y < size.h - 40 ? v : { ...v, tx: size.w / 2 - p.x * v.s, ty: size.h / 2 + p.y * v.s }
    }),
  }), [fit, size])

  const zoom = useCallback((factor: number, x = size.w / 2, y = size.h / 2) =>
    setView((v) => {
      if (!v) return v
      const s = Math.max(0.002, Math.min(1.5, v.s * factor))
      const k = s / v.s
      return { s, tx: x - (x - v.tx) * k, ty: y - (y - v.ty) * k }
    }), [size])
  useEffect(() => {
    // React meldet wheel passiv an; hier muss das Scrollen der Seite verhindert werden
    const el = svg.current!
    const wheel = (e: WheelEvent) => {
      e.preventDefault()
      const r = el.getBoundingClientRect()
      if (e.ctrlKey || !e.shiftKey) zoom(Math.exp(-e.deltaY * (e.ctrlKey ? 0.01 : 0.0015)), e.clientX - r.left, e.clientY - r.top)
      else setView((v) => v && { ...v, tx: v.tx - e.deltaY })
    }
    el.addEventListener('wheel', wheel, { passive: false })
    return () => el.removeEventListener('wheel', wheel)
  }, [zoom])

  const v = view ?? { s: 0.05, tx: 0, ty: 0 }
  const pixel = (e: { clientX: number; clientY: number }): Point => {
    const r = svg.current!.getBoundingClientRect()
    return { x: e.clientX - r.left, y: e.clientY - r.top }
  }
  const model = (p: Point): Point => ({ x: (p.x - v.tx) / v.s, y: -(p.y - v.ty) / v.s })
  const reach = (mouse: boolean) => (mouse ? 12 : 22) / v.s

  const down = (e: React.PointerEvent) => {
    if (e.button > 1) return
    svg.current!.setPointerCapture(e.pointerId)
    const p = pixel(e)
    pointers.current.set(e.pointerId, p)
    setCross(null)
    if (pointers.current.size === 1) gesture.current = { start: p, moved: e.button === 1, grab: null, mouse: e.pointerType === 'mouse' }
    else if (gesture.current) {
      gesture.current.grab?.cancel()
      gesture.current = { ...gesture.current, moved: true, grab: null }
    }
  }
  const move = (e: React.PointerEvent) => {
    const p = pixel(e)
    const last = pointers.current.get(e.pointerId)
    if (!last) return onHover?.(model(p), reach(true))
    const g = gesture.current!
    if (pointers.current.size === 2) {
      const other = [...pointers.current].find(([id]) => id !== e.pointerId)![1]
      const [a, b] = [Math.hypot(last.x - other.x, last.y - other.y), Math.hypot(p.x - other.x, p.y - other.y)]
      const [mx, my] = [(last.x + other.x) / 2, (last.y + other.y) / 2]
      pointers.current.set(e.pointerId, p)
      if (a > 5) zoom(b / a, mx, my)
      return setView((x) => x && { ...x, tx: x.tx + (p.x - last.x) / 2, ty: x.ty + (p.y - last.y) / 2 })
    }
    if (!g.moved) {
      if (Math.hypot(p.x - g.start.x, p.y - g.start.y) < (g.mouse ? 4 : 9)) return
      g.moved = true
      g.grab = onGrab?.(model(g.start), reach(g.mouse), g.mouse) ?? null
    }
    pointers.current.set(e.pointerId, p)
    if (g.grab) g.grab.move(model(p))
    else setView((x) => x && { ...x, tx: x.tx + p.x - last.x, ty: x.ty + p.y - last.y })
  }
  const up = (e: React.PointerEvent) => {
    if (!pointers.current.delete(e.pointerId)) return
    const g = gesture.current
    if (pointers.current.size || !g) return
    gesture.current = null
    if (e.type === 'pointercancel') return g.grab?.cancel()
    if (g.grab) g.grab.end()
    else if (!g.moved && !(g.mouse && clicks.current.stray)) onTap(model(pixel(e)), reach(g.mouse))
  }
  const key = (e: React.KeyboardEvent) => {
    if (e.ctrlKey || e.metaKey || e.altKey) return
    const arrow = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, 1], ArrowDown: [0, -1] }[e.key]
    if (arrow) {
      e.preventDefault()
      const k = e.shiftKey ? step / 10 : step
      const delta = { x: arrow[0]! * k, y: arrow[1]! * k }
      if (onArrow?.(delta)) return
      const from = cross ?? (() => {
        const m = model({ x: size.w / 2, y: size.h / 2 })
        return { x: Math.round(m.x / step) * step, y: Math.round(m.y / step) * step }
      })()
      const next = cross ? { x: from.x + delta.x, y: from.y + delta.y } : from
      setCross(next)
      onHover?.(next, step / 2)
      const [x, y] = [next.x * v.s + v.tx, -next.y * v.s + v.ty]
      if (x < 30 || y < 30 || x > size.w - 30 || y > size.h - 30) setView({ ...v, tx: size.w / 2 - next.x * v.s, ty: size.h / 2 + next.y * v.s })
    } else if ((e.key === 'Enter' || e.key === ' ') && cross) (e.preventDefault(), onTap(cross, step / 2))
    else if (e.key === '+' ) zoom(1.25)
    else if (e.key === '-') zoom(0.8)
    else if (e.key === '0') fit()
  }
  const screen: Screen = { view: v, at: (p) => ({ x: p.x * v.s + v.tx, y: -p.y * v.s + v.ty }), mm: (px) => px / v.s }
  const c = cross && screen.at(cross)
  return (
    <div className={`canvas ${className ?? ''}`}>
      <svg ref={svg} tabIndex={0} role="application" aria-label={label} aria-roledescription="Plan" aria-describedby="canvas-help"
        onMouseDown={(e) => (clicks.current = { count: e.detail, stray: e.detail > 1 && clicks.current.count !== e.detail - 1 })}
        onPointerDown={down} onPointerMove={move} onPointerUp={up} onPointerCancel={up} onPointerLeave={() => onHover?.(null, 0)}
        onKeyDown={key} onBlur={() => setCross(null)}>
        <defs>
          <pattern id="grid" width={1000 * v.s} height={1000 * v.s} patternUnits="userSpaceOnUse" x={v.tx} y={v.ty}>
            <path d={`M${1000 * v.s} 0H0V${1000 * v.s}`} className="grid" />
          </pattern>
          <pattern id="hatch" width="7" height="7" patternUnits="userSpaceOnUse" patternTransform={`scale(${1 / v.s}) rotate(45)`}>
            <rect width="7" height="7" className="hatch-back" /><path d="M0 0V7" className="hatch-line" />
          </pattern>
        </defs>
        {v.s > 0.008 && <rect width="100%" height="100%" fill="url(#grid)" />}
        {view && <g transform={`matrix(${v.s} 0 0 ${-v.s} ${v.tx} ${v.ty})`}>{children}</g>}
        {view && overlay?.(screen)}
        {c && <path className="crosshair" d={`M${c.x - 14} ${c.y}h28M${c.x} ${c.y - 14}v28`} />}
      </svg>
      <p id="canvas-help" className="sr-only">Pfeiltasten bewegen ein Fadenkreuz oder das ausgewählte Element, mit Umschalttaste in kleinen Schritten. Eingabetaste wählt oder setzt einen Punkt. Plus und Minus zoomen, 0 zeigt alles.</p>
      <p className="sr-only" aria-live="polite">{cross && describe?.(cross, step / 2)}</p>
      <div className="zoom">
        <Button icon="plus" compact onClick={() => zoom(1.3)}>Vergrößern</Button>
        <Button icon="zoomOut" compact onClick={() => zoom(1 / 1.3)}>Verkleinern</Button>
        <Button icon="fit" compact onClick={fit}>Alles zeigen</Button>
      </div>
    </div>
  )
}
