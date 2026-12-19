"""Fit a passive tree to a template: start from a tree (for instance a ladder character's), keep the part that connects
to the class start, path to the notables it wanted but could not reach on its own (those allocated through Thread of
Hope, Impossible Escape or cluster jewels), and spend what is left on the nearest maximum Life nodes.

    python treefit.py --pob <evryBuild> --class Ranger --ascendancy Deadeye --nodes 1461,2185,... \
        [--masteries "{3571,64875},..."] [--want "Heartseeker,Lethality"] [--drop "Herbalism"] [--points 123]

Prints the Spec attributes for templates/<template>.xml: nodes and masteryEffects, with what was dropped and added.
The ascendancy keeps the given nodes of that ascendancy (up to 8 points); a second ascendancy (a bloodline) is dropped.
"""
import argparse
import collections
import re
from pathlib import Path


def load_tree(pob, version):
    text = (Path(pob) / "TreeData" / version / "tree.lua").read_text(encoding="utf-8")
    nodes = {}
    for m in re.finditer(r'\n        \[(\d+)\]= \{(.*?)\n        \}', text, re.S):
        nid, body = int(m.group(1)), m.group(2)

        def field(key):
            f = re.search(r'\["%s"\]= "([^"]*)"' % key, body)
            return f.group(1) if f else None

        def ids(key):
            f = re.search(r'\["%s"\]= \{([^}]*)\}' % key, body)
            return [int(x) for x in re.findall(r'(\d+)', f.group(1))] if f else []

        stats = re.search(r'\["stats"\]= \{(.*?)\}', body, re.S)
        nodes[nid] = {
            "name": field("name") or "?", "asc": field("ascendancyName"),
            "edges": ids("out") + ids("in"), "stats": re.findall(r'"([^"]*)"', stats.group(1)) if stats else [],
            "start": '["classStartIndex"]' in body, "ascStart": '["isAscendancyStart"]= true' in body,
            "notable": '["isNotable"]= true' in body, "keystone": '["isKeystone"]= true' in body,
            "mastery": '["isMastery"]= true' in body, "jewel": '["isJewelSocket"]= true' in body,
            "proxy": '["isProxy"]= true' in body, "group": re.search(r'\["group"\]= (\d+)', body).group(1)
            if '["group"]' in body else None,
        }
    adj = collections.defaultdict(set)
    for nid, n in nodes.items():
        for o in n["edges"]:
            if o in nodes:
                adj[nid].add(o)
                adj[o].add(nid)
    return nodes, adj


def fit(nodes, adj, cls, ascendancy, wanted_nodes, masteries, want, drop, points):
    # the tree names two class starts by number (Shadow "SIX", Scion "Seven"), the others by class
    start_name = {"SHADOW": "SIX", "SCION": "SEVEN"}.get(cls.upper(), cls.upper())
    start = next(n for n, d in nodes.items() if d["start"] and d["name"].upper() == start_name)
    asc_start = next(n for n, d in nodes.items() if d["ascStart"] and d["asc"] == ascendancy)

    def walkable(n):  # a main-tree node a path may use
        d = nodes[n]
        return not (d["asc"] or d["start"] or d["mastery"] or d["proxy"])

    drop_ids = {n for n in wanted_nodes if nodes.get(n, {}).get("name") in drop}
    main_wanted = {n for n in wanted_nodes if n in nodes and walkable(n) and n not in drop_ids}
    kept, todo = set(), [start]
    while todo:
        for o in adj[todo.pop()]:
            if o in main_wanted and o not in kept:
                kept.add(o)
                todo.append(o)
    targets = [n for n in main_wanted - kept if nodes[n]["notable"] or nodes[n]["keystone"]]
    targets += [n for n, d in nodes.items() if d["name"] in want and walkable(n) and n not in kept]

    def mastery_cost():
        return sum(1 for m, _ in masteries if m in nodes and any(o in kept for o in adj[m]))

    def path_to(goal_test):
        """Shortest run of new nodes from the allocated tree to the first node passing goal_test."""
        prev = {n: None for n in kept | {start}}
        queue = collections.deque(prev)
        while queue:
            n = queue.popleft()
            if n not in kept and n != start and goal_test(n):
                path = []
                while n not in kept and n != start:
                    path.append(n)
                    n = prev[n]
                return path
            for o in adj[n]:
                if o not in prev and walkable(o):
                    prev[o] = n
                    queue.append(o)
        return None

    added = []
    while targets:
        paths = [(p, t) for t in targets if (p := path_to(lambda n, t=t: n == t))]
        if not paths:
            break
        path, target = min(paths, key=lambda pt: len(pt[0]))
        if len(kept) + len(path) + mastery_cost() > points:
            break
        kept.update(path)
        added.append((nodes[target]["name"], len(path)))
        targets.remove(target)
    unreached = [nodes[t]["name"] for t in targets]

    def is_life(n):
        return any(re.search(r"increased maximum Life|to maximum Life", s) for s in nodes[n]["stats"])

    life = 0
    while len(kept) + mastery_cost() < points:
        path = path_to(is_life)
        if not path or len(kept) + len(path) + mastery_cost() > points:
            path = path_to(lambda n: True)
            if not path:
                break
        kept.update(path)
        life += len(path)
    while len(kept) + mastery_cost() > points:  # a mastery the last path opened can tip it over
        leaf = next(n for n in kept if sum(1 for o in adj[n] if o in kept or o == start) == 1
                    and not (nodes[n]["notable"] or nodes[n]["keystone"]))
        kept.discard(leaf)

    asc_kept, todo = set(), [asc_start]
    while todo:
        for o in adj[todo.pop()]:
            if o in wanted_nodes and nodes[o]["asc"] == ascendancy and o not in asc_kept:
                asc_kept.add(o)
                todo.append(o)
    mastery_kept = [(m, e) for m, e in masteries if m in nodes and any(o in kept for o in adj[m])]
    all_nodes = sorted(kept | asc_kept | {start, asc_start} | {m for m, _ in mastery_kept})
    return {
        "nodes": all_nodes, "masteries": mastery_kept, "points": len(kept) + len(mastery_kept),
        "ascendancy_points": len(asc_kept - {asc_start}), "dropped": sorted(nodes[n]["name"] for n in set(wanted_nodes) & set(nodes)
                                                              if n not in all_nodes and not nodes[n]["start"]),
        "added": added, "unreached": unreached, "life_fill": life,
    }


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pob", required=True)
    ap.add_argument("--tree", default="3_29")
    ap.add_argument("--class", dest="cls", required=True)
    ap.add_argument("--ascendancy", required=True)
    ap.add_argument("--nodes", required=True, help="comma-separated node ids, or @file")
    ap.add_argument("--masteries", default="")
    ap.add_argument("--want", default="", help="comma-separated node names to path to as well")
    ap.add_argument("--drop", default="", help="comma-separated node names to leave out")
    ap.add_argument("--points", type=int, default=123, help="main-tree points, masteries included (level 100: 123)")
    a = ap.parse_args()
    raw = Path(a.nodes[1:]).read_text() if a.nodes.startswith("@") else a.nodes
    wanted = [int(x) for x in raw.replace("\n", "").split(",") if x.strip()]
    masteries = [tuple(map(int, p)) for p in re.findall(r"\{(\d+),(\d+)\}", a.masteries)]
    nodes, adj = load_tree(a.pob, a.tree)
    r = fit(nodes, adj, a.cls, a.ascendancy, wanted, masteries, set(filter(None, a.want.split(","))),
            set(filter(None, a.drop.split(","))), a.points)
    print(f"points {r['points']} (masteries {len(r['masteries'])}), ascendancy {r['ascendancy_points']}, "
          f"life fill {r['life_fill']}")
    print("added:", r["added"])
    print("unreached:", r["unreached"])
    print("dropped:", r["dropped"])
    print(f'nodes="{",".join(map(str, r["nodes"]))}"')
    print(f'masteryEffects="{",".join("{%d,%d}" % me for me in r["masteries"])}"')


if __name__ == "__main__":
    main()
