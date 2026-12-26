import { Canvas, useThree } from '@react-three/fiber'
import { useEffect, useMemo, useState } from 'react'
import { Box3, LoadingManager, Sphere, Vector3, type Group, type Mesh } from 'three'
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js'
import { Loading, Notice } from '../ui/kit'
import { Orbit, ORBIT_HELP, type Frame } from './controls'

/** Lädt nur, was in der Datei selbst steht; Verweise nach aussen werden abgewiesen. */
function parse(file: Blob): Promise<Group> {
  const manager = new LoadingManager()
  manager.setURLModifier((url) => (/^(blob|data):/.test(url) ? url : 'data:,'))
  return file.arrayBuffer().then((data) => new GLTFLoader(manager).parseAsync(data, '')).then((g) => g.scene)
}

export default function ModelViewer({ file, title }: { file: Blob; title: string }) {
  const [model, setModel] = useState<Group | null>(null)
  const [failed, setFailed] = useState(false)
  useEffect(() => {
    let gone = false
    let loaded: Group | null = null
    parse(file).then((g) => {
      loaded = g
      if (gone) release(g)
      else setModel(g)
    }, () => !gone && setFailed(true))
    return () => {
      gone = true
      if (loaded) release(loaded)
    }
  }, [file])
  const frame = useMemo<Frame | null>(() => {
    if (!model) return null
    const ball = new Box3().setFromObject(model).getBoundingSphere(new Sphere(new Vector3(), 5))
    return { center: [ball.center.x, ball.center.y, ball.center.z], radius: Math.max(1, ball.radius) }
  }, [model])
  if (failed) return <Notice tone="error">Das 3D-Modell konnte nicht gelesen werden.</Notice>
  if (!model || !frame) return <Loading text="3D-Modell wird geladen …" />
  return (
    <div className="scene">
      <Canvas dpr={[1, 1.75]} frameloop="demand">
        <hemisphereLight args={['#ffffff', '#b9b2a4', 1.5]} />
        <directionalLight intensity={2} position={[frame.center[0] - 6, frame.center[1] + 14, frame.center[2] + 5]} />
        <primitive object={model} />
        <Orbit frame={frame} />
        <Refresh />
      </Canvas>
      <p className="sr-only">Drehbares 3D-Modell: {title}</p>
      <p className="help">{ORBIT_HELP}</p>
    </div>
  )
}
const Refresh = () => {
  const invalidate = useThree((s) => s.invalidate)
  useEffect(() => invalidate(), [invalidate])
  return null
}
function release(group: Group) {
  group.traverse((o) => {
    const mesh = o as Mesh
    mesh.geometry?.dispose()
    for (const m of [mesh.material].flat()) m?.dispose()
  })
}
