/** Einfache, erkennbare Körper je `shape` des Katalogs. Mitte der Grundfläche im Ursprung, Vorderseite nach -y. */
import type { CatalogItem } from '../api/interior'
import { Builder, rgb, shade, type MeshData, type Rgb } from './mesh'

const [white, dark, steel, pot, leaf, glow, glassTone, mattress] =
  ['#f6f5f2', '#26292b', '#b9bdc0', '#a8765a', '#5b8650', '#fff1cf', '#cfe6ec', '#f1eee8'].map(rgb) as [Rgb, Rgb, Rgb, Rgb, Rgb, Rgb, Rgb, Rgb]
const books = ['#8c4a3c', '#c9a45c', '#4e6a7a', '#6f7f5a', '#d8cfc0', '#3f4750'].map(rgb)

/** Maße aus dem Katalog: Platte und Beine eines Tischs, Sitzhöhe und Tiefe der Lehne. */
export type Form = Pick<CatalogItem, 'underside' | 'seat'>
type Draw = (b: Builder, w: number, d: number, h: number, c: Rgb, glass: Builder, form?: Form) => void

const legs = (b: Builder, w: number, d: number, z: number, t: number, c: Rgb) => {
  for (const x of [-w / 2, w / 2 - t]) for (const y of [-d / 2, d / 2 - t]) b.box(x, y, 0, x + t, y + t, z, c)
}

const sofa: Draw = (b, w, d, h, c) => {
  const [x, y, arm, back, seat] = [w / 2, d / 2, Math.min(180, w * 0.14), Math.min(220, d * 0.26), h * 0.48]
  legs(b, w - 80, d - 80, 90, 45, dark)
  b.box(-x, -y, 80, x, y, seat - 110, shade(c, 0.85))
  b.box(-x, y - back, seat - 110, x, y, h, c)
  b.box(-x, -y, seat - 110, -x + arm, y - back, h * 0.72, shade(c, 0.93))
  b.box(x - arm, -y, seat - 110, x, y - back, h * 0.72, shade(c, 0.93))
  const [inner, n] = [w - 2 * arm, Math.max(1, Math.round((w - 2 * arm) / 750))]
  for (let i = 0; i < n; i++) {
    const [p, q] = [-inner / 2 + (inner * i) / n + 6, -inner / 2 + (inner * (i + 1)) / n - 6]
    b.box(p, -y, seat - 110, q, y - back, seat, shade(c, 1.08))
    b.box(p + 20, y - back - 110, seat, q - 20, y - back, h * 0.94, shade(c, 1.14))
  }
}
const cabinet: Draw = (b, w, d, h, c) => {
  const [x, y, plinth] = [w / 2, d / 2, Math.min(80, h * 0.12)]
  b.box(-x + 20, -y + 50, 0, x - 20, y - 10, plinth, shade(c, 0.5))
  b.box(-x, -y + 20, plinth, x, y, h, shade(c, 0.92))
  const n = Math.max(1, Math.round(w / 520))
  const rows = h >= 620 && h < 1000 && w / n < 700 ? 3 : 1
  for (let i = 0; i < n; i++)
    for (let j = 0; j < rows; j++) {
      const [p, q] = [-x + (w * i) / n + 6, -x + (w * (i + 1)) / n - 6]
      const [s, t] = [plinth + ((h - plinth - 25) * j) / rows + 5, plinth + ((h - plinth - 25) * (j + 1)) / rows - 5]
      b.box(p, -y + 4, s, q, -y + 20, t, c)
      const grip = Math.min(90, (q - p) / 3)
      if (rows > 1) b.box((p + q) / 2 - grip, -y - 8, t - 40, (p + q) / 2 + grip, -y + 4, t - 28, steel)
      else b.box(i % 2 ? p + 25 : q - 37, -y - 8, (s + t) / 2 - grip, i % 2 ? p + 37 : q - 25, -y + 4, (s + t) / 2 + grip, steel)
    }
}
/** Platte mit vier Beinen in den Ecken, dazwischen ist Platz für Stühle. */
const table = (plate: number, leg: number): Draw => (b, w, d, h, c, _, form) => {
  const [p, t] = [form?.underside?.plate ?? plate, form?.underside?.leg ?? Math.min(leg, w * 0.12)]
  b.box(-w / 2, -d / 2, h - p, w / 2, d / 2, h, c)
  legs(b, w, d, h - p, t, shade(c, 0.8))
}
const chair: Draw = (b, w, d, h, c, _, form) => {
  // Bis `top` samt Armlehnen; die Lehne bleibt in den hinteren `back` mm
  const top = form?.seat?.height ?? h * 0.54
  const [z, back] = [Math.min(470, top), Math.min(40, form?.seat?.back || 40)]
  const y = d / 2 - back
  legs(b, w, d, z - 40, 36, shade(c, 0.75))
  b.box(-w / 2, -d / 2, z - 40, w / 2, d / 2, z, c)
  for (const x of [-w / 2, w / 2 - 36]) {
    b.box(x, y, z, x + 36, d / 2, h, shade(c, 0.8))
    if (top < z + 100) continue
    b.box(x, -d / 4, z, x + 36, -d / 4 + 36, top - 30, shade(c, 0.8))
    b.box(x, -d / 4, top - 30, x + 36, y, top, shade(c, 0.8))
  }
  b.box(-w / 2 + 36, y + 4, h - (h - z) * 0.55, w / 2 - 36, d / 2 - 4, h, c)
}

const SHAPES: Record<string, Draw> = {
  sofa, armchair: sofa, cabinet, table: table(38, 65), desk: table(40, 60), chair,
  stool: (b, w, d, h, c) => {
    b.round(0, 0, h - 70, h, Math.min(w, d) / 2, c)
    legs(b, w * 0.66, d * 0.66, h - 70, 32, shade(c, 0.7))
  },
  bench: (b, w, d, h, c) => {
    b.box(-w / 2, -d / 2, h - 50, w / 2, d / 2, h, c)
    for (const s of [-1, 1]) b.box(s * (w / 2 - 110) - 30, -d / 2 + 20, 0, s * (w / 2 - 110) + 30, d / 2 - 20, h - 50, shade(c, 0.8))
  },
  bed: (b, w, d, h, c) => {
    const [x, y] = [w / 2, d / 2]
    legs(b, w - 60, d - 60, 110, 60, dark)
    b.box(-x, -y, 100, x, y - 60, 290, shade(c, 0.9))
    b.box(-x, y - 60, 60, x, y, h, c)
    b.box(-x + 40, -y + 40, 290, x - 40, y - 60, 480, mattress)
    b.box(-x + 25, -y + 25, 330, x - 25, y - 60 - d * 0.32, 510, shade(c, 1.12))
    const n = w > 1250 ? 2 : 1
    for (let i = 0; i < n; i++) {
      const m = n === 1 ? 0 : (i ? 1 : -1) * w * 0.235
      b.box(m - Math.min(330, w * 0.36), y - 480, 480, m + Math.min(330, w * 0.36), y - 90, 590, white)
    }
  },
  shelf: (b, w, d, h, c) => {
    const [x, y, t] = [w / 2, d / 2, 28]
    if (h < 400) {
      // Wandregal oder Garderobe
      b.box(-x, -y, h - 60, x, y, h - 30, c)
      for (let i = 0; i < Math.round(w / 160); i++) b.box(-x + 60 + i * 160, y - 60, h - 150, -x + 74 + i * 160, y - 40, h - 60, steel)
      return
    }
    b.box(-x, -y, 0, -x + t, y, h, c)
    b.box(x - t, -y, 0, x, y, h, c)
    b.box(-x + t, y - 12, 0, x - t, y, h, shade(c, 0.7))
    const n = Math.max(2, Math.round(h / 360))
    for (let i = 0; i <= n; i++) {
      const z = Math.min(h - t, (h * i) / n)
      b.box(-x + t, -y, z, x - t, y - 12, z + t, c)
      if (i === n) break
      let u = -x + t + 15 + ((i * 97) % 90)
      for (let k = 0; u < x - 160 - ((i * 61) % 200); k++) {
        const wide = 34 + ((i * 7 + k * 13) % 26)
        b.box(u, -y + 50, z + t, u + wide - 3, y - 20, z + t + (h / n) * (0.52 + ((k * 5 + i) % 4) * 0.08), books[(k * 3 + i) % books.length]!)
        u += wide
      }
    }
  },
  tv: (b, w, d, h, c) => {
    b.box(-w / 2, -d / 2, 0, w / 2, d / 2, h, dark)
    b.box(-w / 2 + 14, -d / 2 - 3, 18, w / 2 - 14, -d / 2, h - 14, shade(c, 1.6))
  },
  lamp: (b, w, d, h, c) => {
    const r = Math.min(w, d) / 2
    if (h < 200 && w > 5 * d) {
      b.box(-w / 2, -d / 2, h - 40, w / 2, d / 2, h, c)
      for (let i = 0; i < 4; i++) b.round(-w / 2 + (w * (i + 0.5)) / 4, 0, 0, h - 40, d * 0.45, i % 2 ? glow : c, d * 0.35)
    } else if (h < 200) b.round(0, 0, 0, h, r * 0.9, glow, r)
    else if (h >= 700 && h <= 900) {
      b.round(0, 0, 260, h, 8, dark, 8, 8, 6)
      if (w > 2 * d) b.box(-w / 2, -d / 4, 180, w / 2, d / 4, 260, glow)
      else b.round(0, 0, 0, 260, r, glow, r * 0.45)
    } else {
      const tall = h > 900
      b.round(0, 0, 0, 20, r * 0.75, c)
      b.round(0, 0, 20, h * 0.8, tall ? 14 : 10, c, undefined, undefined, 8)
      b.round(0, 0, h - Math.min(320, h * 0.42), h, r, glow, r * 0.7)
    }
  },
  rug: (b, w, d, h, c) => {
    b.box(-w / 2, -d / 2, 0, w / 2, d / 2, h - 2, shade(c, 0.72))
    b.box(-w / 2 + 70, -d / 2 + 70, 0, w / 2 - 70, d / 2 - 70, h, c)
  },
  plant: (b, w, d, h) => {
    const r = Math.min(w, d) / 2
    const top = Math.min(380, h * 0.3)
    b.round(0, 0, 0, top, r * 0.5, pot, r * 0.62)
    b.round(0, 0, top, h * 0.55, 16, rgb('#6b4f36'), 10, undefined, 6)
    for (let i = 0; i < 7; i++) {
      const [a, k] = [i * 2.4, i / 7]
      const z = top + (h - top) * (0.12 + k * 0.5)
      const [x, y, size] = [Math.cos(a) * r * 0.42 * (1 - k * 0.5), Math.sin(a) * r * 0.42 * (1 - k * 0.5), r * (0.56 - k * 0.12)]
      const tall = (h - top) * 0.36
      b.round(x, y, z - tall * 0.25, z, size * 0.35, shade(leaf, 0.85), size, undefined, 8)
      b.round(x, y, z, Math.min(h, z + tall), size, shade(leaf, 0.95 + k * 0.4), size * 0.12, undefined, 8)
    }
  },
  mirror: (b, w, d, h) => {
    b.box(-w / 2, -d / 2, 0, w / 2, d / 2, h, steel)
    b.box(-w / 2 + 18, -d / 2 - 3, 18, w / 2 - 18, -d / 2, h - 18, glassTone)
  },
  picture: (b, w, d, h, c) => {
    b.box(-w / 2, -d / 2, 0, w / 2, d / 2, h, dark)
    b.box(-w / 2 + 20, -d / 2 - 2, 20, w / 2 - 20, -d / 2, h - 20, white)
    b.box(-w * 0.32, -d / 2 - 4, h * 0.2, w * 0.32, -d / 2 - 2, h * 0.8, c)
    b.box(-w * 0.32, -d / 2 - 6, h * 0.2, w * 0.1, -d / 2 - 4, h * 0.48, shade(c, 0.6))
  },
  box: (b, w, d, h, c) => {
    b.box(-w / 2, -d / 2, 0, w / 2, d / 2, h - 40, c)
    b.box(-w / 2, -d / 2, h - 34, w / 2, d / 2, h, shade(c, 0.82))
  },
  sink: (b, w, d, h, c) => {
    const [x, y] = [w / 2, d / 2]
    const [bx, by] = [Math.min(x - 60, 300), Math.min(y - 70, 210)]
    b.box(-x + 15, -y + 30, 60, x - 15, y, h - 130, shade(c, 0.9))
    b.box(-x, -y, h - 130, x, y, h - 110, white)
    // Rand um das Becken
    b.box(-x, -y, h - 110, x, -by, h, white)
    b.box(-x, by, h - 110, x, y, h, white)
    b.box(-x, -by, h - 110, -bx, by, h, white)
    b.box(bx, -by, h - 110, x, by, h, white)
    b.box(-bx, -by, h - 109, bx, by, h - 95, shade(white, 0.75))
    b.box(-14, by + 15, h, 14, by + 43, h + 150, steel)
    b.box(-10, by - 110, h + 135, 10, by + 43, h + 150, steel)
  },
  toilet: (b, w, d, h) => {
    b.box(-w / 2, d / 2 - 180, 0, w / 2, d / 2, h, white)
    b.round(0, -d * 0.14, 0, 380, w * 0.34, white, w * 0.48, d * 0.26)
    b.round(0, -d * 0.14, 380, 415, w * 0.48, shade(white, 0.86), w * 0.46, d * 0.36)
  },
  tub: (b, w, d, h) => {
    const [x, y, t] = [w / 2, d / 2, 75]
    b.box(-x, -y, 0, x, -y + t, h, white)
    b.box(-x, y - t, 0, x, y, h, white)
    b.box(-x, -y + t, 0, -x + t, y - t, h, white)
    b.box(x - t, -y + t, 0, x, y - t, h, white)
    b.box(-x + t, -y + t, 0, x - t, y - t, 140, shade(white, 0.8))
    b.box(-x + 30, -60, h, -x + 55, 60, h + 110, steel)
  },
  shower: (b, w, d, h, _c, glass) => {
    const [x, y] = [w / 2, d / 2]
    b.box(-x, -y, 0, x, y, 45, white)
    b.box(x - 60, y - 40, 900, x - 40, y - 20, h, steel)
    b.box(x - 260, y - 240, h - 30, x - 40, y - 20, h - 15, steel)
    for (const px of [-x, x - 18]) b.box(px, -y, 45, px + 18, -y + 18, h, steel)
    b.box(-x, -y, h - 18, x, -y + 18, h, steel)
    glass.box(-x + 18, -y + 5, 45, x - 18, -y + 13, h - 18, glassTone)
  },
  stove: (b, w, d, h, c) => {
    const [x, y] = [w / 2, d / 2]
    b.box(-x, -y + 20, 0, x, y, h - 12, c)
    b.box(-x, -y + 20, h - 12, x, y, h, dark)
    for (const px of [-w * 0.23, w * 0.23]) for (const [py, r] of [[-d * 0.18, 85], [d * 0.2, 105]] as const) b.round(px, py, h, h + 3, r, rgb('#55595c'))
    b.box(-x + 50, -y + 12, 160, x - 50, -y + 20, h - 250, dark)
    b.box(-x + 60, -y - 14, h - 220, x - 60, -y, h - 204, steel)
    for (let i = 0; i < 5; i++) b.box(-w * 0.34 + i * w * 0.17 - 16, -y, h - 130, -w * 0.34 + i * w * 0.17 + 16, -y + 20, h - 98, dark)
  },
  fridge: (b, w, d, h, c) => {
    const [x, y, split] = [w / 2, d / 2, h > 1200 ? h * 0.36 : h * 0.12]
    b.box(-x, -y + 40, 30, x, y, h, shade(c, 0.85))
    b.box(-x, -y, 40, x, -y + 36, split - 5, c)
    b.box(-x, -y, split + 5, x, -y + 36, h, c)
    b.box(-x + 40, -y - 26, split + 60, -x + 60, -y, split + 60 + h * 0.2, dark)
    if (h > 1200) b.box(-x + 40, -y - 26, split - 60 - h * 0.12, -x + 60, -y, split - 60, dark)
  },
  washer: (b, w, d, h, c) => {
    b.box(-w / 2, -d / 2 + 10, 0, w / 2, d / 2, h, c)
    b.box(-w / 2, -d / 2 + 2, h - 120, w / 2, -d / 2 + 10, h, shade(c, 0.85))
    // Bullauge in der Vorderfläche
    const disc = (r: number, y: number, tone: Rgb) => {
      for (let i = 0; i < 16; i++) {
        const [p, q] = [(i / 16) * Math.PI * 2, ((i + 1) / 16) * Math.PI * 2]
        b.tri([0, y, h * 0.45], [Math.cos(p) * r, y, h * 0.45 + Math.sin(p) * r], [Math.cos(q) * r, y, h * 0.45 + Math.sin(q) * r], tone)
      }
    }
    disc(w * 0.33, -d / 2 + 6, steel)
    disc(w * 0.26, -d / 2 + 3, dark)
  },
  hood: (b, w, d, h, c) => {
    b.box(-w / 2, -d / 2, 0, w / 2, d / 2, 70, c)
    b.box(-w * 0.2, d * 0.02, 70, w * 0.2, d / 2, h, shade(c, 0.92))
  },
}

const cache = new Map<string, { solid: MeshData; glass: MeshData | null }>()

/** Körper mit Zwischenspeicher; unbekannte Formen werden zum Quader. */
export function furnitureMesh(shape: string, w: number, d: number, h: number, color: string, form?: Form) {
  const key = [shape, w, d, h, color, form?.underside?.plate, form?.underside?.leg, form?.seat?.height, form?.seat?.back].join()
  let mesh = cache.get(key)
  if (!mesh) {
    const [solid, glass] = [new Builder(), new Builder()]
    ;(SHAPES[shape] ?? SHAPES.box!)(solid, w, d, h, rgb(color), glass, form)
    mesh = { solid: solid.data(), glass: glass.empty ? null : glass.data() }
    if (cache.size > 500) cache.clear()
    cache.set(key, mesh)
  }
  return mesh
}
export const KNOWN_SHAPES = Object.keys(SHAPES)
