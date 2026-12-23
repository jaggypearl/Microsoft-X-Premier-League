// Sound chip: a few square waves and some filtered noise. No files.

let context: AudioContext | null = null
let master: GainNode | null = null
let murmur: GainNode | null = null
let muted = localStorage.getItem('muted') === 'yes'

/** Browsers only allow sound after a click, so this runs on the first button press. */
export function wake() {
  if (!context) {
    context = new AudioContext()
    master = context.createGain()
    master.gain.value = muted ? 0 : 0.5
    master.connect(context.destination)
  }
  if (context.state === 'suspended') void context.resume()
}

export const isMuted = () => muted
export function setMuted(value: boolean) {
  muted = value
  localStorage.setItem('muted', value ? 'yes' : 'no')
  if (master && context) master.gain.setTargetAtTime(value ? 0 : 0.5, context.currentTime, 0.02)
}

function note(frequency: number, after: number, length: number, volume = 0.12, type: OscillatorType = 'square') {
  if (!context || !master) return
  const at = context.currentTime + after
  const tone = context.createOscillator()
  const gain = context.createGain()
  tone.type = type
  tone.frequency.value = frequency
  gain.gain.setValueAtTime(volume, at)
  gain.gain.setTargetAtTime(0, at + length * 0.7, length * 0.12)
  tone.connect(gain).connect(master)
  tone.start(at)
  tone.stop(at + length + 0.1)
}

const melody = (notes: [number, number][], step: number, volume?: number) => {
  let after = 0
  for (const [frequency, beats] of notes) {
    if (frequency) note(frequency, after, beats * step, volume)
    after += beats * step
  }
}

export const sounds = {
  move: () => note(330, 0, 0.05, 0.05),
  select: () => melody([[523, 1], [784, 2]], 0.06, 0.08),
  kick: () => note(150, 0, 0.04, 0.05, 'triangle'),
  shot: () => { note(200, 0, 0.09, 0.14, 'triangle'); note(95, 0.03, 0.1, 0.12) },
  whistle: () => { for (let i = 0; i < 8; i++) note(i % 2 ? 2350 : 2150, i * 0.045, 0.045, 0.05) },
  fullTime: () => { for (const start of [0, 0.5, 1]) for (let i = 0; i < 8; i++) note(i % 2 ? 2350 : 2150, start + i * 0.045, 0.045, 0.05) },
  goal: () => melody([[523, 1], [523, 1], [523, 1], [659, 2], [784, 2], [659, 1], [784, 1], [1047, 4]], 0.09, 0.13),
  card: () => melody([[300, 1], [220, 2]], 0.08, 0.09),
}

/** Crowd noise from 0 to 1. */
export function crowd(level: number) {
  if (!context || !master) return
  if (!murmur) {
    const buffer = context.createBuffer(1, context.sampleRate * 2, context.sampleRate)
    const data = buffer.getChannelData(0)
    let held = 0
    for (let i = 0; i < data.length; i++) data[i] = i % 14 === 0 ? (held = Math.random() * 2 - 1) : held
    const source = context.createBufferSource()
    source.buffer = buffer
    source.loop = true
    const filter = context.createBiquadFilter()
    filter.type = 'bandpass'
    filter.frequency.value = 700
    filter.Q.value = 0.6
    murmur = context.createGain()
    murmur.gain.value = 0
    source.connect(filter).connect(murmur).connect(master)
    source.start()
  }
  murmur.gain.setTargetAtTime(level * 0.16, context.currentTime, 0.25)
}
