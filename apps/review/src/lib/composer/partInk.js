// Which ink of a drawing belongs to which part of its description. The composer often draws several
// parts as one outline (⿱七木 cut whole from 𮌒) and does not say which it drew. Its pieces are matched
// to runs of leaves first; within a run, a whole contour belongs to the leaf whose box it mostly lies
// in, and a counter goes with the contour around it.
import { parsePath } from 'han-compose/src/document-path.js'

const STEPS = 6

/** The closed contours of a path, each with its text and points along it, or none where the path cannot be read. */
function contours(d) {
  return (d.match(/M[^M]*/g) ?? []).map(text => {
    const points = []
    let from = null
    const line = (a, b) => { for (let i = 1; i <= STEPS; i++) points.push([a[0] + (b[0] - a[0]) * i / STEPS, a[1] + (b[1] - a[1]) * i / STEPS]) }
    for (const s of parsePath(text).segments) {
      if (s.type === 'M') from = s.p
      else if (s.type === 'L') { line(from, s.p); from = s.p }
      else if (s.type === 'Z') line(from, s.start)
      else {
        const hull = s.type === 'Q' ? [s.p, s.c, s.end] : [s.p, s.c1, s.c2, s.end]
        for (let i = 1; i <= STEPS; i++) {
          let row = hull
          while (row.length > 1) row = row.slice(1).map((b, k) => [0, 1].map(j => row[k][j] + (b[j] - row[k][j]) * i / STEPS))
          points.push(row[0])
        }
        from = s.end
      }
    }
    return { text, points }
  }).filter(({ points }) => points.length)
}

const area = points => points.reduce((sum, [x, y], i) => {
  const [a, b] = points[(i + 1) % points.length]
  return sum + x * b - a * y
}, 0) / 2
const covers = (points, [x, y]) => points.reduce((inside, [xi, yi], i) => {
  const [xj, yj] = points[(i || points.length) - 1]
  return (yi > y) !== (yj > y) && x < (xj - xi) * (y - yi) / (yj - yi) + xi ? !inside : inside
}, false)

const size = ([, , w, h]) => w * h
const union = boxes => {
  const x = Math.min(...boxes.map(b => b[0])), y = Math.min(...boxes.map(b => b[1]))
  return [x, y, Math.max(...boxes.map(b => b[0] + b[2])) - x, Math.max(...boxes.map(b => b[1] + b[3])) - y]
}
/** How far apart the sides of two boxes stand. */
const apart = ([x, y, w, h], [a, b, c, d]) => Math.abs(x - a) + Math.abs(y - b) + Math.abs(x + w - a - c) + Math.abs(y + h - b - d)
const boxOf = points => {
  const xs = points.map(p => p[0]), ys = points.map(p => p[1]), x = Math.min(...xs), y = Math.min(...ys)
  return [x, y, Math.max(...xs) - x, Math.max(...ys) - y]
}

/** What leaving a piece or a leaf without its other costs: more than a poor fit, less than an absurd one. */
const ALONE = 1200

/** Boxes no farther apart than this are one box. */
const SAME = 40

/**
 * The leaves each piece draws. Both stand in reading order, and a piece draws one leaf or several in a
 * row, or several pieces one leaf: the pairing whose boxes agree best is taken.
 */
function runs(pieces, boxes) {
  const n = pieces.length, m = boxes.length
  const best = Array.from({ length: n + 1 }, () => Array(m + 1).fill(null))
  best[0][0] = { cost: 0 }
  const reach = (i, j, cost, from, take, leaves) => { if (!best[i][j] || cost < best[i][j].cost) best[i][j] = { cost, from, take, leaves } }
  for (let i = 0; i <= n; i++) for (let j = 0; j <= m; j++) {
    const at = best[i][j]
    if (!at) continue
    if (i < n) reach(i + 1, j, at.cost + ALONE, [i, j], 1, 0)
    if (j < m) reach(i, j + 1, at.cost + ALONE, [i, j], 0, 1)
    if (i === n) continue
    for (let k = 1; j + k <= m; k++) reach(i + 1, j + k, at.cost + apart(pieces[i].box, union(boxes.slice(j, j + k))), [i, j], 1, k)
    if (j < m) for (let k = 2; i + k <= n; k++) reach(i + k, j + 1, at.cost + apart(union(pieces.slice(i, i + k).map(p => p.box)), boxes[j]), [i, j], k, 1)
  }
  const out = pieces.map(() => [])
  for (let i = n, j = m; i || j;) {
    const { from, take, leaves } = best[i][j]
    for (let p = from[0]; p < from[0] + take; p++) out[p] = Array.from({ length: leaves }, (_, k) => from[1] + k)
    ;[i, j] = from
  }
  return out
}

/** Whether a box stands inside another, give or take what the layout may be off by. */
const inside = ([x, y, w, h], [a, b, c, d]) => x >= a - SAME && y >= b - SAME && x + w <= a + c + SAME && y + h <= b + d + SAME && w * h < c * d

const side = ([ax, ay], [bx, by], [cx, cy]) => Math.sign((bx - ax) * (cy - ay) - (by - ay) * (cx - ax))
const cross = (a, b) => a.some((p, i) => { const q = a[(i + 1) % a.length]
  return b.some((r, k) => { const s = b[(k + 1) % b.length]
    return side(p, q, r) !== side(p, q, s) && side(r, s, p) !== side(r, s, q) }) })
/** Whether the ink of two shapes, each an outer contour with the holes in it, meets: an outline of one crosses an
 *  outline of the other, or one lies in the other and in none of its holes. */
function meets(a, b) {
  const within = (point, { points, holes }) => covers(points, point) && !holes.some(hole => covers(hole, point))
  return within(a.points[0], b) || within(b.points[0], a)
    || [a.points, ...a.holes].some(one => [b.points, ...b.holes].some(other => cross(one, other)))
}
/** The box with `room` more on every side. */
const grown = ([x, y, w, h], room) => [x - room, y - room, w + 2 * room, h + 2 * room]

/** The leaf of `among` each contour belongs to. Between boxes that hold a contour about
 *  equally the smaller has it; parts laid over each other in one box (⿻) cannot be told apart, and -1 is answered.
 *  A leaf set in another (亶 in ⿺走亶) may be drawn a little past the box the layout gives it: a contour about its
 *  edge goes with the contours it meets, and one that meets none is the inner leaf's while it stands near its box. */
function owners(all, boxes, among) {
  if (among.length === 1) return all.map(() => among[0])
  const areas = all.map(({ points }) => area(points))
  // Outer contours all turn the way the largest one does.
  const turn = Math.sign(areas.reduce((most, a) => Math.abs(a) > Math.abs(most) ? a : most, 0))
  const nested = new Set(among.filter(leaf => among.some(other => other !== leaf && inside(boxes[leaf], boxes[other]))))
  // The leaf each contour falls to when the boxes of nested leaves have `room` more on every side.
  const share = (points, [x, y, w, h]) => points.filter(([a, b]) => a >= x && a <= x + w && b >= y && b <= y + h).length / points.length
  const assign = room => all.map(({ points }) => {
    const shares = among.map(leaf => share(points, grown(boxes[leaf], nested.has(leaf) ? room : 0)))
    // Of two leaves beside each other, the one whose own box holds more of the contour has it.
    const closer = (a, b) => !room || inside(boxes[a], boxes[b]) || inside(boxes[b], boxes[a]) ? 0 : share(points, boxes[a]) - share(points, boxes[b])
    const most = Math.max(...shares), box = boxOf(points)
    if (!most) return among.reduce((a, b) => apart(boxes[b], box) < apart(boxes[a], box) ? b : a)
    const leaf = among.filter((_, i) => shares[i] >= most * 0.75).reduce((a, b) => (closer(b, a) || size(boxes[a]) - size(boxes[b])) > 0 ? b : a)
    return among.some(other => other !== leaf && apart(boxes[other], boxes[leaf]) < SAME) ? -1 : leaf
  })
  const [tight, near, wide] = nested.size ? [0, SAME, 2 * SAME].map(assign) : [assign(0)]
  const own = [...tight], outer = all.map((_, i) => i).filter(i => Math.sign(areas[i]) === turn)
  // The outer contour each counter stands in, or -1.
  const host = all.map(({ points }, i) => outer.includes(i) ? -1 : outer.filter(k => Math.abs(areas[k]) > Math.abs(areas[i]) && covers(all[k].points, points[0]))
    .reduce((a, b) => a < 0 || Math.abs(areas[b]) < Math.abs(areas[a]) ? b : a, -1))
  const shapes = all.map(({ points }, i) => ({ points, holes: all.filter((_, k) => host[k] === i).map(hole => hole.points) }))
  let open = nested.size ? outer.filter(i => tight[i] !== wide[i]) : []
  for (let left = -1; open.length && open.length !== left;) {
    left = open.length
    const told = open.flatMap(i => {
      const met = [...new Set(outer.filter(k => !open.includes(k) && meets(shapes[i], shapes[k])).map(k => own[k]))]
      return met.length === 1 ? [[i, met[0]]] : []
    })
    for (const [i, leaf] of told) own[i] = leaf
    open = open.filter(i => !told.some(([k]) => k === i))
  }
  // Strokes left that meet one another go together, to the leaf one of them stands near.
  while (open.length) {
    const group = [open.shift()]
    for (const i of group) { group.push(...open.filter(k => meets(shapes[i], shapes[k]))); open = open.filter(k => !group.includes(k)) }
    const found = [...new Set(group.filter(i => near[i] !== tight[i]).map(i => near[i]))]
    for (const i of group) own[i] = found.length === 1 ? found[0] : near[i]
  }
  return all.map((_, i) => own[host[i] < 0 ? i : host[i]])
}

/**
 * The ink of each leaf: a map of leaf position to path text. `pieces` are the parts of the composer's drawing,
 * `leaves` its sketch (`{ box, empty }`). With `final`, the path of a stored drawing of the same description, the
 * text is taken from that path, each of its contours going where the nearest one of the composer's goes.
 */
export function inkByLeaf(pieces, leaves, final = null) {
  const ink = new Map()
  const filled = leaves.map((leaf, i) => ({ box: leaf.box, i })).filter(({ i }) => !leaves[i].empty)
  const drawn = pieces.filter(piece => !piece.operandOnly && piece.d)
  if (!drawn.length || !filled.length) return ink
  const boxes = filled.map(leaf => leaf.box)
  let placed, stored
  try {
    placed = runs(drawn, boxes).flatMap((among, p) => {
      if (drawn[p].cut || !among.length) return []
      const all = contours(drawn[p].d), own = owners(all, boxes, among)
      return all.map((contour, i) => ({ ...contour, leaf: filled[own[i]]?.i ?? -1 }))
    })
    stored = final === null ? placed : contours(final).map(contour => ({ ...contour, box: boxOf(contour.points) }))
  } catch { return ink }
  if (!placed.length) return ink
  if (final !== null) {
    const known = placed.map(contour => ({ leaf: contour.leaf, box: boxOf(contour.points) }))
    for (const contour of stored) contour.leaf = known.reduce((a, b) => apart(b.box, contour.box) < apart(a.box, contour.box) ? b : a).leaf
  }
  for (const { text, leaf } of stored) if (leaf >= 0) ink.set(leaf, (ink.get(leaf) ?? '') + text)
  return ink
}
