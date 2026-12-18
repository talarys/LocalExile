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


def render_table(rows):
    lines = ["| number | Path of Building | LocalExile | difference | server stat | result |",
             "|---|---|---|---|---|---|"]
    for r in rows:
        fmt = lambda v: "-" if v is None else (f"{v:g}" if isinstance(v, float) else str(v))
        diff = "-" if r["diff"] is None else f"{r['diff']:+.4g}"
        lines.append(f"| {r['key']} | {fmt(r['pob'])} | {fmt(r['server'])} | {diff} | "
                     f"{r['stat'] or '-'} | {r['status']} |")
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
