#!/usr/bin/env python3
"""Find each page of a live book in a new scan of the same printing and move its crop boxes over.

    rescan_boxes.py match LIVE SCAN OUT [--whole]   which new picture shows which half of a page
    rescan_boxes.py place LIVE SCAN OUT [--whole]   boxes in the coordinates of the joined leaf picture
    rescan_boxes.py also LIVE SCAN OUT [--whole]    the same for the other boxes OUT/also.jsonl lists
    rescan_boxes.py sheet LIVE SCAN OUT PAGE...     a check picture per page: old left, new right, boxes drawn

LIVE is what fetch_live_pages.py saved. SCAN holds the new pictures, one folder per volume, one
half-leaf per picture (`--whole`: one leaf per picture). A crop's id holds its page number, so a page
stays one page: the pictures of its right and left half are joined side by side into one leaf picture,
and boxes only change their coordinates. Nothing here touches the live site.
"""
from __future__ import annotations

import argparse
import json
import pickle
from pathlib import Path

import cv2
import numpy as np

cv2.setNumThreads(2)
DETECTOR = cv2.SIFT_create(2500, contrastThreshold=.02)
MATCHER = cv2.FlannBasedMatcher({'algorithm': 1, 'trees': 4}, {'checks': 48})
WIDTH = 900           # half-leaf width at which points are taken
SURE = 60             # agreeing points of one printing block; other leaves stay below 20
HEIGHT = 3200         # height of the joined leaf picture


def order(name: str) -> list:
    return [int(t) if t.isdigit() else t for t in name.replace('.', '/').replace(':', '/').split('/')]


def live(folder: Path) -> list[dict]:
    pages = {p['id']: p for p in map(json.loads, (folder / 'pages.jsonl').open())}
    return [pages[k] for k in sorted(pages, key=order)]


def picture(folder: Path, page: dict) -> Path:
    return folder / 'pictures' / (page['id'].replace(':', '_') + '.webp')


def halves(width: int, whole: bool) -> list[tuple[str, int, int]]:
    return [('w', 0, width)] if whole else [('r', int(width * .48), width), ('l', 0, int(width * .52))]


def points(grey: np.ndarray, width: int) -> tuple[np.ndarray, np.ndarray | None]:
    scale = width / grey.shape[1]
    small = cv2.createCLAHE(2, (8, 8)).apply(cv2.resize(grey, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA))
    keys, marks = DETECTOR.detectAndCompute(small, None)
    if marks is None:
        return np.zeros((0, 2), np.float32), None
    marks = np.sqrt(marks / (marks.sum(1, keepdims=True) + 1e-6)).astype(np.float32)
    return np.float32([k.pt for k in keys]) / scale, marks


def agree(a, b, reach: float) -> tuple[int, np.ndarray | None, np.ndarray | None, np.ndarray | None]:
    """Points of `a` found again in `b` under one plane transform."""
    if a[1] is None or b[1] is None or len(a[0]) < 20 or len(b[0]) < 20:
        return 0, None, None, None
    good = [m for m, *n in (p for p in MATCHER.knnMatch(a[1], b[1], k=2) if len(p) == 2) if m.distance < .8 * n[0].distance]
    if len(good) < 12:
        return 0, None, None, None
    p, q = a[0][[m.queryIdx for m in good]], b[0][[m.trainIdx for m in good]]
    plane, kept = cv2.findHomography(p, q, cv2.USAC_MAGSAC, reach)
    if plane is None:
        return 0, None, None, None
    kept = kept.ravel().astype(bool)
    turn = np.degrees(np.arctan2(plane[1, 0], plane[0, 0]))
    return (int(kept.sum()), plane, p[kept], q[kept]) if abs(turn) < 12 else (0, None, None, None)


def features(args) -> tuple[list, list]:
    store = args.out / 'points.pkl'
    if store.exists():
        return pickle.loads(store.read_bytes())
    old, new = [], []
    for page in live(args.live):
        grey = cv2.imread(str(picture(args.live, page)), cv2.IMREAD_GRAYSCALE)
        if grey is None:
            continue
        for side, left, right in halves(grey.shape[1], args.whole):
            at, marks = points(grey[:, left:right], WIDTH)
            old.append((page['id'], side, (at + [left, 0]).astype(np.float32), marks))
    for file in sorted(args.scan.glob('vol.*/*.jpg'), key=lambda f: order(str(f.relative_to(args.scan)))):
        grey = cv2.imread(str(file), cv2.IMREAD_REDUCED_GRAYSCALE_2)
        at, marks = points(grey, WIDTH)
        new.append((str(file.relative_to(args.scan)), None, (at * 2).astype(np.float32), marks))
        if len(new) % 100 == 0:
            print('read', len(new), flush=True)
    store.write_bytes(pickle.dumps((old, new)))
    return old, new


def match(args) -> None:
    old, new = features(args)
    print(len(old), 'halves', len(new), 'new pictures', flush=True)
    reach, found, last = 14, {}, (-1, -1)
    tried: dict[tuple[int, int], int] = {}
    hits: dict[tuple[int, int], tuple] = {}     # the search is partly random, so a hit is kept as it was found

    def score(i: int, j: int) -> int:
        if (i, j) not in tried:
            result = agree(old[i][2:], new[j][2:], reach)
            tried[i, j] = result[0]
            if result[0] >= SURE:
                hits[i, j] = result
        return tried[i, j]

    for i in range(len(old)):
        near, best = last[1] + i - last[0], (0, -1)
        # A leaf printed on thin paper shows its neighbour's text: a hit well below the book's usual count does not end the search.
        usual = sorted(n for n, _ in found.values())[len(found) // 2] / 2 if len(found) > 4 else np.inf
        # Until the first page is found the start is unknown: a scan may open with a long preface.
        for step in sorted(range(-12, 25) if found else range(-near, len(new) - near), key=abs):
            if 0 <= near + step < len(new):
                best = max(best, (score(i, near + step), near + step))
                if best[0] >= max(SURE, usual):
                    break
        if best[0] >= SURE:
            found[i], last = best, (i, best[1])
        if i % 100 == 0:
            print(i, old[i][:2], best, flush=True)
    # Out of its place a hit must be stronger, or a cover finds some endpaper.
    sure = max(SURE, sorted(n for n, _ in found.values())[len(found) // 2] / 4) if found else SURE
    for i in range(len(old)):       # leaves bound elsewhere, and whatever the walk lost
        if i not in found:
            taken = {j for _, j in found.values()}
            best = max(((score(i, j), j) for j in range(len(new)) if j not in taken), default=(0, -1))
            if best[0] >= sure:
                found[i] = best
    with (args.out / 'page-map.jsonl').open('w') as sink:
        for i, (page, side, at, _) in enumerate(old):
            row = {'page': page, 'half': side, 'points': len(at), 'new': None}
            if i in found:
                n, plane, p, q = hits[i, found[i][1]]
                row |= {'new': new[found[i][1]][0], 'agree': n, 'plane': plane.tolist(), 'from': p.round(1).tolist(), 'to': q.round(1).tolist()}
            sink.write(json.dumps(row) + '\n')
    used = {j for _, j in found.values()}
    (args.out / 'left-over.json').write_text(json.dumps({
        'old halves without a new picture': [old[i][:2] for i in range(len(old)) if i not in found],
        'new pictures without an old half': [new[j][0] for j in range(len(new)) if j not in used],
        'out of order': [(old[i][0], old[i][1], new[found[i][1]][0]) for i in found if i - 1 in found and found[i][1] < found[i - 1][1]],
    }, ensure_ascii=False, indent=1))
    print('matched', len(found), 'of', len(old), 'new pictures left', len(new) - len(used))


def carry(row: dict, corners: np.ndarray) -> np.ndarray:
    """Old coordinates in the new picture: the plane transform plus the paper's local bend."""
    p, q, plane = np.float64(row['from']), np.float64(row['to']), np.float64(row['plane'])
    flat = cv2.perspectiveTransform(p[None], plane)[0]
    at = cv2.perspectiveTransform(np.float64(corners)[None], plane)[0]
    gap = np.hypot(*(p - corners.mean(0)).T)
    near = np.argsort(gap)[:24]
    weight = np.exp(-(gap[near] / (gap[near].max() * .6 + 1e-6)) ** 2)
    bend = (q - flat)[near]
    middle = np.median(bend, 0)
    weight = weight * (np.hypot(*(bend - middle).T) < 12)
    return at + (np.average(bend, 0, weight) if weight.sum() > 0 else middle)


def leaves(args) -> dict[str, dict]:
    rows: dict[str, dict] = {}
    for row in map(json.loads, (args.out / 'page-map.jsonl').open()):
        rows.setdefault(row['page'], {})[row['half']] = row
    return rows


def join(args, sides: dict) -> tuple[np.ndarray, dict]:
    """The joined leaf picture, and for each half its scale, the shift of its coordinates, and its left and right edge there."""
    parts, places, x = [], {}, 0
    for side in ('w', 'l', 'r'):
        if side in sides and sides[side]['new']:
            image = cv2.imread(str(args.scan / sides[side]['new']))
            scale = HEIGHT / image.shape[0]
            part = cv2.resize(image, (round(image.shape[1] * scale), HEIGHT), interpolation=cv2.INTER_AREA)
            paper = np.flatnonzero(np.median(cv2.cvtColor(part, cv2.COLOR_BGR2GRAY), 0) > 70)    # the dark table beside the book
            left, right = (max(0, paper[0] - 12), paper[-1] + 13) if len(paper) > part.shape[1] / 2 else (0, part.shape[1])
            parts.append(part[:, left:right])
            places[side] = (scale, x - left, x, x + parts[-1].shape[1])
            x += parts[-1].shape[1]
    return np.hstack(parts), places


def ink(image: np.ndarray, size: int = 64) -> np.ndarray:
    grey = cv2.resize(image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY), (size, size), interpolation=cv2.INTER_AREA).astype(np.float32)
    grey = cv2.GaussianBlur(grey, (0, 0), 1.2)
    grey -= grey.mean()
    return grey / (np.linalg.norm(grey) + 1e-6)


def cut(image: np.ndarray, box: dict) -> np.ndarray:
    left, top = max(0, box['x']), max(0, box['y'])
    part = image[top:box['y'] + box['h'], left:box['x'] + box['w']]
    return part if part.size else np.zeros((2, 2, 3), np.uint8)


def put(box: dict, whole: bool, sides: dict, places: dict, old: np.ndarray, leaf: np.ndarray) -> tuple[dict | None, float | None]:
    """A box of the old picture in the joined leaf picture, and how alike both cuts are; None where its half has no new picture.

    The fold is not always in the middle, so a box near it is tried in both halves.
    """
    off = (box['x'] + box['w'] / 2) / old.shape[1] - .5
    tried = [(new, round(float((ink(cut(old, box)) * ink(cut(leaf, new))).sum()), 3))
             for side in ('w' if whole else 'rl' if abs(off) < .06 else 'r' if off > 0 else 'l')
             if side in places and (new := place(box, side, sides, places, leaf.shape))]
    best = max(tried, key=lambda t: t[1], default=(None, None))
    # With only one half in the new scan, a box near the fold may belong to the other: then the cuts must look alike.
    return best if len(tried) != 1 or whole or abs(off) >= .06 or best[1] >= .5 else (None, None)


def place(box: dict, side: str, sides: dict, places: dict, shape: tuple) -> dict | None:
    left, top, right, low = box['x'], box['y'], box['x'] + box['w'], box['y'] + box['h']
    at = carry(sides[side], np.float64([[left, top], [right, top], [right, low], [left, low]])) * places[side][0] + [places[side][1], 0]
    _, _, start, end = places[side]
    x, y = np.maximum((start, 0), np.floor(at.min(0)).astype(int))
    right, low = np.minimum((end, shape[0]), np.ceil(at.max(0)).astype(int))
    return {'x': int(x), 'y': int(y), 'w': int(right - x), 'h': int(low - y)} if right - x > 4 and low - y > 4 else None


def also(args) -> None:
    """Other boxes on the same pages (`also.jsonl`: page, box), such as those a crop had before, into `also-moved.jsonl`."""
    rows, wanted, lost = leaves(args), {}, 0
    for row in map(json.loads, (args.out / 'also.jsonl').open()):
        wanted.setdefault(row['page'], []).append(row['box'])
    with (args.out / 'also-moved.jsonl').open('w') as sink:
        for page in live(args.live):
            if page['id'] in wanted and any(side['new'] for side in rows.get(page['id'], {}).values()):
                leaf, places = join(args, rows[page['id']])
                old = cv2.imread(str(picture(args.live, page)))
                for box in wanted.pop(page['id']):
                    new, like = put(box, args.whole, rows[page['id']], places, old, leaf)
                    lost += new is None
                    sink.write(json.dumps({'page': page['id'], 'old': box, 'new': new, 'like': like}) + '\n')
    print(lost, 'boxes have no new place;', len(wanted), 'pages are not known or not in the new scan', *wanted)


def place_boxes(args) -> None:
    rows, counts, done = leaves(args), {'moved': 0, 'no picture': 0, 'weak': 0}, 0
    (args.out / 'leaves').mkdir(exist_ok=True)
    with (args.out / 'boxes.jsonl').open('w') as sink:
        for page in live(args.live):
            sides = rows.get(page['id'], {})
            old = cv2.imread(str(picture(args.live, page)))
            if old is None or not any(s['new'] for s in sides.values()):
                counts['no picture'] += len(page['units'])
                for unit in page['units']:
                    sink.write(json.dumps({'id': unit['id'], 'page': page['id'], 'old': unit['box'], 'new': None}) + '\n')
                continue
            leaf, places = join(args, sides)
            file = args.out / 'leaves' / picture(args.live, page).name
            cv2.imwrite(str(file), leaf, [cv2.IMWRITE_WEBP_QUALITY, 88])
            for unit in page['units']:
                box = unit['box']
                entry = {'id': unit['id'], 'page': page['id'], 'character': unit['character'], 'state': unit['state'], 'old': box, 'new': None}
                new, like = put(box, args.whole, sides, places, old, leaf)
                if new:
                    entry |= {'new': new, 'like': like}
                counts['moved' if entry['new'] else 'no picture'] += 1
                counts['weak'] += entry.get('like', 1) < .5
                sink.write(json.dumps(entry, ensure_ascii=False) + '\n')
            done += 1
            if done % 50 == 0:
                print(done, page['id'], counts, flush=True)
    print(counts)


def sheet(args) -> None:
    boxes: dict[str, list] = {}
    for row in map(json.loads, (args.out / 'boxes.jsonl').open()):
        boxes.setdefault(row['page'], []).append(row)
    (args.out / 'sheets').mkdir(exist_ok=True)
    for page in live(args.live):
        if page['id'] not in args.pages:
            continue
        name = picture(args.live, page).name
        pair = []
        for file, key in ((picture(args.live, page), 'old'), (args.out / 'leaves' / name, 'new')):
            image = cv2.imread(str(file))
            for row in boxes[page['id']]:
                if row[key]:
                    b = row[key]
                    colour = (0, 0, 230) if row.get('like', 1) < .5 else (200, 120, 0) if row['state'] == 'pending' else (0, 150, 0)
                    cv2.rectangle(image, (b['x'], b['y']), (b['x'] + b['w'], b['y'] + b['h']), colour, max(1, image.shape[0] // 700))
            pair.append(cv2.resize(image, (round(image.shape[1] * 1500 / image.shape[0]), 1500), interpolation=cv2.INTER_AREA))
        cv2.imwrite(str(args.out / 'sheets' / (Path(name).stem + '.jpg')), np.hstack(pair), [cv2.IMWRITE_JPEG_QUALITY, 85])


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('step', choices=('match', 'place', 'also', 'sheet'))
    parser.add_argument('live', type=Path)
    parser.add_argument('scan', type=Path)
    parser.add_argument('out', type=Path)
    parser.add_argument('pages', nargs='*')
    parser.add_argument('--whole', action='store_true', help='each new picture shows a whole leaf')
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    {'match': match, 'place': place_boxes, 'also': also, 'sheet': sheet}[args.step](args)


if __name__ == '__main__':
    main()
