import type { Item, Level, Meta } from './types'

export interface Attribute { field: string; meta: Meta; value?: unknown }

/** Alle Angaben eines Elements mit eigener Herkunft. */
export const attributesOf = (item: Item | Level): Attribute[] =>
  Object.entries(item).flatMap(([field, v]) =>
    v && typeof v === 'object' && 'verification' in v ? [{ field, meta: v as Meta, ...('value' in v ? { value: v.value } : {}) }] : [])

/** Die Werte der Erkennung sind nicht kalibriert: nur diese beiden Wörter, nie eine Zahl. */
export const standing = (meta: Meta) => (meta.verification === 'unverified' ? 'prüfen' : 'ok')

export const unverified = (item: Item | Level) =>
  attributesOf(item).filter((a) => a.field !== 'existence' && a.meta.verification === 'unverified')
