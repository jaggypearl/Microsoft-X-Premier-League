// A kit is a few colours and one shirt pattern, drawn pixel by pixel at any size.

import { hash } from '../match/choreography'

export type Pattern =
  | 'plain' | 'stripes' | 'pinstripes' | 'broadStripes' | 'yoke' | 'sash' | 'chevrons' | 'zigzag' | 'shards' | 'blocks' | 'bands'
  | 'flecks' | 'waves' | 'streaks' | 'bolts' | 'sides' | 'centreStripe' | 'checks' | 'hoops' | 'argyle' | 'pinhoops'

export interface Kit {
  id: string
  name: string
  body: string
  sleeves?: string           // same as body if left out
  second?: string            // the pattern's colour
  third?: string
  pattern?: Pattern
  trim: string               // collar, cuffs, shoulder detail
  shorts: string
  socks: string
  number: string
  plate?: string             // behind the number on busy shirts
  note?: string              // shown when a colour could not be confirmed
}

const mod = (a: number, b: number) => ((a % b) + b) % b

/** Colour of the shirt at x, y on a shirt w wide and h high. */
export function shirtPixel(kit: Kit, x: number, y: number, w: number, h: number): string {
  const { body, second = body, third = second } = kit
  const big = w > 12
  const middle = (w - 1) / 2
  const edge = Math.min(x, w - 1 - x)
  switch (kit.pattern) {
    case 'stripes': return mod(Math.floor((x + (big ? 1 : 0)) / (big ? 3 : 2)), 2) ? body : second
    case 'broadStripes': {
      const n = Math.floor((x / w) * 5)
      return n % 2 ? body : second
    }
    case 'centreStripe': return Math.abs(x - middle) < w * 0.16 ? second : Math.abs(x - middle) > w * 0.36 && Math.abs(x - middle) < w * 0.46 ? second : body
    case 'pinstripes': return mod(x, big ? 4 : 3) === 1 ? second : body
    case 'yoke': return y < h * 0.2 ? second : body
    case 'hoops': return mod(Math.floor(y / (big ? 3 : 2)), 2) ? second : body
    case 'sash': {
      const d = x / w + y / h - 1
      return Math.abs(d) < 0.09 ? second : d > 0 && d < 0.27 ? third : body
    }
    case 'chevrons': return mod(y + Math.floor(Math.abs(x - middle)), big ? 6 : 4) === 0 ? second : body
    case 'zigzag': return mod(y + (mod(x, 6) < 3 ? mod(x, 6) : 6 - mod(x, 6)), big ? 5 : 4) === 0 ? second : body
    case 'shards': return mod(x + y * 2, big ? 9 : 6) < mod(Math.floor(y / 3) * 2 + 2, 5) ? second : mod(x - y, 7) === 0 ? third : body
    case 'blocks': return mod(Math.floor((x + (mod(Math.floor(y / (big ? 4 : 2)), 2) ? 2 : 0)) / (big ? 4 : 2)), 2) === mod(Math.floor(y / (big ? 4 : 2)), 2) ? second : body
    case 'bands': return mod(Math.floor(y / (big ? 4 : 2)), 2) && (x + y) % 2 === 0 ? second : mod(y, big ? 8 : 4) === 0 ? third : body
    case 'flecks': return hash(x * 7 + y * 31) > 0.82 ? second : body
    case 'waves': return mod(Math.round(y + Math.sin(x * 0.7) * 1.6), big ? 5 : 3) === 0 ? second : body
    case 'streaks': return y > h * 0.25 && mod(x + y, 4) === 0 ? (hash(x + y * 13) > 0.5 ? second : third) : body
    case 'bolts': return mod(Math.floor((x + mod(Math.floor(y / 2), 2) * 2) / (big ? 3 : 2)), 2) ? second : body
    case 'sides': return edge < (big ? 2 : 1) && y > h * 0.4 ? second : body
    case 'checks': return (Math.floor(x / 2) + Math.floor(y / 2)) % 2 ? second : body
    case 'argyle': return mod(x + y, big ? 8 : 5) === 0 || mod(x - y, big ? 8 : 5) === 0 ? second : body
    case 'pinhoops': return mod(y, big ? 4 : 3) !== 1 ? body : mod(Math.floor(y / (big ? 4 : 3)), 2) ? second : third
    default: return body
  }
}

const rgb = (hex: string) => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16))

/** Average colour of what you see from a distance: mostly the shirt, partly the shorts. */
function look(kit: Kit): number[] {
  const sum = [0, 0, 0]
  let weight = 0
  const add = (hex: string, w: number) => { rgb(hex).forEach((c, i) => (sum[i] += c * w)); weight += w }
  for (let y = 0; y < 9; y++) for (let x = 0; x < 9; x++) add(shirtPixel(kit, x, y, 9, 9), 1)
  add(kit.sleeves ?? kit.body, 18)
  add(kit.shorts, 22)
  return sum.map(c => c / weight)
}

/** How different two kits look, 0 (same) to about 440. */
export function difference(a: Kit, b: Kit): number {
  const [p, q] = [look(a), look(b)]
  return Math.hypot(...p.map((c, i) => c - q[i]))
}
export const CLASH = 95
export const clashes = (a: Kit, b: Kit) => difference(a, b) < CLASH
