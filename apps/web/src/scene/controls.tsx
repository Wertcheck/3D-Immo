import { useFrame, useThree } from '@react-three/fiber'
import { useEffect, useRef, type RefObject } from 'react'
import { type PerspectiveCamera, Vector3 } from 'three'
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js'
import { project } from '../model/geometry'
import type { Barrier } from '../model/mesh'
import type { Point } from '../model/types'

export const TOUCH = matchMedia('(pointer: coarse)').matches
export const ORBIT_HELP = TOUCH ? 'Ein Finger dreht, zwei Finger zoomen und verschieben.' : 'Ziehen zum Drehen, Mausrad zum Zoomen, rechte Maustaste zum Verschieben.'

export interface Frame { center: [number, number, number]; radius: number }

/** Blick von aussen: drehen, zoomen, verschieben. Zeichnet nur bei Bewegung. */
export function Orbit({ frame, enabled = true, top }: { frame: Frame; enabled?: boolean; top?: boolean }) {
  const { camera, gl, invalidate, size } = useThree()
  const controls = useRef<OrbitControls | null>(null)
  const [cx, cy, cz] = frame.center
  useEffect(() => {
    const c = new OrbitControls(camera, gl.domElement)
    c.maxPolarAngle = Math.PI / 2 - 0.03
    c.minDistance = 1
    c.enableDamping = false
    c.addEventListener('change', () => invalidate())
    controls.current = c
    return () => c.dispose()
  }, [camera, gl, invalidate])
  useEffect(() => {
    const c = controls.current!
    c.maxDistance = frame.radius * 6
    c.target.set(cx, cy, cz)
    const lens = camera as PerspectiveCamera
    lens.fov = 38
    lens.near = 0.1
    lens.far = frame.radius * 12 + 50
    const tall = Math.max(1, size.height / size.width)
    const distance = (frame.radius * Math.max(0.92, tall * 1.02)) / Math.tan((lens.fov * Math.PI) / 360)
    const direction = top ? new Vector3(0, 1, 0.001) : new Vector3(-0.42, 0.95, 0.72)
    camera.position.copy(direction.normalize().multiplyScalar(distance)).add(c.target)
    lens.updateProjectionMatrix()
    c.update()
    invalidate()
    // nur bei neuem Ausschnitt, nicht bei jeder Grössenänderung
  }, [cx, cy, cz, frame.radius, top, camera, invalidate])
  useEffect(() => {
    if (controls.current) controls.current.enabled = enabled
  }, [enabled])
  return null
}

export interface WalkInput { forward: number; strafe: number; turn: number; lookX: number; lookY: number }
export const stillInput = (): WalkInput => ({ forward: 0, strafe: 0, turn: 0, lookX: 0, lookY: 0 })

const BODY_MM = 200
/** Schiebt den Punkt aus Wänden heraus, sodass man an ihnen entlanggleitet. */
export function collide(p: Point, walls: Barrier[]): Point {
  let at = p
  for (let i = 0; i < 3; i++)
    for (const w of walls) {
      const hit = project(at, w.a, w.b)
      const min = w.half + BODY_MM
      if (hit.distance >= min || hit.distance === 0) continue
      const k = min / hit.distance
      at = { x: hit.at.x + (at.x - hit.at.x) * k, y: hit.at.y + (at.y - hit.at.y) * k }
    }
  return at
}

const KEYS: Record<string, [keyof WalkInput, number]> = {
  KeyW: ['forward', 1], ArrowUp: ['forward', 1], KeyS: ['forward', -1], ArrowDown: ['forward', -1],
  KeyA: ['strafe', -1], KeyD: ['strafe', 1], ArrowLeft: ['turn', 1], ArrowRight: ['turn', -1], KeyQ: ['turn', 1], KeyE: ['turn', -1],
}

/** Rundgang auf Augenhöhe: Tasten, Ziehen zum Umsehen, Daumenfeld auf dem Touchscreen. */
export function Walk({ start, floor, walls, pad, eye = 1650, onMove }: {
  start: Point & { yaw?: number }; floor: number; walls: Barrier[]; pad: RefObject<WalkInput>; eye?: number; onMove?: (p: Point) => void
}) {
  const { camera, gl, invalidate } = useThree()
  const at = useRef({ x: start.x, y: start.y, yaw: start.yaw ?? 0, pitch: 0 })
  const held = useRef(new Set<string>())
  useEffect(() => {
    at.current = { x: start.x, y: start.y, yaw: start.yaw ?? 0, pitch: -0.06 }
    const lens = camera as PerspectiveCamera
    lens.fov = 68
    lens.near = 0.05
    lens.updateProjectionMatrix()
    invalidate()
  }, [start, camera, invalidate])
  useEffect(() => {
    const el = gl.domElement
    let last: { x: number; y: number; id: number } | null = null
    const down = (e: PointerEvent) => {
      if (last) return
      last = { x: e.clientX, y: e.clientY, id: e.pointerId }
      el.setPointerCapture(e.pointerId)
    }
    const move = (e: PointerEvent) => {
      if (last?.id !== e.pointerId) return
      pad.current.lookX += e.clientX - last.x
      pad.current.lookY += e.clientY - last.y
      last = { x: e.clientX, y: e.clientY, id: e.pointerId }
      invalidate()
    }
    const up = (e: PointerEvent) => { if (last?.id === e.pointerId) last = null }
    const key = (e: KeyboardEvent) => {
      if (!(e.code in KEYS) || e.ctrlKey || e.metaKey || e.altKey || (e.target as HTMLElement).closest('input, select, textarea, dialog')) return
      e.preventDefault()
      if (e.type === 'keydown') held.current.add(e.code)
      else held.current.delete(e.code)
      invalidate()
    }
    const stop = () => held.current.clear()
    const wake = () => invalidate()
    el.addEventListener('pointerdown', down)
    el.addEventListener('pointermove', move)
    el.addEventListener('pointerup', up)
    el.addEventListener('pointercancel', up)
    addEventListener('keydown', key)
    addEventListener('keyup', key)
    addEventListener('blur', stop)
    addEventListener('immo-walk', wake)
    return () => {
      el.removeEventListener('pointerdown', down)
      el.removeEventListener('pointermove', move)
      el.removeEventListener('pointerup', up)
      el.removeEventListener('pointercancel', up)
      removeEventListener('keydown', key)
      removeEventListener('keyup', key)
      removeEventListener('blur', stop)
      removeEventListener('immo-walk', wake)
    }
  }, [gl, invalidate, pad])
  useFrame((_, raw) => {
    const input = { ...pad.current }
    for (const code of held.current) {
      const [axis, k] = KEYS[code]!
      input[axis] += k
    }
    const p = at.current
    const dt = Math.min(raw, 0.1)
    p.yaw += input.turn * 1.8 * dt + input.lookX * 0.0045
    p.pitch = Math.max(-1.2, Math.min(1.2, p.pitch + input.lookY * 0.004))
    pad.current.lookX = pad.current.lookY = 0
    const length = Math.hypot(input.forward, input.strafe)
    if (length > 0.05) {
      const speed = (1500 * dt * Math.min(1, length)) / length
      const [f, s] = [input.forward * speed, input.strafe * speed]
      const next = { x: p.x + Math.cos(p.yaw) * f + Math.sin(p.yaw) * s, y: p.y + Math.sin(p.yaw) * f - Math.cos(p.yaw) * s }
      // höchstens 150 mm je Bild: kein Durchtunneln
      Object.assign(p, collide(next, walls))
      onMove?.({ x: p.x, y: p.y })
    }
    camera.position.set(p.x / 1000, (floor + eye) / 1000, -p.y / 1000)
    camera.rotation.set(p.pitch, p.yaw - Math.PI / 2, 0, 'YXZ')
    if (length > 0.05 || input.turn) invalidate()
  })
  return null
}
