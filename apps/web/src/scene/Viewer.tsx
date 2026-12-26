import { useMemo, useState } from 'react'
import { clippedOpenings, Index, vagueSpaces } from '../model/geometry'
import type { Building, Level } from '../model/types'
import { Button, Notice, Segmented, Select } from '../ui/kit'
import { go } from '../ui/route'
import { ORBIT_HELP, TOUCH } from './controls'
import Scene from './Scene'

/** Leeres Gebäude von aussen ansehen oder begehen. */
export default function Viewer({ building, level, setLevel }: { building: Building; level: Level; setLevel: (id: string) => void }) {
  const [walk, setWalk] = useState(false)
  const [walls, setWalls] = useState<'full' | 'half'>('full')
  const [stacked, setStacked] = useState(false)
  const [room, setRoom] = useState('')
  const short = useMemo(() => clippedOpenings(new Index(level)).size, [level])
  const vague = useMemo(() => vagueSpaces(level).map((s) => s.name.value), [level])
  const lower = building.levels.some((l) => l.elevation.value < level.elevation.value)
  return (
    <main className={`viewer${walk ? ' walking' : ''}`}>
      <div className="options">
        <Segmented label="Blick" value={walk ? 'walk' : 'orbit'} onChange={(v) => setWalk(v === 'walk')} options={[['orbit', 'Von außen', 'orbit'], ['walk', 'Rundgang', 'walk']]} />
        {!walk && <Segmented label="Wandhöhe" value={walls} onChange={setWalls} options={[['full', 'Volle Wände'], ['half', 'Halbe Wände']]} />}
        {!walk && lower && <label className="check"><input type="checkbox" checked={stacked} onChange={(e) => setStacked(e.target.checked)} /><span>Etagen darunter</span></label>}
        {walk && level.spaces.length > 0 && <Select label="Start in" value={room} onChange={(e) => setRoom(e.target.value)} options={[['', 'Größter Raum'], ...level.spaces.map((s) => [s.id, s.name.value] as const)]} />}
        {walk && building.levels.length > 1 && <Climb building={building} level={level} setLevel={setLevel} />}
      </div>
      <Scene building={building} level={level} walk={walk} cut={walls === 'half' ? 1100 : undefined} stacked={stacked} startRoom={room || null}
        label={`3D-Modell mit ${level.walls.length} Wänden und ${level.spaces.length} Räumen. Die Angaben dazu stehen in der Ansicht Grundriss.`} />
      {level.scaleStatus.value === 'calibrated' && short + vague.length > 0 && <div className="stage-note"><Notice tone="warn" action={<Button onClick={() => go(`/b/${building.id}/plan`)}>Zum Grundriss</Button>}>{short > 0 && <>{short === 1 ? 'Eine Öffnung reicht' : `${short} Öffnungen reichen`} in eine Wandecke und {short === 1 ? 'ist' : 'sind'} hier schmaler oder nicht zu sehen. </>}
        {vague.length > 0 && <>Im exportierten Modell fehlt der Boden von {vague.join(', ')}, weil dort Wände zu nah beieinander liegen.</>}</Notice></div>}
      {level.scaleStatus.value === 'uncalibrated' && <div className="stage-note"><Notice tone="warn" action={<Button onClick={() => go(`/b/${building.id}/plan`)}>Zum Grundriss</Button>}>Diese Etage hat noch keinen Maßstab. Größen und Proportionen zur Raumhöhe können falsch wirken.</Notice></div>}
      <p className="help">{walk ? (TOUCH ? 'Daumenfeld zum Gehen, wischen zum Umsehen.' : 'Gehen mit Pfeiltasten oder WASD. Umsehen durch Ziehen.') : ORBIT_HELP}</p>
    </main>
  )
}

export function Climb({ building, level, setLevel }: { building: Building; level: Level; setLevel: (id: string) => void }) {
  const order = [...building.levels].sort((a, b) => a.elevation.value - b.elevation.value)
  const i = order.findIndex((l) => l.id === level.id)
  return <>
    <Button disabled={!order[i + 1]} onClick={() => setLevel(order[i + 1]!.id)}>Etage hoch</Button>
    <Button disabled={!order[i - 1]} onClick={() => setLevel(order[i - 1]!.id)}>Etage runter</Button>
  </>
}
