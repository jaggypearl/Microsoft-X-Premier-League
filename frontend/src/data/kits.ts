// The real 2026/27 kits, redrawn as pixels. Checked 2026-12-22.
// Outfield: colours and shirt designs from the clubs' 2026-27 season pages on Wikipedia.
// Goalkeepers: colours reported by kitgeek.co.uk's matchweek logs, club shops and season pages. Which goalkeeper kit
// belongs to home, away or third is often not published. `note` marks a colour nobody we found confirms.
// No crests, sponsors or maker's marks.

import type { Kit, Pattern } from '../pixel/kit'

export interface Wardrobe { outfield: Kit[]; keeper: Kit[] }

const W = '#f6f5ef'
const K = '#17181f'
const NAMES = ['Home', 'Away', 'Third']

type Shirt = Omit<Kit, 'id' | 'name'>
const shirt = (body: string, trim: string, shorts: string, socks: string, number: string, pattern?: Pattern, second?: string, more: Partial<Shirt> = {}): Shirt =>
  ({ body, trim, shorts, socks, number, pattern, second, ...more })

const UNCONFIRMED = 'Colour not confirmed'
const keeper = (color: string, second: string, number: string, confirmed = true): Shirt => ({
  body: color, trim: second, shorts: color, socks: color, number, pattern: 'yoke', second, ...(confirmed ? {} : { note: UNCONFIRMED }),
})

const GREEN = '#1fa85a'
const YELLOW = '#f5dc2e'
const ORANGE = '#f4751f'
const PINK = '#f277b5'
const BLUE = '#2f9be8'
const PURPLE = '#8a3fc0'
const GREY = '#aab0bc'

const set = (outfield: Shirt[], keepers: Shirt[]): Wardrobe => ({
  outfield: outfield.map((kit, i) => ({ ...kit, id: `outfield-${i}`, name: NAMES[i] })),
  keeper: keepers.map((kit, i) => ({ ...kit, id: `keeper-${i}`, name: `Keeper ${i + 1}` })),
})

export const KITS: Record<string, Wardrobe> = {
  ARS: set([
    shirt('#ee0a14', '#8f1024', W, '#ee0a14', W, 'plain', undefined, { sleeves: W }),
    shirt('#0d2a68', '#fcc419', '#0d1b5c', '#0d1b5c', '#fcc419', 'chevrons', '#16205a'),
    shirt('#f6f0b4', '#7d1a30', '#172e4e', '#13223f', '#172e4e', 'yoke', '#172e4e'),
  ], [keeper(GREY, W, K), keeper('#1fb4f0', W, K), keeper(GREEN, '#118855', W)]),
  AVL: set([
    shirt('#69091c', '#bbd5f2', '#bbd5f2', '#bbd5f2', '#bbd5f2', 'yoke', '#bbd5f2'),
    shirt(K, '#e9b92c', K, K, '#e9b92c', 'waves', '#34353f'),
    shirt('#bbd5f2', '#69091c', '#69091c', '#69091c', '#69091c', 'yoke', '#a5c4e8'),
  ], [keeper(YELLOW, K, K), keeper(GREEN, W, W), keeper(ORANGE, K, K, false)]),
  BOU: set([
    shirt('#ee1a1f', '#c9a36b', K, K, W, 'broadStripes', K, { plate: K }),
    shirt('#6552b8', W, '#6552b8', '#a9a0e0', W, 'shards', '#a9a0e0', { third: '#8f84d2', plate: '#6552b8' }),
    shirt('#e9e4db', K, K, '#e9e4db', K, 'sides', K),
  ], [keeper(PURPLE, '#35b56a', W), keeper(YELLOW, K, K, false), keeper(BLUE, W, W, false)]),
  BRE: set([
    shirt('#f01620', '#f4a020', K, K, K, 'centreStripe', W, { plate: W }),
    shirt('#0a0a48', '#d9d4e0', '#0a0a48', '#0a0a48', W, 'pinstripes', '#5a587c'),
    shirt('#fbee1c', K, '#fbee1c', '#fbee1c', K, 'pinstripes', '#fdf69a'),
  ], [keeper('#b79be0', W, K), keeper(GREEN, W, W), keeper(ORANGE, K, K, false)]),
  BHA: set([
    shirt('#1144dd', W, '#1144dd', '#1144dd', W, 'pinstripes', '#9db4f2', { plate: '#1144dd' }),
    shirt(W, '#1144dd', W, '#1144dd', '#1144dd', 'pinstripes', '#a9bdf5', { plate: W }),
    shirt('#00587e', '#55dcf7', '#00587e', '#00587e', '#8ce9fb', 'sides', '#55dcf7'),
  ], [keeper('#f5468f', '#c4246a', W), keeper(K, GREY, W), keeper(GREEN, W, W, false)]),
  CHE: set([
    shirt('#1a47cc', '#f0d104', '#1a47cc', W, W, 'sides', '#f0d104'),
    shirt(K, '#f0d104', K, '#f0d104', '#f0d104', 'sides', '#f0d104'),
    shirt(W, '#1a47cc', W, W, '#1a47cc', 'pinstripes', '#f7aab0', { plate: W }),
  ], [keeper(GREEN, K, W), keeper(ORANGE, K, K, false), keeper(YELLOW, K, K)]),
  COV: set([
    shirt('#3aa6e2', K, '#1a2036', '#3aa6e2', K, 'stripes', W, { plate: W }),
    shirt('#f5f3f1', '#f47a14', '#f5f3f1', '#f5f3f1', '#1a2036', 'sides', '#f47a14'),
    shirt('#e795df', W, '#e795df', '#e795df', '#5b1d56', 'waves', '#ef8fae'),
  ], [keeper(GREEN, W, W), keeper(ORANGE, K, K, false), keeper(YELLOW, K, K, false)]),
  CRY: set([
    shirt(W, '#c9a0c0', W, W, '#1c2fd0', 'sash', '#f0333c', { third: '#2a3cf2', plate: W }),
    shirt('#1d1e25', '#e8252c', K, K, W, 'flecks', '#3a3b45'),
    shirt('#1720ea', '#0a0a48', '#0f12e8', '#0f12e8', W, 'bolts', '#ee2027', { plate: '#0a0a48', sleeves: '#0a0a48' }),
  ], [keeper(GREEN, K, W, false), keeper(YELLOW, K, K, false), keeper(ORANGE, K, K, false)]),
  EVE: set([
    shirt('#0533b8', '#fcc419', W, '#0533b8', W, 'plain', undefined),
    shirt(W, '#0a0a55', '#0a0a55', W, '#0a0a55', 'pinstripes', '#f0dccb', { plate: W }),
    shirt('#47646a', '#f0a94c', '#2a3a3e', '#47646a', '#f5bd72', 'plain', undefined),
  ], [keeper(BLUE, W, W), keeper(GREEN, W, W, false), keeper(ORANGE, K, K, false)]),
  FUL: set([
    shirt(W, '#e01a22', K, W, K, 'yoke', K),
    shirt(K, W, '#f01620', '#f01620', W, 'blocks', '#f01620', { plate: K }),
    shirt('#86cbea', '#f7139c', '#86cbea', '#86cbea', '#c00f78', 'bands', '#ecc6e6', { plate: '#86cbea' }),
  ], [keeper(BLUE, W, W), keeper(YELLOW, K, K), keeper(GREEN, W, W, false)]),
  HUL: set([
    shirt('#fb8f0c', W, W, '#fb8f0c', W, 'broadStripes', K, { plate: K }),
    shirt(W, '#fb8f0c', K, W, K, 'yoke', '#fb8f0c'),
    shirt('#1a26ee', '#d8b26a', W, W, W, 'plain', undefined),
  ], [keeper('#14532d', W, W), keeper(PINK, K, K), keeper(ORANGE, K, K)]),
  IPS: set([
    shirt('#0f38a4', W, W, '#0f38a4', W, 'argyle', '#2f54bb', { sleeves: '#1b43ae' }),
    shirt('#f7ebc8', '#e0211f', K, '#f7ebc8', K, 'pinhoops', '#f03a30', { third: K, plate: '#f7ebc8' }),
    shirt('#202126', '#c5a55c', K, K, '#d8ba70', 'flecks', '#36373e'),
  ], [keeper(GREEN, K, W), keeper(ORANGE, K, K, false), keeper(YELLOW, K, K)]),
  LEE: set([
    shirt(W, '#1a26ee', W, W, '#1a26ee', 'pinhoops', '#8a90fa', { third: '#fbec7a', plate: W }),
    shirt('#fbee1c', '#0a0a48', '#0a0a48', '#fbee1c', '#0a0a48', 'yoke', '#fbee1c'),
    shirt('#1b1b20', '#a6a9b3', K, K, '#c9ccd6', 'flecks', '#44464f'),
  ], [keeper(BLUE, W, W), keeper(ORANGE, K, K), keeper(PINK, K, K, false)]),
  LIV: set([
    shirt('#d9101c', W, '#d9101c', '#d9101c', W, 'flecks', '#ea5a60'),
    shirt(W, '#d9101c', '#d9101c', W, '#d9101c', 'yoke', '#fbe9e9'),
    shirt('#6e0014', K, K, K, W, 'checks', '#121218', { plate: '#121218' }),
  ], [keeper(GREEN, W, W), keeper(GREY, K, K), keeper(YELLOW, K, K, false)]),
  MCI: set([
    shirt('#98c6eb', W, W, W, '#1c214f', 'sides', '#e8f5fe'),
    shirt(K, '#f0d060', K, '#f0d060', '#f0d060', 'sides', '#f0d060'),
    shirt(W, '#0a2f7c', '#0a2f7c', W, '#0a2f7c', 'centreStripe', '#cfeefe', { plate: W }),
  ], [keeper(GREEN, K, W), keeper(ORANGE, K, K), keeper(PINK, K, K)]),
  MUN: set([
    shirt('#ec1016', W, W, K, W, 'yoke', '#ec1016'),
    shirt('#1010f0', '#ec1016', '#1010f0', '#1010f0', W, 'pinstripes', '#0a0ad0'),
    shirt('#e8e6df', '#7a2432', '#e8e6df', '#e8e6df', '#7a2432', 'yoke', '#28483a'),
  ], [keeper(K, GREY, W), keeper(PINK, K, K), keeper(YELLOW, K, K)]),
  NEW: set([
    shirt(K, '#5cc4ec', K, K, W, 'stripes', W, { plate: K }),
    shirt('#152640', '#5cc4ec', '#0c192c', '#0c192c', W, 'waves', '#0f1c30'),
    shirt('#d8c6e2', '#33244f', '#d8c6e2', '#d8c6e2', '#33244f', 'plain', undefined),
  ], [keeper(ORANGE, K, K), keeper(PINK, K, K), keeper(GREEN, W, W, false)]),
  NFO: set([
    shirt('#d70926', W, W, '#d70926', W, 'waves', '#f5101a'),
    shirt('#17342a', '#ee1c20', '#17342a', '#17342a', W, 'plain', undefined),
    shirt('#88d6fb', '#0a0a48', '#0a0a55', '#0a0a55', '#0a0a48', 'streaks', W, { third: '#c5ecfd', plate: '#88d6fb' }),
  ], [keeper(BLUE, W, W), keeper(PINK, K, K), keeper(YELLOW, K, K, false)]),
  SUN: set([
    shirt('#f01018', '#f01018', K, K, K, 'stripes', W, { plate: W }),
    shirt('#fb9dbc', K, '#fb9dbc', '#fb9dbc', K, 'yoke', K),
    shirt('#1a2090', '#d8a56a', '#1a2090', '#1a2090', '#e8bd88', 'waves', '#121868'),
  ], [keeper(ORANGE, K, K), keeper(GREEN, W, W, false), keeper(YELLOW, K, K, false)]),
  TOT: set([
    shirt(W, '#101c50', '#101c50', W, '#101c50', 'sides', '#101c50'),
    shirt('#0b1450', '#f58a2c', '#0b1450', '#0b1450', W, 'streaks', '#f58a2c', { third: '#b08ae0', plate: '#0b1450' }),
    shirt('#a690ea', '#4a3a80', '#a690ea', '#a690ea', '#2c1f5c', 'pinstripes', '#6a57a8', { plate: '#a690ea' }),
  ], [keeper('#ff4f9e', K, K), keeper(PURPLE, W, W), keeper(GREEN, W, W, false)]),
}
