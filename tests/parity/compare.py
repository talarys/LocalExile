"""Compare LocalExile's character sheet (probe dump) with Path of Building's phase 1 numbers.

Usage: compare.py --pob <pob json> --server <probe dump json> --mapping mapping.json [--build NAME]
Library use: compare_build(pob_numbers, server_dump, mapping) -> list of rows.
Each row: {key, status: match|mismatch|missing, pob, server, diff, stat}.
"""
import argparse
import json
import math
import sys
from pathlib import Path

TRANSFORMS = {
    "identity": lambda v: v,
    "pct_to_multiplier": lambda v: 1 + v / 100,
    "per_minute_to_second": lambda v: v / 60,
}


def regeneration(entry, values):
    """Per second: (flat per minute + percent of the pool per minute) / 60, scaled by the increases."""
    flat = values.get(entry["flat"], 0)
    pct = values.get(entry["percent"], 0) * values.get(entry["pool"], 0) / 100
    return (flat + pct) / 60 * (1 + values.get(entry["increased"], 0) / 100)


def server_values(dump):
    """Stat name -> value from a probe dump ({stats: [{id, name, value}]})."""
    return {s["name"]: s["value"] for s in dump.get("stats", [])}


def within_tolerance(pob, server):
    if float(pob).is_integer() and float(server).is_integer():
        return pob == server
    return math.isclose(pob, server, rel_tol=0.005, abs_tol=0.1)


REQUIREMENT_STATS = (("Str", "strength"), ("Dex", "dexterity"), ("Int", "intelligence"))


def requirement_problems(expected, dump):
    """The attributes the build's items and gems need (Path of Building's ReqStr/ReqDex/ReqInt, in expected's
    "requirements") that the character does not have, as "Str 111 > 32" (needed > has). The game disables an item whose
    requirements are not met, so such a build is not compared. Empty when the requirements are met."""
    needed = expected.get("requirements") or {}
    values = server_values(dump)
    problems = []
    for attr, stat in REQUIREMENT_STATS:
        need, have = needed.get(attr) or 0, values.get(stat, 0)
        if need > have:
            problems.append(f"{attr} {need} > {have}")
    return problems


def compare_build(pob_numbers, dump, mapping):
    values = server_values(dump)
    rows = []
    for key, pob in pob_numbers.items():
        if key.startswith("_") or key not in mapping:
            continue
        entry = mapping[key]
        if "derived" in entry:
            stat = "derived:" + entry["derived"]
            values[stat] = dump.get("derived", {}).get(entry["derived"], values.get(stat))
            if values[stat] is None:
                del values[stat]
        else:
            stat = entry.get("stat")
        if pob is None:
            rows.append({"key": key, "status": "skipped", "pob": None, "server": None, "diff": None, "stat": stat})
            continue
        if stat is None or stat not in values:
            rows.append({"key": key, "status": "missing", "pob": pob, "server": None, "diff": None, "stat": stat})
            continue
        if entry.get("transform") == "regeneration":
            server = regeneration(entry, values)
        else:
            server = TRANSFORMS[entry.get("transform", "identity")](values[stat])
        status = "match" if within_tolerance(pob, server) else "mismatch"
        rows.append({"key": key, "status": status, "pob": pob, "server": server,
                     "diff": server - pob, "stat": stat})
    return rows


DAMAGE_TYPES = ("Physical", "Fire", "Cold", "Lightning", "Chaos")
DAMAGE_TOLERANCE = 0.01  # relative: the server's hit is deterministic, so this only absorbs rounding
AVOIDANCE_SIGMAS = 3  # a chance is in tolerance within this many standard errors of the sample's share


def within_share(share, chance, n):
    """Whether an observed share of n trials is within AVOIDANCE_SIGMAS standard errors of the expected chance."""
    if n == 0:
        return False
    se = math.sqrt(chance * (1 - chance) / n)
    return abs(share - chance) <= AVOIDANCE_SIGMAS * se + 1e-12


def compare_damage(defence, taken):
    """Damage taken from the standard enemy hit (Path of Building's defence section) against the server's hit-taken run.

    Rows: one per damage type (the average taken per landed hit, within 1%), then the avoidance chances (the melee evade
    share of all hits and the block share of the hits that were not evaded, within AVOIDANCE_SIGMAS standard errors of the
    Path of Building chance). A row's sample is the number of hits it counts."""
    if defence is None:
        return [{"key": "defence", "status": "missing", "pob": None, "server": None, "diff": None, "stat": "defence",
                 "sample": "no defence section in expected/"}]
    by_type = {t["type"]: t for t in taken["run"]["types"]}
    rows = []
    for damage_type in DAMAGE_TYPES:
        key = f"{damage_type}TakenHit"
        pob = defence["takenHit"][damage_type]
        hit = by_type.get(damage_type)
        if hit is None or hit["landed"] == 0:
            rows.append({"key": key, "status": "missing", "pob": pob, "server": None, "diff": None,
                         "stat": "hit-taken " + damage_type, "sample": f"{hit['hits'] if hit else 0} hits"})
            continue
        server = hit["avgTakenPerLandedHit"]
        ok = math.isclose(pob, server, rel_tol=DAMAGE_TOLERANCE, abs_tol=0.5)
        rows.append({"key": key, "status": "match" if ok else "mismatch", "pob": pob, "server": server,
                     "diff": server - pob, "stat": "hit-taken " + damage_type, "sample": f"{hit['landed']} landed"})
    total = sum(t["hits"] for t in taken["run"]["types"])
    evaded = sum(t["evaded"] for t in taken["run"]["types"])
    not_evaded = total - evaded
    blocked = sum(t["blocked"] for t in taken["run"]["types"])
    evade_pob = defence["meleeEvadeChance"] / 100
    block_pob = defence["blockChance"] / 100
    for key, pob, share, n in (
            ("MeleeEvadeChance", evade_pob, evaded / total if total else 0, total),
            ("BlockChance", block_pob, blocked / not_evaded if not_evaded else 0, not_evaded)):
        ok = within_share(share, pob, n)
        rows.append({"key": key, "status": "match" if ok else "mismatch", "pob": round(pob * 100, 2),
                     "server": round(share * 100, 2), "diff": round((share - pob) * 100, 2), "stat": "hit-taken avoidance",
                     "sample": f"{n} hits"})
    return rows


def render_table(rows, sample=False):
    """A markdown table of the rows: the server stat each number came from, or (sample=True) how many hits it counts."""
    last = "sample" if sample else "server stat"
    lines = ["| number | Path of Building | LocalExile | difference | " + last + " | result |",
             "|---|---|---|---|---|---|"]
    for r in rows:
        fmt = lambda v: "-" if v is None else (f"{v:g}" if isinstance(v, float) else str(v))
        diff = "-" if r["diff"] is None else f"{r['diff']:+.4g}"
        where = r.get("sample") if sample else r["stat"]
        lines.append(f"| {r['key']} | {fmt(r['pob'])} | {fmt(r['server'])} | {diff} | "
                     f"{where or '-'} | {r['status']} |")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--pob", required=True)
    parser.add_argument("--server", required=True)
    parser.add_argument("--mapping", default=str(Path(__file__).with_name("mapping.json")))
    args = parser.parse_args(argv)
    pob = json.loads(Path(args.pob).read_text(encoding="utf-8"))["phase1"]
    dump = json.loads(Path(args.server).read_text(encoding="utf-8"))
    mapping = json.loads(Path(args.mapping).read_text(encoding="utf-8"))
    rows = compare_build(pob, dump, mapping)
    print(render_table(rows))
    return 1 if any(r["status"] == "mismatch" for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
