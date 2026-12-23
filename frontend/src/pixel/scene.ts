// The whole ground on one low-resolution canvas, enlarged without smoothing.

import { CLUBS, type Club } from '../data/clubs'
import { hash, type Choreography, type Place } from '../match/choreography'
import type { Player, Side } from '../types'
import { drawText, plain, textWidth } from './font'
import type { Kit } from './kit'
import { emblemSprite, playerSprite, type Pose } from './sprites'

export const WIDTH = 480
export const HEIGHT = 300
const PITCH = { x: 46, y: 53, w: 388, h: 204 }
const ROOF = 7
const LINE = '#e9f0dc'
const DARK = '#14162a'
const FACES = ['#f0c9a0', '#d9a06c', '#a86f46', '#7a4b30', '#c98d5f']

export interface TeamLook { kit: Kit; keeper: Kit }
export type Mood = 'calm' | 'excited'

const toScreen = ({ u, v }: Place) => ({ x: PITCH.x + (u / 100) * PITCH.w, y: PITCH.y + (v / 100) * PITCH.h })

function layer(): [HTMLCanvasElement, CanvasRenderingContext2D] {
  const c = document.createElement('canvas')
  c.width = WIDTH
  c.height = HEIGHT
  return [c, c.getContext('2d')!]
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
  const { x, y, w, h } = PITCH
  ctx.fillStyle = club.grass[1]
  ctx.fillRect(33, 46, WIDTH - 66, HEIGHT - 46 - 36)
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
  const top = Math.round(PITCH.y + PITCH.h * 0.44)
  const height = Math.round(PITCH.h * 0.12)
  const left = right ? PITCH.x + PITCH.w + 1 : PITCH.x - 9
  ctx.fillStyle = 'rgba(244,241,228,.4)'
  for (let i = 0; i < 9; i++) for (let j = 0; j < height; j++) if (i % 3 === 0 || j % 3 === 0) ctx.fillRect(left + i, top + j, 1, 1)
  ctx.fillStyle = '#ffffff'
  ctx.fillRect(left, top - 1, 9, 2)
  ctx.fillRect(left, top + height - 1, 9, 2)
  ctx.fillRect(right ? left - 1 : left + 8, top - 1, 2, height + 2)
}

// --- stands ----------------------------------------------------------------

interface Fan { x: number; y: number; shirt: string; face: string; phase: number; home: boolean }

function seats(home: Club, away: TeamLook, homeLook: TeamLook): Fan[] {
  const fans: Fan[] = []
  const add = (x0: number, x1: number, y0: number, y1: number, where: 'top' | 'side' | 'bottom') => {
    let row = 0
    for (let y = y0; y + 5 <= y1; y += 5, row++)
      for (let x = x0 + (row % 2) * 2; x + 4 <= x1; x += 5) {
        const n = x * 13 + y * 57
        if (hash(n) < 0.06) continue   // an empty seat here and there
        const visitors = where === 'top' && x > WIDTH - 96
        const pickColor = hash(n + 5)
        const colors = visitors
          ? [away.kit.body, away.kit.body, away.kit.second ?? away.kit.shorts, away.kit.trim]
          : [homeLook.kit.body, home.main, home.second, homeLook.kit.body, '#4a5068']
        fans.push({ x, y, shirt: colors[Math.floor(pickColor * colors.length)], face: FACES[Math.floor(hash(n + 9) * FACES.length)], phase: Math.floor(hash(n + 3) * 4), home: !visitors })
      }
  }
  add(1, WIDTH - 1, ROOF + 3, 38, 'top')
  add(1, 28, 44, 274, 'side')
  add(WIDTH - 28, WIDTH - 1, 44, 274, 'side')
  add(1, WIDTH - 1, 274, HEIGHT, 'bottom')
  return fans
}

function drawFans(ctx: CanvasRenderingContext2D, fans: Fan[], frame: number, cheering: 'home' | 'away' | null) {
  for (const { x, y, shirt, face, phase, home } of fans) {
    const cheer = cheering !== null && home === (cheering === 'home')
    const beat = (frame + phase) % 4
    const up = cheer ? (beat % 2 ? 2 : 0) : beat === 0 ? 1 : 0
    ctx.fillStyle = shirt
    ctx.fillRect(x, y + 3 - up, 4, 3 + up)
    ctx.fillStyle = face
    ctx.fillRect(x + 1, y - up, 2, 3)
    ctx.fillStyle = DARK
    ctx.fillRect(x + 1, y - up, 2, 1)
    if (cheer) { ctx.fillStyle = face; ctx.fillRect(x, y - up, 1, 3); ctx.fillRect(x + 3, y - up, 1, 3) }
  }
}

function drawRoof(ctx: CanvasRenderingContext2D, club: Club) {
  ctx.fillStyle = '#2a2d44'
  ctx.fillRect(0, 0, WIDTH, ROOF)
  ctx.fillStyle = '#8b92a8'
  const tooth = (x: number, height: number) => ctx.fillRect(x, ROOF - 1 - height, 2, height + 1)
  for (let x = 0; x < WIDTH; x += 2) {
    const c = x - WIDTH / 2
    if (club.roof === 'arch') tooth(x, Math.max(0, Math.round(6 - (c / 100) ** 2)))
    else if (club.roof === 'saw') tooth(x, Math.floor((x % 28) / 5))
    else if (club.roof === 'gable') tooth(x, Math.max(0, 6 - Math.floor(Math.abs(c % 160 > 80 ? 160 - (c % 160) : c % 160) / 8)))
    else if (club.roof === 'truss' && x % 10 < 6) tooth(x, x % 20 < 10 ? 4 : 2)
    else if (club.roof === 'mast') tooth(x, x % 60 < 3 ? 6 : 1)
  }
  ctx.fillStyle = club.main
  ctx.fillRect(0, ROOF - 1, WIDTH, 2)
  ctx.fillStyle = club.second
  ctx.fillRect(0, ROOF + 1, WIDTH, 1)
}

function sign(ctx: CanvasRenderingContext2D, text: string, x: number, y: number, back: string, front: string) {
  const width = textWidth(text) + 6
  const left = Math.round(x - width / 2)
  ctx.fillStyle = DARK
  ctx.fillRect(left - 1, y - 1, width + 2, 11)
  ctx.fillStyle = back
  ctx.fillRect(left, y, width, 9)
  drawText(ctx, text, left + 3, y + 2, front)
}

function plaque(ctx: CanvasRenderingContext2D, team: string, x: number, y: number) {
  const club = CLUBS[team]
  ctx.fillStyle = DARK
  ctx.fillRect(x - 1, y - 1, 24, 24)
  ctx.fillStyle = club.second
  ctx.fillRect(x, y, 22, 22)
  ctx.fillStyle = club.main
  ctx.fillRect(x + 1, y + 1, 20, 20)
  ctx.fillStyle = '#e8e2cc'   // every emblem reads on this, whatever the club colour
  ctx.fillRect(x + 2, y + 2, 18, 18)
  ctx.drawImage(emblemSprite(team), x + 3, y + 3)
}

// --- the scene -------------------------------------------------------------

export interface View {
  t: number              // match time
  clock: number          // real seconds, for crowd and flags
  mood: Side | null      // who is celebrating
  carded: Player | null
  still: boolean         // reduced motion
}

export class Scene {
  private ground: HTMLCanvasElement
  private crowd: Record<'calm' | Side, HTMLCanvasElement[]>
  private club: Club

  constructor(private choreography: Choreography, private home: string, away: string, stadium: string,
              private looks: Record<Side, TeamLook>) {
    const club = (this.club = CLUBS[home])
    const [ground, ctx] = layer()
    this.ground = ground
    ctx.fillStyle = '#343850'
    ctx.fillRect(0, 0, WIDTH, HEIGHT)
    for (let y = ROOF + 2; y < 38; y += 5) { ctx.fillStyle = y % 2 ? club.main : '#3c4160'; ctx.fillRect(0, y, WIDTH, 5) }
    drawPitch(ctx, club)
    this.boards(ctx, stadium)
    const fans = seats(club, looks.away, looks.home)
    const paint = (cheering: Side | null) => [0, 1, 2, 3].map(frame => {
      const [c, g] = layer()
      drawFans(g, fans, frame, cheering)
      drawRoof(g, club)
      this.dressing(g, away)
      return c
    })
    this.crowd = { calm: paint(null), home: paint('home'), away: paint('away') }
  }

  private boards(ctx: CanvasRenderingContext2D, stadium: string) {
    const { main, second, text } = this.club
    ctx.fillStyle = DARK
    ctx.fillRect(28, 37, WIDTH - 56, 10)
    ctx.fillRect(27, 37, 7, 236)
    ctx.fillRect(WIDTH - 34, 37, 7, 236)
    ctx.fillRect(27, 263, WIDTH - 54, 11)
    ctx.fillStyle = main
    ctx.fillRect(29, 38, WIDTH - 58, 8)
    for (const x of [28, WIDTH - 33]) for (let y = 48; y < 262; y += 16) {
      ctx.fillStyle = (y / 16) % 2 < 1 ? main : second
      ctx.fillRect(x, y, 5, 15)
    }
    const names = [plain(stadium), ...this.club.banners.slice(0, 1), plain(stadium)]
    names.forEach((name, i) => drawText(ctx, name, 29 + ((i + 0.5) * (WIDTH - 58)) / 3 - textWidth(name) / 2, 40, text))
  }

  /** Banners, club emblem and flags: what tells you whose ground this is. */
  private dressing(ctx: CanvasRenderingContext2D, away: string) {
    const { main, second, text, banners } = this.club
    plaque(ctx, this.home, WIDTH / 2 - 11, 12)
    sign(ctx, banners[1], 132, 20, main, text)
    sign(ctx, banners[2], 330, 20, second, second === '#f4f1e4' || second === '#f9cb3a' || second === '#fbd43c' || second === '#f6e27a' || second === '#a6cdf0' ? DARK : '#ffffff')
    plaque(ctx, this.home, 3, 143)
    plaque(ctx, this.home, WIDTH - 25, 143)
    sign(ctx, CLUBS[away].banners[0], WIDTH - 46, 27, CLUBS[away].main, CLUBS[away].text)
  }

  draw(ctx: CanvasRenderingContext2D, view: View) {
    const { t, clock, still } = view
    ctx.imageSmoothingEnabled = false
    ctx.drawImage(this.ground, 0, 0)
    const beat = still ? 0 : Math.floor(clock * (view.mood ? 7 : 2.2)) % 4
    ctx.drawImage(this.crowd[view.mood ?? 'calm'][beat], 0, 0)
    this.liveBoard(ctx, still ? 0 : clock)
    if (!still) this.flags(ctx, clock, view.mood)
    this.cornerFlags(ctx, still ? 0 : clock)

    const actors = this.choreography.actors(t)
    const ball = this.choreography.ball(t)
    const holder = this.choreography.holder(t)
    drawGoal(ctx, false)
    drawGoal(ctx, true)
    actors.sort((a, b) => a.v - b.v)
    const spot = toScreen(ball)
    let ballDrawn = false
    const drawBall = () => {
      ballDrawn = true
      const x = Math.round(spot.x)
      const y = Math.round(spot.y)
      ctx.fillStyle = 'rgba(10,20,20,.35)'
      ctx.fillRect(x - 1, y, 4, 2)
      const top = y - 3 - Math.round(ball.height)
      ctx.fillStyle = DARK
      ctx.fillRect(x - 2, top, 5, 3); ctx.fillRect(x - 1, top - 1, 3, 5)
      ctx.fillStyle = '#ffffff'
      ctx.fillRect(x - 1, top, 3, 3)
      ctx.fillStyle = '#8b92a8'
      ctx.fillRect(x + (Math.floor(ball.u * 2) % 3) - 1, top + 1, 1, 1)
    }
    let tag: (() => void) | null = null
    for (const actor of actors) {
      if (!ballDrawn && actor.v > ball.v + 0.4) drawBall()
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
        const x0 = Math.max(2, Math.min(WIDTH - width - 2, Math.round(x - width / 2)))
        const y0 = Math.min(HEIGHT - 11, Math.round(y) + 3)
        ctx.fillStyle = DARK
        ctx.fillRect(x0, y0, width, 9)
        ctx.fillStyle = CLUBS[actor.side === 'home' ? this.home : this.awayId]?.main ?? '#fff'
        ctx.fillRect(x0, y0 + 8, width, 1)
        drawText(ctx, name, x0 + 2, y0 + 2, '#f4f1e4')
        ctx.fillStyle = '#f9cb3a'   // marker over the player on the ball
        ctx.fillRect(left + 5, top - 5, 5, 1); ctx.fillRect(left + 6, top - 4, 3, 1); ctx.fillRect(left + 7, top - 3, 1, 1)
      }
    }
    if (!ballDrawn) drawBall()
    tag?.()
    if (view.mood && !still) this.confetti(ctx, clock, view.mood)
  }

  private get awayId() { return this.choreography.awayId }

  /** The near-side board scrolls like an LED strip. */
  private liveBoard(ctx: CanvasRenderingContext2D, clock: number) {
    const message = `${this.club.banners.join('  -  ')}  -  INSIDE THE GAME  -  SIMULATED MATCH  -  `
    const width = textWidth(message) + 1
    ctx.save()
    ctx.beginPath()
    ctx.rect(28, 264, WIDTH - 56, 9)
    ctx.clip()
    ctx.fillStyle = DARK
    ctx.fillRect(28, 264, WIDTH - 56, 9)
    for (let x = 28 - (Math.floor(clock * 14) % width); x < WIDTH; x += width) drawText(ctx, message, x, 266, '#f9cb3a')
    ctx.restore()
  }

  private flags(ctx: CanvasRenderingContext2D, clock: number, mood: Side | null) {
    const { main, second } = this.club
    const speed = mood === 'home' ? 9 : 4
    for (const [i, x] of [40, 86, 186, 282, 372].entries()) {
      ctx.fillStyle = '#d9d4c0'
      ctx.fillRect(x, 17, 1, 17)
      for (let c = 0; c < 13; c++) {
        const wave = Math.round(Math.sin(clock * speed + c * 0.7 + i) * 1.4)
        ctx.fillStyle = Math.floor(c / 4) % 2 ? second : main
        ctx.fillRect(x + 1 + c, 17 + wave, 1, 8)
      }
    }
  }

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
    for (let n = 0; n < 130; n++) {
      const y = (hash(n) * HEIGHT + clock * (38 + hash(n + 50) * 40)) % HEIGHT
      const x = hash(n + 200) * WIDTH + Math.sin(clock * 3 + n) * 5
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
