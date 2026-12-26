/** JSON von `immo_interior`. */
import type { Side } from '../model/types'

export interface Pose { x: number; y: number; z?: number; rotationDeg?: number }
export interface FurnitureParams { width?: number | null; depth?: number | null; height?: number | null; materialId?: string | null }
export interface FurnitureInstance { id: string; itemId: string; pose: Required<Pose>; params: FurnitureParams; locked: boolean }
export interface LightFixture { id: string; itemId: string; pose: Required<Pose>; lumens: number; kelvin: number }
export interface SurfaceTarget { surface: 'wall' | 'floor' | 'ceiling'; wallId?: string | null; side?: Side | null; slabId?: string | null }
export interface RoomDesign {
  furniture: FurnitureInstance[]
  lights: LightFixture[]
  surfaces: { target: SurfaceTarget; materialId: string }[]
}
export interface Budget { limit: number; currency: 'EUR' }
export interface Variant {
  id: string
  name: string
  buildingId: string
  buildingRevisionId: string
  revision: number
  budget: Budget | null
  rooms: Record<string, RoomDesign>
}

export type Anchor =
  | { at: 'wall'; wallId?: string; side?: Side; align?: 'left' | 'center' | 'right' | 'corner' }
  | { at: 'center' }
  | { at: 'beside'; target: string; side: 'left' | 'right' | 'front' | 'behind'; gap?: number; shiftPercent?: number; facing?: boolean; tuck?: boolean }
  | { at: 'on'; target: string }
type Placing = { pose: Pose } | { anchor: Anchor }
export type InteriorOp =
  | ({ type: 'AddFurniture'; id: string; spaceId: string; itemId: string; params?: FurnitureParams } & Placing)
  | ({ type: 'MoveFurniture'; id: string; spaceId?: string } & Placing)
  | ({ type: 'AddLight'; id: string; spaceId: string; itemId: string; lumens?: number; kelvin?: number } & Placing)
  | { type: 'RemoveFurniture' | 'RemoveLight'; id: string }
  | { type: 'RotateFurniture'; id: string; rotationDeg: number }
  | { type: 'SetFurnitureParams'; id: string; params: FurnitureParams }
  | { type: 'LockFurniture'; id: string; locked: boolean }
  | { type: 'SetSurface'; spaceId: string; target: SurfaceTarget; materialId: string }
  | { type: 'ClearSurface'; spaceId: string; target: SurfaceTarget }
  | { type: 'SetLight'; id: string; lumens?: number; kelvin?: number }
  | { type: 'SetBudget'; budget: Budget | null }
  | { type: 'RebaseVariant'; buildingRevisionId: string }

export interface Violation {
  severity: 'hard' | 'soft'
  code: string
  spaceId: string | null
  instanceIds: string[]
  elementIds: string[]
  message: string
}
export interface BudgetReport {
  status: 'none' | 'ok' | 'tight' | 'over' | 'locked'
  limit: number | null
  low: number | null
  high: number | null
  priceAsOf: string
}
export interface Report {
  valid: boolean
  stale: boolean
  hard: Violation[]
  soft: Violation[]
  orphans: { kind: string; spaceId: string; instanceId: string | null; reference: string }[]
  budget: BudgetReport
  notes: string[]
}
export interface ObjectBox {
  x: number; y: number; z: number; width: number; depth: number; height: number
  rotation_deg: number
  color: [number, number, number]
  shape: string
}
export interface ResolvedInstance { id: string; spaceId: string; levelId: string; itemId: string; materialId: string; valid: boolean }
export interface ResolvedSurface { spaceId: string; surface: 'wall' | 'floor' | 'ceiling'; wallId: string | null; side: Side | null; materialId: string; color: [number, number, number] }
export interface ResolvedLight { id: string; spaceId: string; x: number; y: number; z: number; lumens: number; kelvin: number }
export interface Resolved {
  objects: ObjectBox[]
  /** Gleiche Reihenfolge wie `objects`. */
  instances: ResolvedInstance[]
  surfaces: ResolvedSurface[]
  lights: ResolvedLight[]
  omitted: string[]
}
export interface VariantState { variant: Variant; resolved: Resolved; report: Report }

interface Range { min: number; default: number; max: number }
export interface CatalogItem {
  id: string; family: string; name: string; category: string; shape: string
  mount: 'floor' | 'wall' | 'ceiling'; mountHeight: number
  width: Range; depth: Range; height: Range
  access: 'none' | 'front' | 'side'
  usages: string[]
  styles: Record<string, string>
  price: { low: number; high: number }
  light: { lumens: number; maxLumens: number; kelvin: number } | null
  /** Platte und Eckbeine in mm: Darunter passen Sitze. */
  underside: { plate: number; leg: number } | null
  /** Bis `height` passt der Sitz unter Platten, hinten steht `back` mm tief die Lehne. */
  seat: { height: number; back: number } | null
}
export interface Material { id: string; name: string; category: string; color: string; surfaces: ('wall' | 'floor' | 'ceiling' | 'furniture')[] }
export interface Catalog {
  version: string; priceAsOf: string; priceNote: string
  items: CatalogItem[]; lights: CatalogItem[]; materials: Material[]
}

export interface Wishes { text: string; style?: string; usage?: string; budget?: number; replace: boolean }
export interface DesignProposal {
  id: string
  variantId: string
  baseRevision: number
  spaceId: string
  usage: string
  style: string
  operations: InteriorOp[]
  cost: BudgetReport
  warnings: Violation[]
  notes: string[]
}
