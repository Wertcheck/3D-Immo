/** Lage der Grundriss-Vorlage je Etage. Nur Darstellung, deshalb auf diesem Gerät gespeichert. */
export interface Backdrop { asset: string; x: number; y: number; scale: number; opacity: number; visible: boolean; w: number; h: number }

const key = (levelId: string) => `immo.vorlage.${levelId}`

export function loadBackdrop(levelId: string): Backdrop | null {
  try {
    const b = JSON.parse(localStorage.getItem(key(levelId)) ?? 'null') as Backdrop | null
    return b && [b.x, b.y, b.scale, b.opacity, b.w, b.h].every(Number.isFinite) && b.scale > 0 ? b : null
  } catch {
    return null
  }
}
export function saveBackdrop(levelId: string, b: Backdrop | null) {
  try {
    if (b) localStorage.setItem(key(levelId), JSON.stringify(b))
    else localStorage.removeItem(key(levelId))
  } catch { /* Vorlage gilt dann nur bis zum Neuladen */ }
}
/** Streckt um einen festen Punkt. */
export const stretch = (b: Backdrop, k: number, at = { x: 0, y: 0 }): Backdrop =>
  ({ ...b, scale: b.scale * k, x: at.x + (b.x - at.x) * k, y: at.y + (b.y - at.y) * k })
