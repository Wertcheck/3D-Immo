/** JSON des Building Models (`immo_model`, Schema 1.0). Längen in ganzen mm, z oben. */
export type Method =
  | 'manual' | 'user_measurement' | 'device_scan' | 'floorplan_annotation'
  | 'floorplan_extraction' | 'photogrammetry' | 'ai_estimate' | 'default_assumption'
export type Verification = 'unverified' | 'user_confirmed' | 'measured'

export interface Meta {
  provenance: { method: Method; createdAt: string; sourceId?: string | null }
  confidence: number
  verification: Verification
}
export type Sourced<T> = Meta & { value: T }

export interface Point { x: number; y: number }
export type Side = 'left' | 'right'
export type Alignment = 'center' | 'left' | 'right'
export type WallKind = 'exterior' | 'interior' | 'unknown'
export type OpeningKind = 'door' | 'window' | 'passage'
export type Hinge = 'start_left' | 'start_right' | 'end_left' | 'end_right'
export type FixedKind = 'column' | 'shaft' | 'kitchen' | 'sanitary' | 'radiator' | 'other'

interface Base { id: string; existence: Meta }
export interface Node extends Base { type: 'node'; position: Sourced<Point> }
export interface Wall extends Base {
  type: 'wall'
  startNode: string
  endNode: string
  thickness: Sourced<number>
  height: Sourced<number>
  alignment: Sourced<Alignment>
  kind: Sourced<WallKind>
}
export interface Opening extends Base {
  type: 'opening'
  hostWall: string
  kind: Sourced<OpeningKind>
  offset: Sourced<number>
  width: Sourced<number>
  height: Sourced<number>
  sillHeight: Sourced<number>
  hinge: Sourced<Hinge> | null
}
export interface Segment { wallId: string; side: Side; fromNode: string; toNode: string }
/** Erster Ring aussen gegen den Uhrzeigersinn, weitere sind Löcher. */
export type Rings = Segment[][]
export interface Space extends Base {
  type: 'space'
  name: Sourced<string>
  usage: Sourced<string>
  boundary: Sourced<Rings>
}
export interface Slab extends Base { type: 'slab'; kind: Sourced<'floor' | 'ceiling'>; outline: Sourced<Point[]>; thickness: Sourced<number> }
export interface Stair extends Base { type: 'stair'; fromLevel: string; toLevel: string; outline: Sourced<Point[]> }
export interface FixedElement extends Base {
  type: 'fixed_element'
  kind: Sourced<FixedKind>
  outline: Sourced<Point[]>
  height: Sourced<number>
  baseHeight: Sourced<number>
}
export type Ref =
  | { ref: 'node'; nodeId: string }
  | { ref: 'wall_side'; wallId: string; side: Side }
  | { ref: 'opening_edge'; openingId: string; edge: 'start' | 'end' | 'bottom' | 'top' }
  | { ref: 'surface'; surface: 'floor' | 'ceiling' }
export interface Measurement extends Base {
  type: 'measurement'
  kind: 'distance' | 'height'
  first: Ref
  second: Ref
  value: Sourced<number>
  tolerance?: number
  status: 'active' | 'superseded'
}
export interface MaterialAssignment extends Base {
  type: 'material'
  slabId: string | null
  wallId: string | null
  side: Side | null
  spaceId: string | null
  materialRef: Sourced<string>
}
export type Item = Node | Wall | Opening | Space | Slab | Stair | FixedElement | Measurement | MaterialAssignment

export interface Level extends Base {
  type: 'level'
  index: Sourced<number>
  elevation: Sourced<number>
  defaultHeight: Sourced<number>
  scaleStatus: Sourced<'calibrated' | 'uncalibrated'>
  completeness: Sourced<'complete' | 'partial'>
  scaleStamp: string
  nodes: Node[]
  walls: Wall[]
  openings: Opening[]
  spaces: Space[]
  slabs: Slab[]
  stairs: Stair[]
  fixedElements: FixedElement[]
  measurements: Measurement[]
  materials: MaterialAssignment[]
}
export interface Building { schemaVersion: string; id: string; name: string; levels: Level[] }

export interface Conflict {
  id: string
  kind: 'value' | 'existence'
  elementId: string
  elementType: string
  levelId: string | null
  field: string | null
  existing: Sourced<unknown> | null
  proposed: Sourced<unknown> | null
  existingElement: Item | Level | null
  proposedElement: Item | Level | null
  deletionId: string | null
  certainty: 'certain' | 'likely' | 'uncertain' | null
  status: 'open' | 'resolved'
}

export const COLLECTION = {
  node: 'nodes', wall: 'walls', opening: 'openings', space: 'spaces', slab: 'slabs', stair: 'stairs',
  fixed_element: 'fixedElements', measurement: 'measurements', material: 'materials',
} as const

/** Client-Form der Operationen; Autor, Zeit und Basisrevision setzt der Server. */
export type ModelOp = { confirmSupersede?: boolean } & (
  | { op: 'AddElement'; levelId: string | null; element: Item | Level }
  | { op: 'DeleteElement'; elementId: string }
  /** Etage samt Inhalt */
  | { op: 'DeleteLevel'; levelId: string }
  /** Mit `position` entsteht die Ecke dabei, sonst gibt es sie schon; `newWallIds`: Teil am Anfang, Teil am Ende. */
  | { op: 'SplitWall'; wallId: string; nodeId: string; position: Point | null; newWallIds: [string, string] }
  | { op: 'SetAttribute'; elementId: string; field: string; value: unknown }
  | { op: 'MoveNode'; nodeId: string; position: Point }
  | { op: 'ConfirmMeasurement'; measurementId: string }
  | { op: 'CalibrateScale'; levelId: string; measurementId: string; first: Ref; second: Ref; value: number }
  | { op: 'ResolveConflict'; conflictId: string; choice: 'keep_existing' | 'take_proposed' }
)
