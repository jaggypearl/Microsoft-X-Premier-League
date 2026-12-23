// What makes each home ground recognisable: seats, grass pattern, roof line, banners and a pitch-side emblem.

export type Mow = 'stripes' | 'wide' | 'checks' | 'hoops' | 'diagonal' | 'diamonds' | 'plain'
export type Roof = 'flat' | 'arch' | 'truss' | 'gable' | 'saw' | 'mast'

export interface Club {
  main: string        // seats, menus, banners
  second: string
  text: string        // readable on main
  mow: Mow
  roof: Roof
  grass: [string, string]
  banners: string[]   // hung on the stand and run on the boards; capitals only
}

const LUSH: [string, string] = ['#3f9a46', '#378b3e']
const DEEP: [string, string] = ['#2f8a45', '#287a3c']
const WARM: [string, string] = ['#5a9e3a', '#4f9033']
const COOL: [string, string] = ['#38966a', '#30875e']

export const CLUBS: Record<string, Club> = {
  ARS: { main: '#db1f2d', second: '#f4f1e4', text: '#ffffff', mow: 'checks', roof: 'arch', grass: LUSH, banners: ['THE GUNNERS', 'NORTH BANK', 'CLOCK END'] },
  AVL: { main: '#6b1230', second: '#a6cdf0', text: '#ffffff', mow: 'stripes', roof: 'gable', grass: WARM, banners: ['THE VILLANS', 'HOLTE END', 'WITTON LANE'] },
  BOU: { main: '#d81e2c', second: '#17171d', text: '#ffffff', mow: 'wide', roof: 'flat', grass: LUSH, banners: ['THE CHERRIES', 'DEAN COURT', 'SOUTH COAST'] },
  BRE: { main: '#e01f2b', second: '#f4f1e4', text: '#ffffff', mow: 'diagonal', roof: 'saw', grass: DEEP, banners: ['THE BEES', 'WEST LONDON', 'HIVE NOISE'] },
  BHA: { main: '#1650d0', second: '#f4f1e4', text: '#ffffff', mow: 'hoops', roof: 'arch', grass: COOL, banners: ['THE SEAGULLS', 'SUSSEX BY THE SEA', 'NORTH STAND'] },
  CHE: { main: '#1d4dbf', second: '#f9cb3a', text: '#ffffff', mow: 'stripes', roof: 'truss', grass: DEEP, banners: ['THE BLUES', 'SHED END', 'MATTHEW HARDING'] },
  COV: { main: '#5bb4e6', second: '#f4f1e4', text: '#14162a', mow: 'wide', roof: 'flat', grass: WARM, banners: ['THE SKY BLUES', 'CITY OF COVENTRY', 'PLAY UP'] },
  CRY: { main: '#1f45b8', second: '#d8232a', text: '#ffffff', mow: 'diagonal', roof: 'mast', grass: LUSH, banners: ['THE EAGLES', 'HOLMESDALE END', 'SOUTH LONDON'] },
  EVE: { main: '#1338b4', second: '#f4f1e4', text: '#ffffff', mow: 'checks', roof: 'saw', grass: COOL, banners: ['THE TOFFEES', 'BRAMLEY MOORE DOCK', 'SOUTH STAND'] },
  FUL: { main: '#26262e', second: '#f4f1e4', text: '#ffffff', mow: 'stripes', roof: 'gable', grass: WARM, banners: ['THE COTTAGERS', 'HAMMERSMITH END', 'PUTNEY END'] },
  HUL: { main: '#f08a16', second: '#17171d', text: '#14162a', mow: 'diagonal', roof: 'arch', grass: DEEP, banners: ['THE TIGERS', 'EAST YORKSHIRE', 'HUMBER ROAR'] },
  IPS: { main: '#1f49b5', second: '#f4f1e4', text: '#ffffff', mow: 'checks', roof: 'truss', grass: LUSH, banners: ['THE TRACTOR BOYS', 'SIR BOBBY ROBSON', 'SUFFOLK'] },
  LEE: { main: '#1d428a', second: '#fbd43c', text: '#ffffff', mow: 'hoops', roof: 'truss', grass: DEEP, banners: ['THE WHITES', 'THE KOP', 'MARCHING ON'] },
  LIV: { main: '#c4122b', second: '#f6e27a', text: '#ffffff', mow: 'wide', roof: 'flat', grass: LUSH, banners: ['THE REDS', 'THE KOP', 'MERSEYSIDE'] },
  MCI: { main: '#86c5ea', second: '#1c214f', text: '#14162a', mow: 'diamonds', roof: 'mast', grass: COOL, banners: ['THE CITIZENS', 'BLUE MOON RISING', 'EAST MANCHESTER'] },
  MUN: { main: '#d5131f', second: '#17171d', text: '#ffffff', mow: 'stripes', roof: 'truss', grass: WARM, banners: ['THE RED DEVILS', 'STRETFORD END', 'THEATRE OF DREAMS'] },
  NEW: { main: '#22222a', second: '#f4f1e4', text: '#ffffff', mow: 'hoops', roof: 'mast', grass: DEEP, banners: ['THE MAGPIES', 'GALLOWGATE END', 'TYNESIDE'] },
  NFO: { main: '#d6101f', second: '#f4f1e4', text: '#ffffff', mow: 'diamonds', roof: 'flat', grass: WARM, banners: ['THE TRICKY TREES', 'TRENT END', 'BY THE RIVER'] },
  SUN: { main: '#e01b24', second: '#f4f1e4', text: '#ffffff', mow: 'wide', roof: 'arch', grass: COOL, banners: ['THE BLACK CATS', 'ROKER END', 'WEARSIDE'] },
  TOT: { main: '#1b2a63', second: '#f4f1e4', text: '#ffffff', mow: 'diamonds', roof: 'arch', grass: DEEP, banners: ['THE LILYWHITES', 'SOUTH STAND', 'N17'] },
}
