import { useThree, type ThreeEvent } from '@react-three/fiber'
import { useEffect, useMemo } from 'react'
import { BoxGeometry, BufferAttribute, BufferGeometry, Color, DoubleSide, EdgesGeometry } from 'three'
import type { ObjectBox, ResolvedInstance, ResolvedLight, ResolvedSurface } from '../api/interior'
import { furnitureMesh, type Form } from '../model/furniture'
import { levelMesh, rgb, type MeshData } from '../model/mesh'
import type { Building, Level } from '../model/types'

/** Macht aus Modelldaten eine GPU-Geometrie und gibt sie beim Wechsel wieder frei. */
export function useGeometry(data: MeshData | null): BufferGeometry | null {
  const geometry = useMemo(() => {
    if (!data?.positions.length) return null
    const g = new BufferGeometry()
    g.setAttribute('position', new BufferAttribute(data.positions, 3))
    g.setAttribute('normal', new BufferAttribute(data.normals, 3))
    g.setAttribute('color', new BufferAttribute(data.colors, 3))
    return g
  }, [data])
  const invalidate = useThree((s) => s.invalidate)
  const gl = useThree((s) => s.gl)
  useEffect(() => {
    gl.shadowMap.needsUpdate = true
    invalidate()
    return () => geometry?.dispose()
  }, [geometry, gl, invalidate])
  return geometry
}

export function Solid({ data, shadow = true }: { data: MeshData | null; shadow?: boolean }) {
  const geometry = useGeometry(data)
  return geometry && <mesh geometry={geometry} castShadow={shadow} receiveShadow><meshStandardMaterial vertexColors roughness={0.88} /></mesh>
}
export function Glass({ data }: { data: MeshData | null }) {
  const geometry = useGeometry(data)
  return geometry && <mesh geometry={geometry}><meshStandardMaterial vertexColors transparent opacity={0.3} roughness={0.1} side={DoubleSide} depthWrite={false} /></mesh>
}

export const hex = ([r, g, b]: readonly [number, number, number]) => `#${[r, g, b].map((v) => v.toString(16).padStart(2, '0')).join('')}`

export function LevelModel({ building, level, cut, ceiling, surfaces }: { building: Building; level: Level; cut?: number | undefined; ceiling: boolean; surfaces?: ResolvedSurface[] }) {
  const mesh = useMemo(() => levelMesh(building, level, {
    ...(cut ? { cut } : {}),
    surfaces: new Map((surfaces ?? []).map((s) => [s.surface === 'wall' ? `wall:${s.wallId}:${s.side}` : `${s.surface}:${s.spaceId}`, rgb(hex(s.color))])),
  }), [building, level, cut, surfaces])
  return (
    <group position={[0, level.elevation.value / 1000, 0]}>
      <Solid data={mesh.solid} />
      <Glass data={mesh.glass} />
      {ceiling && <Solid data={mesh.ceiling} shadow={false} />}
    </group>
  )
}

const edges = new EdgesGeometry(new BoxGeometry(1, 1, 1))

export interface Placed { object: ObjectBox; instance: ResolvedInstance; form?: Form | undefined }

export function Furniture({ item: { object: o, instance, form }, selected, ghost, offset, onDown, onPick }: {
  item: Placed; selected?: boolean; ghost?: boolean; offset?: { x: number; y: number } | null; onDown?: () => void; onPick?: () => void
}) {
  const color = hex(o.color)
  const mesh = useMemo(() => furnitureMesh(o.shape, o.width, o.depth, o.height, color, form), [o.shape, o.width, o.depth, o.height, color, form])
  const bad = !instance.valid
  return (
    <group
      position={[(o.x + (offset?.x ?? 0)) / 1000, o.z / 1000, -(o.y + (offset?.y ?? 0)) / 1000]} rotation={[0, (o.rotation_deg * Math.PI) / 180, 0]}
      {...(onDown ? { onPointerDown: (e: ThreeEvent<PointerEvent>) => (e.stopPropagation(), onDown()) } : {})}
      {...(onPick ? { onClick: (e: ThreeEvent<MouseEvent>) => (e.stopPropagation(), e.delta < 6 && onPick()) } : {})}
    >
      {ghost ? <Glass data={mesh.solid} /> : <Solid data={mesh.solid} />}
      {mesh.glass && <Glass data={mesh.glass} />}
      {(selected || bad || ghost) && (
        <lineSegments geometry={edges} position={[0, o.height / 2000, 0]} scale={[o.width / 1000 + 0.02, o.height / 1000 + 0.02, o.depth / 1000 + 0.02]}>
          <lineBasicMaterial color={bad ? '#d0382b' : ghost ? '#7a5cc9' : '#1f8f72'} depthTest={!selected} />
        </lineSegments>
      )}
    </group>
  )
}

/** Näherung der Farbe einer Leuchte aus ihrer Farbtemperatur. */
export function kelvinColor(k: number): Color {
  const t = k / 100
  const clamp = (v: number) => Math.max(0, Math.min(255, v)) / 255
  return new Color(
    1, clamp(99.47 * Math.log(t) - 161.12), t <= 19 ? 0 : clamp(138.52 * Math.log(t - 10) - 305.04),
  )
}

/** Abends leuchten höchstens acht Leuchten, die nächsten zur Blickmitte. */
export function Lamps({ lights, near }: { lights: ResolvedLight[]; near: { x: number; y: number } }) {
  const chosen = useMemo(() => [...lights].sort((a, b) => Math.hypot(a.x - near.x, a.y - near.y) - Math.hypot(b.x - near.x, b.y - near.y)).slice(0, 8), [lights, near.x, near.y])
  return <>{chosen.map((l) => (
    <pointLight key={l.id} position={[l.x / 1000, l.z / 1000 - 0.12, -l.y / 1000]} color={kelvinColor(l.kelvin)} intensity={(l.lumens / (4 * Math.PI)) * 0.05} distance={9} decay={1.7} />
  ))}</>
}
