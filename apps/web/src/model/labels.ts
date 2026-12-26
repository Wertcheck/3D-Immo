/** Deutsche Bezeichnungen und Zahlenformate. */
import type { FixedKind, Hinge, Item, Level, Method, OpeningKind, Verification, WallKind } from './types'

export const METHOD: Record<Method, string> = {
  manual: 'Von Hand gezeichnet', user_measurement: 'Selbst gemessen', device_scan: 'Mit Gerät gescannt',
  floorplan_annotation: 'Maßangabe im Grundriss', floorplan_extraction: 'Aus Grundriss erkannt',
  photogrammetry: 'Aus Fotos berechnet', ai_estimate: 'Von KI geschätzt', default_assumption: 'Angenommener Standardwert',
}
export const VERIFICATION: Record<Verification, string> = {
  unverified: 'Ungeprüft', user_confirmed: 'Bestätigt', measured: 'Gemessen',
}
export const WALL: Record<WallKind, string> = { exterior: 'Außenwand', interior: 'Innenwand', unknown: 'Wand' }
export const OPENING: Record<OpeningKind, string> = { door: 'Tür', window: 'Fenster', passage: 'Durchgang' }
export const FIXED: Record<FixedKind, string> = {
  column: 'Stütze', shaft: 'Schacht', kitchen: 'Küchenzeile', sanitary: 'Sanitärobjekt', radiator: 'Heizkörper', other: 'Einbau',
}
export const HINGE: Record<Hinge, string> = {
  start_left: 'Seite A, öffnet nach links', start_right: 'Seite A, öffnet nach rechts',
  end_left: 'Seite B, öffnet nach links', end_right: 'Seite B, öffnet nach rechts',
}
export const USAGE: Record<string, string> = {
  living: 'Wohnen', sleeping: 'Schlafen', working: 'Arbeiten', dining: 'Essen', child: 'Kinderzimmer', bath: 'Bad',
  kitchen: 'Küche', hall: 'Flur', other: 'Sonstiges',
}
export const FIELD: Record<string, string> = {
  position: 'Lage', thickness: 'Dicke', height: 'Höhe', alignment: 'Achslage', kind: 'Art', offset: 'Abstand vom Wandanfang',
  width: 'Breite', sillHeight: 'Brüstungshöhe', hinge: 'Anschlag', name: 'Name', usage: 'Nutzung', boundary: 'Begrenzung',
  outline: 'Umriss', baseHeight: 'Unterkante', value: 'Maß', elevation: 'Höhenlage', defaultHeight: 'Raumhöhe', index: 'Geschoss',
  sill_height: 'Brüstungshöhe', base_height: 'Unterkante', default_height: 'Raumhöhe', existence: 'Vorhandensein',
}
const TYPE: Record<string, string> = {
  node: 'Ecke', wall: 'Wand', opening: 'Öffnung', space: 'Raum', slab: 'Decke', stair: 'Treppe',
  fixed_element: 'Einbau', measurement: 'Maß', material: 'Material', level: 'Etage',
}
export const typeName = (type: string) => TYPE[type] ?? 'Element'

export function itemName(item: Item | Level): string {
  switch (item.type) {
    case 'wall': return WALL[item.kind.value]
    case 'opening': return OPENING[item.kind.value]
    case 'space': return item.name.value || 'Raum'
    case 'fixed_element': return FIXED[item.kind.value]
    case 'level': return levelName(item)
    default: return typeName(item.type)
  }
}

const listed = (parts: string[]) => (parts.length > 1 ? `${parts.slice(0, -1).join(', ')} und ${parts.at(-1)}` : parts[0] ?? '')
/** "2 × Tür und Bad" */
export const namesOf = (items: Item[]) => listed([...Map.groupBy(items, itemName)].map(([name, all]) => (all.length > 1 ? `${all.length} × ${name}` : name)))

const MANY: Record<string, string> = { wall: 'Wände', opening: 'Öffnungen', space: 'Räume', level: 'Etagen', node: 'Ecken', stair: 'Treppen', fixed_element: 'Einbauten', measurement: 'Maße' }
/** "2 Widersprüche und 1 Hinweis" */
export const openText = (conflicts: number, hints: number) => listed([
  ...(conflicts ? [`${conflicts} ${conflicts === 1 ? 'Widerspruch' : 'Widersprüche'}`] : []), ...(hints ? [`${hints} ${hints === 1 ? 'Hinweis' : 'Hinweise'}`] : [])])
/** "3 Wände und 1 Einbau" */
export const amounts = (list: { elementType: string }[]) =>
  listed([...Map.groupBy(list, (d) => d.elementType)].map(([type, all]) => `${all.length} ${all.length === 1 ? typeName(type) : MANY[type] ?? 'Elemente'}`))
/** Satzteil zu Löschvermerken ohne Abgleich: "ob 3 Wände, die früher gelöscht wurden, hier wieder dabei sind". */
export function uncheckedText(list: { elementType: string }[]): string {
  const one = list.length === 1
  return `ob ${amounts(list)}, die früher gelöscht ${one ? 'wurde' : 'wurden'}, hier wieder dabei ${one ? 'ist' : 'sind'}, vielleicht als anderes Bauteil`
}

/** Zusatz zu einer Löschmeldung, wenn dabei Freigabelinks endeten. */
export const endedText = (count: number) => (count ? `. ${count === 1 ? 'Ein Freigabelink wurde' : `${count} Freigabelinks wurden`} beendet` : '')

export const levelName = (level: Level) => {
  const i = level.index.value
  return i === 0 ? 'Erdgeschoss' : i > 0 ? `${i}. Obergeschoss` : i === -1 ? 'Untergeschoss' : `${-i}. Untergeschoss`
}
export const levelShort = (level: Level) => {
  const i = level.index.value
  return i === 0 ? 'EG' : i > 0 ? `${i}. OG` : i === -1 ? 'UG' : `${-i}. UG`
}

const number = (digits: number) => new Intl.NumberFormat('de-DE', { minimumFractionDigits: digits, maximumFractionDigits: digits })
const [two, one, whole] = [number(2), number(1), number(0)]
export const metres = (mm: number) => `${two.format(mm / 1000)} m`
export const centimetres = (mm: number) => `${new Intl.NumberFormat('de-DE', { maximumFractionDigits: 1 }).format(mm / 10)} cm`
export const squareMetres = (mm2: number) => `${one.format(mm2 / 1e6)} m²`
export const euro = (v: number) => `${whole.format(v)} €`
export const dateTime = (iso: string) => new Date(iso).toLocaleString('de-DE', { dateStyle: 'medium', timeStyle: 'short' })
export const date = (iso: string) => new Date(iso).toLocaleDateString('de-DE', { dateStyle: 'medium' })

/** Liest ganze Euro: "1500", "1.500 €", "1500,00". Null: keine eindeutige Angabe, etwa "1500.50". */
export function parseEuro(text: string): number | null {
  const match = /^(\d{1,3}(?:\.\d{3})+|\d{1,3}(?:\s\d{3})+|\d+)(?:,0{1,2})?\s*€?$/.exec(text.trim())
  const value = match ? Number(match[1]!.replace(/[.\s]/g, '')) : 0
  return value > 0 && value <= 10_000_000 ? value : null
}

/** Liest "4,20", "4.2 m", "420 cm" oder "4200 mm"; ohne Einheit gilt `unit`. Ergebnis in ganzen mm. */
export function parseLength(text: string, unit: 'm' | 'cm' = 'm'): number | null {
  const match = /^\s*(-?\d+(?:[.,]\d+)?)\s*(mm|cm|m)?\s*$/i.exec(text)
  if (!match) return null
  const factor = { mm: 1, cm: 10, m: 1000 }[(match[2]?.toLowerCase() ?? unit) as 'mm' | 'cm' | 'm']
  return Math.round(Number(match[1]!.replace(',', '.')) * factor)
}
