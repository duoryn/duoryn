// Writes the tables of upper and lower case into src/core/text.duo, from the Unicode data of Bun:
//     bun scripts/letters.ts          writes them
//     bun scripts/letters.ts --check  only tells whether they are up to date
// A number is written with the 64 characters from "0" on, the largest digit first.
import { readFileSync, writeFileSync } from 'node:fs'

const all: number[] = []
for (let c = 128; c < 0x110000; c++) if (c < 0xd800 || c > 0xdfff) all.push(c)
const digits = (n: number, size: number): string => {
  if (n < 0 || n >= 64 ** size) throw new Error(`${n} does not fit ${size} digits`)
  return size === 0 ? '' : digits(Math.floor(n / 64), size - 1) + String.fromCharCode(48 + (n % 64))
}
const points = (text: string) => [...text].map((c) => c.codePointAt(0) as number)

// Letters that change by the same distance, each one or every second one: first, 2 * length + step, distance.
function runs(change: (text: string) => string): string {
  const found: number[][] = []
  for (const c of all) {
    const to = points(change(String.fromCodePoint(c)))
    if (to.length > 1 || to[0] === c) continue
    const [last, far] = [found.at(-1), to[0] - c]
    const step = last ? c - last[1] : 0
    if (last && last[3] === far && (last[2] === 0 ? step < 3 : step === last[2])) [last[1], last[2]] = [c, step]
    else found.push([c, c, 0, far])
  }
  return found.map(([a, b, step, far]) => digits(a, 3) + digits(2 * (b - a) + (step === 2 ? 1 : 0), 2) + digits(far + 131072, 3)).join('')
}

// Letters that become two or three: the letter and these, 0 for none.
const several = (change: (text: string) => string) =>
  all.map((c) => [c, ...points(change(String.fromCodePoint(c)))]).filter((p) => p.length > 2)
    .map((p) => [...p, 0].slice(0, 4).map((n) => digits(n, 3)).join('')).join('')

// The characters of a class: first, length - 1.
function ranges(kind: (c: string) => boolean): string {
  const found: number[][] = []
  for (let c = 0; c < 0x110000; c++) {
    if ((c >= 0xd800 && c <= 0xdfff) || !kind(String.fromCodePoint(c))) continue
    const last = found.at(-1)
    if (last && last[1] === c - 1) last[1] = c
    else found.push([c, c])
  }
  return found.map(([a, b]) => digits(a, 4) + digits(b - a, 2)).join('')
}

const upper = (text: string) => text.toUpperCase()
const lower = (text: string) => text.toLowerCase()
// What stands before a sigma decides about its form: a cased letter, or a quiet character behind one.
const cased = (c: string) => lower(`${c}Σ`).endsWith('ς')
const quiet = (c: string) => !cased(c) && lower(`a${c}Σ`).endsWith('ς')
const tables = { __upperRuns: runs(upper), __upperParts: several(upper), __lowerRuns: runs(lower), __lowerParts: several(lower), __casedRanges: ranges(cased), __quietRanges: ranges(quiet) }
const file = new URL('../src/core/text.duo', import.meta.url)
const source = readFileSync(file, 'utf8')
const [begin, end] = ['// Unicode, written by scripts/letters.ts.\n', '// The end of these tables.\n']
if (source.split(begin).length !== 2 || source.split(end).length !== 2) throw new Error('src/core/text.duo has no place for the tables')
const lines = Object.entries(tables).map(([name, table]) => `fn ${name}() -> Int { return ${JSON.stringify(table)} }\n`)
const next = source.split(begin)[0] + begin + lines.join('') + end + source.split(end)[1]
if (process.argv[2] === '--check') {
  if (next !== source) throw new Error(`the tables differ from Unicode ${process.versions.unicode}: bun scripts/letters.ts`)
} else writeFileSync(file, next)
console.log(`Unicode ${process.versions.unicode}, ${Object.entries(tables).map(([name, table]) => `${name} ${table.length}`).join(', ')}`)
