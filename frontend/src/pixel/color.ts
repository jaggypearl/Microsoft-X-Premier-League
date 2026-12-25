import type { Kit } from './kit'

/** A kit's main colour for bars and markers, or its next one if that would vanish on the dark panels. */
export function kitColor(kit: Kit): string {
  const light = (hex: string) => 0.3 * parseInt(hex.slice(1, 3), 16) + 0.59 * parseInt(hex.slice(3, 5), 16) + 0.11 * parseInt(hex.slice(5, 7), 16)
  return [kit.body, kit.second, kit.trim, kit.number].find(color => color && light(color) > 55) ?? '#f4f1e4'
}

/** Blends two #rrggbb colours; share 0 gives a, 1 gives b. */
export function mix(a: string, b: string, share: number): string {
  const channel = (hex: string, i: number) => parseInt(hex.slice(i, i + 2), 16)
  return '#' + [1, 3, 5].map(i => Math.round(channel(a, i) * (1 - share) + channel(b, i) * share).toString(16).padStart(2, '0')).join('')
}
