// What makes each home ground recognisable: seats, boards and grass pattern.

export type Mow = 'stripes' | 'wide' | 'checks' | 'hoops' | 'diagonal' | 'diamonds' | 'plain'

export interface Club {
  main: string        // seats, boards, menus
  second: string
  text: string        // readable on main
  mow: Mow
  grass: [string, string]
}

const LUSH: [string, string] = ['#3f9a46', '#378b3e']
const DEEP: [string, string] = ['#2f8a45', '#287a3c']
const WARM: [string, string] = ['#5a9e3a', '#4f9033']
const COOL: [string, string] = ['#38966a', '#30875e']

export const CLUBS: Record<string, Club> = {
  ARS: { main: '#db1f2d', second: '#f4f1e4', text: '#ffffff', mow: 'checks', grass: LUSH },
  AVL: { main: '#6b1230', second: '#a6cdf0', text: '#ffffff', mow: 'stripes', grass: WARM },
  BOU: { main: '#d81e2c', second: '#17171d', text: '#ffffff', mow: 'wide', grass: LUSH },
  BRE: { main: '#e01f2b', second: '#f4f1e4', text: '#ffffff', mow: 'diagonal', grass: DEEP },
  BHA: { main: '#1650d0', second: '#f4f1e4', text: '#ffffff', mow: 'hoops', grass: COOL },
  CHE: { main: '#1d4dbf', second: '#f9cb3a', text: '#ffffff', mow: 'stripes', grass: DEEP },
  COV: { main: '#5bb4e6', second: '#f4f1e4', text: '#14162a', mow: 'wide', grass: WARM },
  CRY: { main: '#1f45b8', second: '#d8232a', text: '#ffffff', mow: 'diagonal', grass: LUSH },
  EVE: { main: '#1338b4', second: '#f4f1e4', text: '#ffffff', mow: 'checks', grass: COOL },
  FUL: { main: '#26262e', second: '#f4f1e4', text: '#ffffff', mow: 'stripes', grass: WARM },
  HUL: { main: '#f08a16', second: '#17171d', text: '#14162a', mow: 'diagonal', grass: DEEP },
  IPS: { main: '#1f49b5', second: '#f4f1e4', text: '#ffffff', mow: 'checks', grass: LUSH },
  LEE: { main: '#1d428a', second: '#fbd43c', text: '#ffffff', mow: 'hoops', grass: DEEP },
  LIV: { main: '#c4122b', second: '#f6e27a', text: '#ffffff', mow: 'wide', grass: LUSH },
  MCI: { main: '#86c5ea', second: '#1c214f', text: '#14162a', mow: 'diamonds', grass: COOL },
  MUN: { main: '#d5131f', second: '#17171d', text: '#ffffff', mow: 'stripes', grass: WARM },
  NEW: { main: '#22222a', second: '#f4f1e4', text: '#ffffff', mow: 'hoops', grass: DEEP },
  NFO: { main: '#d6101f', second: '#f4f1e4', text: '#ffffff', mow: 'diamonds', grass: WARM },
  SUN: { main: '#e01b24', second: '#f4f1e4', text: '#ffffff', mow: 'wide', grass: COOL },
  TOT: { main: '#1b2a63', second: '#f4f1e4', text: '#ffffff', mow: 'diamonds', grass: DEEP },
}
