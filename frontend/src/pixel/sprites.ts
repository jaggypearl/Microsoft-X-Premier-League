// Players as pixels. All players share one build, face and hair: these are kit models, not likenesses of real people.

import { EMBLEMS, INK } from '../data/emblems'
import { drawText, textWidth } from './font'
import { shirtPixel, type Kit } from './kit'

const OUTLINE = '#14162a'
const SKIN = '#c98d5f'
const SHADE = '#a86f46'
const HAIR = '#3a2a24'

function canvas(w: number, h: number): [HTMLCanvasElement, CanvasRenderingContext2D] {
  const c = document.createElement('canvas')
  c.width = w
  c.height = h
  return [c, c.getContext('2d', { willReadFrequently: true })!]
}

/** Puts a one-pixel dark line around everything drawn so far, so players stand out on grass. */
function outline(c: HTMLCanvasElement, ctx: CanvasRenderingContext2D) {
  const { width, height } = c
  const { data } = ctx.getImageData(0, 0, width, height)
  const solid = (x: number, y: number) => x >= 0 && y >= 0 && x < width && y < height && data[(y * width + x) * 4 + 3] > 0
  ctx.fillStyle = OUTLINE
  for (let y = 0; y < height; y++)
    for (let x = 0; x < width; x++)
      if (!solid(x, y) && (solid(x - 1, y) || solid(x + 1, y) || solid(x, y - 1) || solid(x, y + 1))) ctx.fillRect(x, y, 1, 1)
}

export type Pose = 0 | 1 | 2 | 3   // standing, two running steps, arms up
export const PLAYER_W = 15
export const PLAYER_H = 24

const cache = new WeakMap<Kit, Map<string, HTMLCanvasElement>>()

/** The match-size player, always with a readable number on the shirt. */
export function playerSprite(kit: Kit, number: number | null, pose: Pose, left: boolean, keeper: boolean): HTMLCanvasElement {
  let sprites = cache.get(kit)
  if (!sprites) cache.set(kit, (sprites = new Map()))
  const key = `${number}/${pose}/${left}/${keeper}`
  const known = sprites.get(key)
  if (known) return known

  const [c, ctx] = canvas(PLAYER_W, PLAYER_H)
  const px = (x: number, y: number, w: number, h: number, color: string) => { ctx.fillStyle = color; ctx.fillRect(x, y, w, h) }
  const sleeve = kit.sleeves ?? kit.body
  const hand = keeper ? '#f4f1e4' : SKIN
  // head
  px(5, 1, 5, 6, SKIN)
  px(5, 1, 5, 2, HAIR)
  px(left ? 9 : 5, 3, 1, 2, HAIR)
  px(left ? 5 : 7, 4, 1, 1, OUTLINE)
  px(left ? 7 : 9, 4, 1, 1, OUTLINE)
  // arms
  if (pose === 3) for (const x of [1, 12]) { px(x, 4, 2, 4, sleeve); px(x, 1, 2, 3, hand) }
  else {
    const swing = pose === 1 ? 1 : pose === 2 ? -1 : 0
    px(1, 8 + swing, 2, 4, sleeve); px(1, 12 + swing, 2, 3, hand)
    px(12, 8 - swing, 2, 4, sleeve); px(12, 12 - swing, 2, 3, hand)
  }
  // shirt
  for (let y = 0; y < 9; y++) for (let x = 0; x < 9; x++) px(3 + x, 7 + y, 1, 1, shirtPixel(kit, x, y, 9, 9))
  px(6, 7, 3, 1, kit.trim)
  if (number !== null) {
    const width = textWidth(String(number))
    if (kit.plate) px(7 - Math.floor(width / 2) - (width < 7 ? 1 : 0), 9, width + (width < 7 ? 2 : 0), 6, kit.plate)
    drawText(ctx, String(number), 7 - Math.floor(width / 2), 9, kit.number)
  }
  // shorts, socks, boots
  px(4, 16, 7, 3, kit.shorts)
  px(7, 18, 1, 1, OUTLINE)
  const leg = (x: number, lift: number) => { px(x, 19, 2, 1, SHADE); px(x, 19 + (lift ? 0 : 1), 2, 2, kit.socks); px(x, 22 - lift, 2, 1, '#f4f1e4') }
  leg(pose === 1 ? 3 : 4, pose === 1 ? 1 : 0)
  leg(pose === 2 ? 10 : 9, pose === 2 ? 1 : 0)
  outline(c, ctx)
  sprites.set(key, c)
  return c
}

export const BALL = 11
const TURNS = 12
const balls: HTMLCanvasElement[] = []

/** White with a red, a green and a blue wave that meet in the middle, and a touch of gold, after the 2026 World Cup ball. */
export function ballSprite(turn: number): HTMLCanvasElement {
  const index = ((turn % TURNS) + TURNS) % TURNS
  if (balls[index]) return balls[index]
  const [c, ctx] = canvas(BALL, BALL)
  const middle = (BALL - 1) / 2
  for (let y = 0; y < BALL; y++) for (let x = 0; x < BALL; x++) {
    const [dx, dy] = [x - middle, y - middle]
    const distance = Math.hypot(dx, dy)
    if (distance > middle - 0.4) continue
    const third = (Math.PI * 2) / 3
    const angle = Math.atan2(dy, dx) + distance * 0.32 + (index / TURNS) * Math.PI * 2 + Math.PI * 4
    const wave = Math.floor(angle / third) % 3
    const within = (angle % third) / third
    ctx.fillStyle = distance < 0.5 ? '#f2b632' : within < 0.56 ? ['#e4202c', '#12a150', '#1f5fe0'][wave] : '#ffffff'
    ctx.fillRect(x, y, 1, 1)
  }
  outline(c, ctx)
  return (balls[index] = c)
}

export const MODEL_W = 34
export const MODEL_H = 56

/** The large model in the kit room: from the front, or from the back with a number. */
export function drawModel(ctx: CanvasRenderingContext2D, kit: Kit, options: { number?: number; keeper?: boolean; step?: number }) {
  const [c, g] = canvas(MODEL_W, MODEL_H)
  const px = (x: number, y: number, w: number, h: number, color: string) => { g.fillStyle = color; g.fillRect(x, y, w, h) }
  const { number, keeper = false, step = 0 } = options
  const back = number !== undefined
  const sleeve = kit.sleeves ?? kit.body
  const breath = step % 2
  const top = 14 + breath
  // head
  px(12, 2 + breath, 10, 11, SKIN)
  px(12, 1 + breath, 10, back ? 8 : 4, HAIR)
  px(11, 3 + breath, 1, 4, HAIR)
  px(22, 3 + breath, 1, 4, HAIR)
  if (!back) { px(14, 7 + breath, 2, 2, OUTLINE); px(19, 7 + breath, 2, 2, OUTLINE); px(15, 11 + breath, 4, 1, SHADE) }
  px(15, 13 + breath, 4, 1, SHADE)
  // arms: long sleeves for keepers
  for (const [x, inner] of [[3, 6], [27, 27]]) {
    const long = keeper ? 15 : 8
    for (let y = 0; y < long; y++) for (let i = 0; i < 4; i++) px(x + i, top + 1 + y, 1, 1, kit.sleeves ? sleeve : shirtPixel(kit, x + i - 7 + 20, y, 20, 21))
    px(x, top + long, 4, 1, kit.trim)
    if (!keeper) px(x, top + 9, 4, 8, SKIN)
    px(x, top + 16, 4, 4, keeper ? '#f4f1e4' : SKIN)
    px(inner, top + 1, 1, 14, OUTLINE)
  }
  // shirt
  for (let y = 0; y < 21; y++) for (let x = 0; x < 20; x++) px(7 + x, top + y, 1, 1, shirtPixel(kit, x, y, 20, 21))
  px(8, top, 5, 1, kit.trim); px(21, top, 5, 1, kit.trim)
  if (back) px(13, top, 8, 1, kit.trim)
  else { px(13, top, 8, 2, kit.trim); px(15, top, 4, 1, SKIN); px(10, top + 5, 2, 2, kit.trim) }
  if (back) {
    const text = String(number)
    const width = textWidth(text) * 2
    const x = 17 - Math.floor(width / 2)
    if (kit.plate) px(x - 1, top + 5, width + 2, 12, kit.plate)
    drawText(g, text, x, top + 6, kit.number, 2)
  }
  // shorts, legs
  px(8, 35, 18, 8, kit.shorts); px(8, 42, 18, 1, kit.trim); px(16, 39, 2, 4, OUTLINE)
  for (const x of [9, 19]) { px(x, 43, 6, 3, SKIN); px(x, 46, 6, 7, kit.socks); px(x, 46, 6, 1, kit.trim); px(x - (x === 9 ? 1 : 0), 53, 7, 2, '#22222a') }
  outline(c, g)
  ctx.clearRect(0, 0, MODEL_W, MODEL_H)
  ctx.drawImage(c, 0, 0)
}

const emblems = new Map<string, HTMLCanvasElement>()
export function emblemSprite(team: string): HTMLCanvasElement {
  let sprite = emblems.get(team)
  if (!sprite) {
    const [c, ctx] = canvas(16, 16)
    EMBLEMS[team].forEach((row, y) => [...row].forEach((ink, x) => { if (INK[ink]) { ctx.fillStyle = INK[ink]; ctx.fillRect(x, y, 1, 1) } }))
    emblems.set(team, (sprite = c))
  }
  return sprite
}
