"""How far the folder graph is from a tree: CCD and NCCD over the reads reads.py sees.

CCD (cumulative component dependency) is, for each top-level folder, itself plus every folder it reaches,
summed: what a test of each folder brings along. NCCD is CCD over the CCD of a balanced binary tree with as
many folders, (N+1)*log2(N+1) - N. About 1.0 is a tree, under it is flatter, over it is more tangled, and a
cycle costs most: every folder on it brings all the others.
Lakos, Large-Scale C++ Software Design (1996), chapter 4; a folder stands in for his component.
Every top-level folder counts, and `.` is the files at the checkout root. Nothing is stored: compare a run
on a branch with a run on main.

python3 -B tests/repo/nccd.py        the measure, each cycle with the cheapest way out of it, and the links
                                     whose removal lowers CCD most
python3 -B tests/repo/nccd.py A B    the reads behind the link from folder A to folder B
"""

import collections
import math
import sys
from collections.abc import Iterable, Mapping

import reads

Graph = Mapping[str, set[str]]


def graph(crossings: Iterable[tuple[str, str]]) -> tuple[dict[str, set[str]], dict[tuple[str, str], int]]:
    """Each folder's direct links, and how many reads stand behind each link."""
    links: dict[str, set[str]] = collections.defaultdict(set)
    weight: collections.Counter[tuple[str, str]] = collections.Counter()
    for src, path in crossings:
        links[reads.folder(src)].add(reads.folder(path))
        weight[(reads.folder(src), reads.folder(path))] += 1
    return dict(links), dict(weight)


def reach(node: str, links: Graph) -> set[str]:
    """Every folder `node` reads, directly or through another."""
    seen: set[str] = set()
    stack = [node]
    while stack:
        for nxt in links.get(stack.pop(), ()):
            if nxt not in seen:
                seen.add(nxt)
                stack.append(nxt)
    return seen


def ccd(links: Graph, nodes: list[str]) -> int:
    return sum(len(reach(node, links) | {node}) for node in nodes)


def tree_ccd(count: int) -> float:
    """The CCD of a balanced binary tree of `count` nodes."""
    return (count + 1) * math.log2(count + 1) - count


def cycles(links: Graph, nodes: list[str]) -> list[list[str]]:
    """Each set of folders that all reach one another, sorted."""
    reached = {node: reach(node, links) for node in nodes}
    rings = {tuple(sorted(m for m in reached[n] if n in reached[m])) for n in nodes if n in reached[n]}
    return [list(ring) for ring in sorted(rings)]


def cuts(links: Graph, nodes: list[str]) -> dict[tuple[str, str], int]:
    """For each link, how far CCD falls when that link alone is removed."""
    total = ccd(links, nodes)
    return {(a, b): total - ccd({**links, a: links[a] - {b}}, nodes) for a in links for b in links[a]}


def way_out(ring: list[str], weight: Mapping[tuple[str, str], int]) -> tuple[list[str], list[tuple[str, str]]]:
    """The cheapest way out of a cycle: an order of its folders, top first, and the links that point up it,
    picked so that the fewest reads stand behind those links. Exact, over every subset of the cycle, so
    it is quick up to about 18 folders."""
    size = len(ring)
    into = [[weight.get((ring[low], ring[high]), 0) for low in range(size)] for high in range(size)]
    # Per set of folders already placed at the bottom: the fewest reads pointing up, and the last one placed.
    best = [(0, -1)] + [(sys.maxsize, -1)] * ((1 << size) - 1)
    for placed in range(1 << size):
        below = [low for low in range(size) if placed >> low & 1]
        for high in range(size):
            if not placed >> high & 1:
                cost = best[placed][0] + sum(into[high][low] for low in below)
                if cost < best[placed | 1 << high][0]:
                    best[placed | 1 << high] = (cost, high)
    order, placed = [], (1 << size) - 1
    while placed:
        order.append(ring[best[placed][1]])
        placed ^= 1 << best[placed][1]
    rank = {name: at for at, name in enumerate(order)}
    return order, sorted((a, b) for a, b in weight if a in rank and b in rank and rank[a] > rank[b])


def main(argv: list[str]) -> int:
    crossings = reads.crossings()
    if argv:
        print("".join(f"{src} -> {path}\n" for src, path in crossings
                      if [reads.folder(src), reads.folder(path)] == argv[:2]), end="")
        return 0
    links, weight = graph(crossings)
    nodes = sorted({reads.folder(path) for path in reads.TRACKED})
    total, tree = ccd(links, nodes), tree_ccd(len(nodes))
    print(f"folders {len(nodes)}, links {len(weight)} (a tree has {len(nodes) - 1})")
    print(f"CCD {total}, balanced binary tree {tree:.0f}, NCCD {total / tree:.2f}")
    for ring in cycles(links, nodes):
        order, up = way_out(ring, weight)
        freed = ccd({a: {b for b in links[a] if (a, b) not in up} for a in links}, nodes)
        print(f"cycle of {len(ring)}: {' '.join(ring)}")
        print(f"  out of it by moving {sum(weight[link] for link in up)} reads, for CCD {freed} and NCCD {freed / tree:.2f};"
              " the links that point up this order:")
        print(f"  {' > '.join(order)}")
        print("".join(f"    {a} -> {b}  ({weight[(a, b)]})\n" for a, b in sorted(up, key=lambda link: -weight[link])), end="")
    pairs = sorted(f"{a}-{b}" for a, b in weight if a < b and (b, a) in weight)
    print(f"two-way pairs {len(pairs)}: {' '.join(pairs)}")
    print("children: " + ", ".join(f"{a} {len(links[a])}" for a in sorted(links, key=lambda a: (-len(links[a]), a))))
    print("CCD drop from cutting one link (drop, link, reads behind it):")
    drops = cuts(links, nodes)
    for a, b in sorted(drops, key=lambda link: (-drops[link], weight[link], link))[:10]:
        print(f"  {drops[(a, b)]:3d}  {a} -> {b}  ({weight[(a, b)]})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
