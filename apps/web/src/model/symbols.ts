/** Linien für das Symbol im Plan, in mm um die Mitte, Vorderseite nach -y. */
export function planSymbol(shape: string, w: number, d: number): string {
  const [x, y] = [w / 2, d / 2]
  const rect = (x0: number, y0: number, x1: number, y1: number) => `M${x0} ${y0}H${x1}V${y1}H${x0}Z`
  const oval = (cx: number, cy: number, rx: number, ry: number) =>
    `M${cx - rx} ${cy}a${rx} ${ry} 0 1 0 ${2 * rx} 0a${rx} ${ry} 0 1 0 ${-2 * rx} 0Z`
  switch (shape) {
    case 'sofa': case 'armchair': {
      const [arm, back] = [Math.min(180, w * 0.14), Math.min(220, d * 0.26)]
      const n = Math.max(1, Math.round((w - 2 * arm) / 750))
      const cuts = Array.from({ length: n - 1 }, (_, i) => `M${-x + arm + ((w - 2 * arm) * (i + 1)) / n} ${-y}V${y - back}`)
      return rect(-x + arm, -y, x - arm, y - back) + cuts.join('')
    }
    case 'bed': {
      const n = w > 1250 ? 2 : 1
      const pillows = Array.from({ length: n }, (_, i) => {
        const m = n === 1 ? 0 : (i ? 1 : -1) * w * 0.235
        return rect(m - Math.min(330, w * 0.36), y - 450, m + Math.min(330, w * 0.36), y - 90)
      })
      return pillows.join('') + `M${-x} ${y - 560}H${x}`
    }
    case 'chair': return `M${-x} ${y - 70}H${x}`
    case 'stool': case 'lamp': case 'plant': return oval(0, 0, x * 0.72, y * 0.72)
    case 'shelf': case 'cabinet': case 'fridge': case 'box': return `M${-x} ${-y + 45}H${x}`
    case 'sink': return oval(0, 0, Math.min(x - 60, 300), Math.max(40, y - 70))
    case 'toilet': return `M${-x} ${y - 180}H${x}` + oval(0, -d * 0.14, w * 0.44, d * 0.3)
    case 'tub': return rect(-x + 75, -y + 75, x - 75, y - 75)
    case 'shower': return `M${-x} ${-y}L${x} ${y}M${-x} ${y}L${x} ${-y}`
    case 'stove': return [[-1, -1], [1, -1], [-1, 1], [1, 1]].map(([p, q]) => oval(p! * w * 0.23, q! * d * 0.2, 80, 80)).join('')
    case 'washer': return oval(0, 0, x * 0.6, y * 0.6)
    case 'rug': return rect(-x + 70, -y + 70, x - 70, y - 70)
    default: return ''
  }
}
