// The whole ground on one low-resolution canvas, enlarged without smoothing.

import { CLUBS, type Club } from '../data/clubs'
import { hash, type Choreography, type Place } from '../match/choreography'
import type { Player, Side } from '../types'
import { mix } from './color'
import { drawText, plain, textWidth } from './font'
import type { Kit } from './kit'
import { BALL, ballSprite, playerSprite, type Pose } from './sprites'

export const PITCH = { w: 388, h: 204 }
const APRON = 6      // grass outside the lines
const BOARD = 9
const SIDE_BOARD = 4
const LINE = '#e9f0dc'
const DARK = '#14162a'
const SHADE = '#1c2036'   // the stands lie in this shadow, so that the pitch is what you look at
const FACES = ['#f0c9a0', '#d9a06c', '#a86f46', '#7a4b30', '#c98d5f']

export interface TeamLook { kit: Kit; keeper: Kit }

/** Scene pixels around the pitch on each side. All drawing uses pitch coordinates: 0,0 is the top left corner flag. */
export interface Frame { left: number; top: number; right: number; bottom: number }

const toScreen = ({ u, v }: Place) => ({ x: (u / 100) * PITCH.w, y: (v / 100) * PITCH.h })

export const sizeOf = (f: Frame) => ({ width: f.left + PITCH.w + f.right, height: f.top + PITCH.h + f.bottom })

function layer(frame: Frame): [HTMLCanvasElement, CanvasRenderingContext2D] {
  const c = document.createElement('canvas')
  Object.assign(c, sizeOf(frame))
  const ctx = c.getContext('2d')!
  ctx.translate(frame.left, frame.top)
  return [c, ctx]
}

// --- pitch -----------------------------------------------------------------

function mown(club: Club, x: number, y: number): boolean {
  const cell = PITCH.w / 18
  const col = Math.floor(x / cell)
  const row = Math.floor(y / (PITCH.h / 10))
  switch (club.mow) {
    case 'stripes': return col % 2 === 0
    case 'wide': return Math.floor(col / 2) % 2 === 0
    case 'checks': return (col + row) % 2 === 0
    case 'hoops': return row % 2 === 0
    case 'diagonal': return Math.floor((x + y) / 24) % 2 === 0
    case 'diamonds': return (Math.floor((x + y) / 26) + Math.floor((x - y + 400) / 26)) % 2 === 0
    case 'plain': return false
  }
}

function ellipse(ctx: CanvasRenderingContext2D, cx: number, cy: number, rx: number, ry: number, show: (x: number) => boolean = () => true) {
  for (let a = 0; a < 720; a++) {
    const x = Math.round(cx + Math.cos((a * Math.PI) / 360) * rx)
    if (show(x)) ctx.fillRect(x, Math.round(cy + Math.sin((a * Math.PI) / 360) * ry), 1, 1)
  }
}

function drawPitch(ctx: CanvasRenderingContext2D, club: Club) {
  const { w, h } = PITCH
  const [x, y] = [0, 0]
  ctx.fillStyle = club.grass[1]
  ctx.fillRect(-APRON - 8, -APRON, w + 2 * APRON + 16, h + 2 * APRON)
  for (let i = 0; i < w; i += 2)
    for (let j = 0; j < h; j += 2) {
      ctx.fillStyle = club.grass[mown(club, i, j) ? 0 : 1]
      ctx.fillRect(x + i, y + j, 2, 2)
    }
  for (let n = 0; n < 420; n++) {   // blades of grass
    ctx.fillStyle = club.grass[n % 2]
    ctx.fillRect(x + Math.floor(hash(n) * w), y + Math.floor(hash(n + 900) * h), 1, 2)
  }
  const meterX = w / 105
  const meterY = h / 68
  const mid = y + h / 2
  const box = (left: number, top: number, width: number, height: number) => {
    const [l, t, r, b] = [left, top, left + width, top + height].map(Math.round)
    ctx.fillRect(l, t, r - l + 1, 1); ctx.fillRect(l, b, r - l + 1, 1); ctx.fillRect(l, t, 1, b - t + 1); ctx.fillRect(r, t, 1, b - t + 1)
  }
  ctx.fillStyle = LINE
  box(x, y, w, h)
  ctx.fillRect(x + w / 2, y, 1, h)
  ellipse(ctx, x + w / 2, mid, 9.15 * meterX, 9.15 * meterY)
  ctx.fillRect(x + w / 2 - 1, mid - 1, 3, 3)
  for (const right of [false, true]) {
    const from = (depth: number) => (right ? x + w - depth * meterX : x)
    box(from(16.5), mid - 20.16 * meterY, 16.5 * meterX, 40.32 * meterY)
    box(from(5.5), mid - 9.16 * meterY, 5.5 * meterX, 18.32 * meterY)
    const spot = right ? x + w - 11 * meterX : x + 11 * meterX
    ctx.fillRect(Math.round(spot), mid, 2, 2)
    const edge = right ? x + w - 16.5 * meterX : x + 16.5 * meterX
    ellipse(ctx, spot, mid, 9.15 * meterX, 9.15 * meterY, px => (right ? px < edge : px > edge))
  }
}

function drawGoal(ctx: CanvasRenderingContext2D, right: boolean) {
  const top = Math.round(PITCH.h * 0.44)
  const height = Math.round(PITCH.h * 0.12)
  const left = right ? PITCH.w + 1 : -9
  ctx.fillStyle = 'rgba(244,241,228,.4)'
  for (let i = 0; i < 9; i++) for (let j = 0; j < height; j++) if (i % 3 === 0 || j % 3 === 0) ctx.fillRect(left + i, top + j, 1, 1)
  ctx.fillStyle = '#ffffff'
  ctx.fillRect(left, top - 1, 9, 2)
  ctx.fillRect(left, top + height - 1, 9, 2)
  ctx.fillRect(right ? left - 1 : left + 8, top - 1, 2, height + 2)
}

// --- stands ----------------------------------------------------------------

interface Fan { x: number; y: number; shirt: string; face: string; home: boolean }

function seats(frame: Frame, home: Club, looks: Record<Side, TeamLook>): Fan[] {
  const fans: Fan[] = []
  const inside = { x: APRON + 8 + SIDE_BOARD, y: APRON + BOARD }
  let row = 0
  for (let y = -frame.top; y < PITCH.h + frame.bottom; y += 6, row++)
    for (let x = -frame.left + (row % 2) * 3; x < PITCH.w + frame.right; x += 6) {
      if (x > -inside.x - 5 && x < PITCH.w + inside.x && y > -inside.y - 6 && y < PITCH.h + inside.y) continue
      const n = x * 13 + y * 57
      if (hash(n) < 0.12) continue   // an empty seat here and there
      const visitors = x > PITCH.w && y < PITCH.h * 0.3
      const colors = visitors ? [looks.away.kit.body, looks.away.kit.trim] : [looks.home.kit.body, home.main, '#4a5068']
      fans.push({ x, y, shirt: colors[Math.floor(hash(n + 5) * colors.length)], face: FACES[Math.floor(hash(n + 9) * FACES.length)], home: !visitors })
    }
  return fans
}

/** Dark and still during play. After a goal the scoring side's supporters get up and catch a little light. */
function drawFans(ctx: CanvasRenderingContext2D, fans: Fan[], cheering: Side | null, beat: number) {
  fans.forEach(({ x, y, shirt, face, home }, i) => {
    const cheer = cheering !== null && home === (cheering === 'home')
    const up = cheer && (i + beat) % 2 ? 1 : 0
    ctx.fillStyle = mix(shirt, SHADE, cheer ? 0.55 : 0.85)
    ctx.fillRect(x, y + 3 - up, 4, 2 + up)
    ctx.fillStyle = mix(face, SHADE, cheer ? 0.5 : 0.8)
    ctx.fillRect(x + 1, y + 1 - up, 2, 2)
  })
}

// --- the scene -------------------------------------------------------------

export interface View {
  t: number              // match time
  clock: number          // real seconds, for running legs and flags
  mood: Side | null      // who is celebrating
  carded: Player | null
  still: boolean         // reduced motion
}

export class Scene {
  private frame: Frame = { left: 0, top: 0, right: 0, bottom: 0 }
  private ground!: Record<'calm' | Side, HTMLCanvasElement[]>
  private club: Club

  constructor(private choreography: Choreography, private home: string, private stadium: string, private looks: Record<Side, TeamLook>) {
    this.club = CLUBS[home]
  }

  /** Redraws everything that does not move, for a new window size. */
  resize(frame: Frame) {
    this.frame = frame
    const { width, height } = sizeOf(frame)
    const fans = seats(frame, this.club, this.looks)
    const paint = (cheering: Side | null, beat = 0) => {
      const [c, ctx] = layer(frame)
      ctx.fillStyle = SHADE
      ctx.fillRect(-frame.left, -frame.top, width, height)
      drawFans(ctx, fans, cheering, beat)
      this.boards(ctx)
      drawPitch(ctx, this.club)
      return c
    }
    this.ground = { calm: [paint(null)], home: [paint('home'), paint('home', 1)], away: [paint('away'), paint('away', 1)] }
  }

  private boards(ctx: CanvasRenderingContext2D) {
    const [x, y] = [APRON + 8 + SIDE_BOARD, APRON + BOARD]
    ctx.fillStyle = DARK
    ctx.fillRect(-x, -y, PITCH.w + 2 * x, PITCH.h + 2 * y)
    ctx.fillStyle = mix(this.club.main, SHADE, 0.7)
    ctx.fillRect(-x + 1, -y + 1, PITCH.w + 2 * x - 2, PITCH.h + 2 * y - 2)
    const name = plain(this.stadium)
    drawText(ctx, name, (PITCH.w - textWidth(name)) / 2, -y + 2, '#c9cddd')
  }

  draw(ctx: CanvasRenderingContext2D, view: View) {
    const { t, clock, still } = view
    const { left: frameLeft, top: frameTop } = this.frame
    ctx.setTransform(1, 0, 0, 1, frameLeft, frameTop)
    ctx.imageSmoothingEnabled = false
    const grounds = this.ground[view.mood ?? 'calm']
    ctx.drawImage(grounds[still ? 0 : Math.floor(clock * 4) % grounds.length], -frameLeft, -frameTop)
    this.cornerFlags(ctx, still ? 0 : clock)

    const actors = this.choreography.actors(t)
    const ball = this.choreography.ball(t)
    const holder = this.choreography.holder(t)
    drawGoal(ctx, false)
    drawGoal(ctx, true)
    actors.sort((a, b) => a.v - b.v)
    const spot = toScreen(ball)
    const drawBall = () => {
      const x = Math.round(spot.x)
      const y = Math.round(spot.y)
      ctx.fillStyle = 'rgba(10,20,20,.4)'
      ctx.fillRect(x - 4, y, 9, 2)
      ctx.drawImage(ballSprite(Math.floor((ball.u + ball.v) * 1.5)), x - BALL / 2 + 0.5, y - BALL + 2 - Math.round(ball.height))
    }
    let tag: (() => void) | null = null
    for (const actor of actors) {
      const look = this.looks[actor.side]
      const keeper = actor.player.position === 'GK'
      const { x, y } = toScreen(actor)
      const cheering = view.mood === actor.side && !keeper
      const step = Math.floor(clock * 9 + hash(actor.player.shirt_number ?? 0) * 4)
      const pose: Pose = still ? 0 : cheering && !actor.moving ? (step % 4 < 2 ? 3 : 0) : actor.moving ? ((step % 2) + 1) as Pose : 0
      const hop = pose === 3 ? 2 : 0
      ctx.fillStyle = 'rgba(10,20,20,.3)'
      ctx.fillRect(Math.round(x) - 5, Math.round(y) - 1, 11, 3)
      const withBall = holder?.player_id === actor.player.player_id
      const left = Math.round(x) - 7
      const top = Math.round(y) - 22 - hop
      ctx.drawImage(playerSprite(keeper ? look.keeper : look.kit, actor.player.shirt_number, pose, actor.faceLeft, keeper), left, top)
      if (view.carded?.player_id === actor.player.player_id) {
        ctx.fillStyle = DARK
        ctx.fillRect(left + 4, top - 11, 8, 10)
        ctx.fillStyle = '#f9cb3a'
        ctx.fillRect(left + 5, top - 10, 6, 8)
      }
      if (withBall) tag = () => {
        const name = plain(shortName(actor.player.display_name))
        const width = textWidth(name) + 4
        const x0 = Math.round(x - width / 2)
        const y0 = Math.round(y) + 3
        ctx.fillStyle = DARK
        ctx.fillRect(x0, y0, width, 9)
        ctx.fillStyle = CLUBS[actor.side === 'home' ? this.home : this.awayId]?.main ?? '#fff'
        ctx.fillRect(x0, y0 + 8, width, 1)
        drawText(ctx, name, x0 + 2, y0 + 2, '#f4f1e4')
        ctx.fillStyle = '#f9cb3a'   // marker over the player on the ball
        ctx.fillRect(left + 5, top - 5, 5, 1); ctx.fillRect(left + 6, top - 4, 3, 1); ctx.fillRect(left + 7, top - 3, 1, 1)
      }
    }
    drawBall()   // in front of everybody, so it is never lost in a crowd of players
    tag?.()
    if (view.mood && !still) this.confetti(ctx, clock, view.mood)
  }

  private get awayId() { return this.choreography.awayId }

  private cornerFlags(ctx: CanvasRenderingContext2D, clock: number) {
    for (const u of [0, 100]) for (const v of [0, 100]) {
      const { x, y } = toScreen({ u, v })
      const wave = Math.round(Math.sin(clock * 5 + u + v))
      ctx.fillStyle = '#f4f1e4'
      ctx.fillRect(Math.round(x), Math.round(y) - 9, 1, 10)
      ctx.fillStyle = this.club.main
      ctx.fillRect(Math.round(x) + 1, Math.round(y) - 9, 3, 4)
      ctx.fillStyle = this.club.second
      ctx.fillRect(Math.round(x) + 4, Math.round(y) - 9 + wave, 2, 3)
    }
  }

  private confetti(ctx: CanvasRenderingContext2D, clock: number, side: Side) {
    const kit = this.looks[side].kit
    const colors = [kit.body, kit.second ?? kit.trim, '#f9cb3a', '#f4f1e4']
    for (let n = 0; n < 60; n++) {
      const y = (hash(n) * PITCH.h + clock * (38 + hash(n + 50) * 40)) % PITCH.h
      const x = hash(n + 200) * PITCH.w + Math.sin(clock * 3 + n) * 5
      ctx.fillStyle = colors[n % colors.length]
      ctx.fillRect(Math.round(x), Math.round(y), 2, n % 3 ? 2 : 3)
    }
  }
}

/** Surname for tags; single names stay whole. */
export function shortName(name: string): string {
  const parts = name.split(' ')
  if (parts.length < 2) return name
  const joined = parts.findIndex((p, i) => i > 0 && /^(van|von|de|der|den|dos|da|di|el|le|la|mac|ter)$/i.test(p))
  return joined > 0 ? parts.slice(joined).join(' ') : parts[parts.length - 1]
}
