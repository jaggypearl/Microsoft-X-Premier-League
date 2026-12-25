import { useEffect, useRef } from 'react'
import type { Kit } from '../pixel/kit'
import { drawPortrait } from '../pixel/portraits'
import { drawModel, emblemSprite, MODEL_H, MODEL_W, PLAYER_H, PLAYER_W, playerSprite } from '../pixel/sprites'
import type { Mode } from '../types'

export const reducedMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches

export function Emblem({ team, size }: { team: string; size: number }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const ctx = ref.current!.getContext('2d')!
    ctx.clearRect(0, 0, 16, 16)
    ctx.drawImage(emblemSprite(team), 0, 0)
  }, [team])
  return <canvas ref={ref} width={16} height={16} className="pixels" style={{ width: size, height: size }} aria-hidden="true" />
}

export function Model({ kit, number, keeper, scale, still }: { kit: Kit; number?: number; keeper?: boolean; scale: number; still?: boolean }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const ctx = ref.current!.getContext('2d')!
    let step = 0
    const draw = () => drawModel(ctx, kit, { number, keeper, step: step++ })
    draw()
    if (still || reducedMotion()) return
    const timer = setInterval(draw, 600)
    return () => clearInterval(timer)
  }, [kit, number, keeper, still])
  return <canvas ref={ref} width={MODEL_W} height={MODEL_H} className="pixels" style={{ width: MODEL_W * scale, height: MODEL_H * scale }} aria-hidden="true" />
}

/** A player as they look on the pitch. */
export function Figure({ kit, number, keeper, scale }: { kit: Kit; number: number | null; keeper: boolean; scale: number }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const ctx = ref.current!.getContext('2d')!
    ctx.clearRect(0, 0, PLAYER_W, PLAYER_H)
    ctx.drawImage(playerSprite(kit, number, 0, false, keeper), 0, 0)
  }, [kit, number, keeper])
  return <canvas ref={ref} width={PLAYER_W} height={PLAYER_H} className="pixels" style={{ width: PLAYER_W * scale, height: PLAYER_H * scale }} aria-hidden="true" />
}

export function Portrait({ mode, talking, size }: { mode: Mode; talking: boolean; size: number }) {
  const ref = useRef<HTMLCanvasElement>(null)
  useEffect(() => {
    const ctx = ref.current!.getContext('2d')!
    let open = false
    drawPortrait(ctx, mode, false)
    if (!talking || reducedMotion()) return
    const timer = setInterval(() => drawPortrait(ctx, mode, (open = !open)), 130)
    return () => clearInterval(timer)
  }, [mode, talking])
  return <canvas ref={ref} width={16} height={16} className="pixels" style={{ width: size, height: size }} aria-hidden="true" />
}
