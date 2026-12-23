// A 3x5 pixel alphabet for text drawn into the scene: shirt numbers, banners, name tags.

const GLYPHS: Record<string, string> = {
  A: '010101111101101', B: '110101110101110', C: '011100100100011', D: '110101101101110', E: '111100110100111', F: '111100110100100',
  G: '011100101101011', H: '101101111101101', I: '111010010010111', J: '001001001101010', K: '101101110101101', L: '100100100100111',
  M: '101111111101101', N: '110101101101101', O: '010101101101010', P: '110101110100100', Q: '010101101110011', R: '110101110101101',
  S: '011100010001110', T: '111010010010010', U: '101101101101111', V: '101101101101010', W: '101101111111101', X: '101101010101101',
  Y: '101101010010010', Z: '111001010100111', '0': '111101101101111', '1': '010110010010111', '2': '111001111100111',
  '3': '111001011001111', '4': '101101111001001', '5': '111100111001111', '6': '111100111101111', '7': '111001001010010',
  '8': '111101111101111', '9': '111101111001111', "'": '010010000000000', '-': '000000111000000', '.': '000000000000010', '&': '010101010101011', '!': '010010010000010',
}
const LETTERS: Record<string, string> = { Ø: 'O', Ł: 'L', Đ: 'D', Æ: 'AE', Œ: 'OE', ß: 'SS', Þ: 'TH', Ð: 'D', İ: 'I', ı: 'I', '’': "'" }

export const plain = (text: string) =>
  [...text.toUpperCase()].map(c => LETTERS[c] ?? c).join('').normalize('NFD').replace(/[\u0300-\u036f]/g, '')

export const textWidth = (text: string) => plain(text).length * 4 - 1

export function drawText(ctx: CanvasRenderingContext2D, text: string, x: number, y: number, color: string, scale = 1) {
  ctx.fillStyle = color
  let left = Math.round(x)
  const top = Math.round(y)
  for (const letter of plain(text)) {
    const glyph = GLYPHS[letter]
    if (glyph) for (let i = 0; i < 15; i++) if (glyph[i] === '1') ctx.fillRect(left + (i % 3) * scale, top + Math.floor(i / 3) * scale, scale, scale)
    left += 4 * scale
  }
}
