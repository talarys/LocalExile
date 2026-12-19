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
SPEED_TOLERANCE = 0.01  # relative: uses per second from the game time of the run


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


def compare_dealt(offence, dealt):
    """The main skill's damage on the plain target against the server's hit-dealt run: a minion's or totem's lasting source
    (compare_source), else the skill's own hit (compare_hit); a trap or mine also gets its hits' source kind."""
    kind = (offence or {}).get("kind", "hit")
    if kind in ("minion", "totem"):
        return compare_source(offence, dealt)
    rows = compare_hit(offence, dealt)
    if kind in ("trap", "mine"):
        rows.append(compare_source_kind(kind, dealt["run"]))
    return rows


def compare_source(offence, dealt):
    """A minion's or totem's damage (Path of Building's output.Minion, or its offence section for a totem: per minion or
    totem) against the server's lasting source: the average hit (within AVOIDANCE_SIGMAS standard errors, at least half a
    point), the critical strike share (within AVOIDANCE_SIGMAS standard errors) and the hits per second per minion or totem
    (within 1%)."""
    kind = offence["kind"]
    prefix = "Minion" if kind == "minion" else "Totem"
    pob = offence.get("minion") if kind == "minion" else offence
    run = dealt["run"]
    if "error" in run:
        return [{"key": prefix + "AverageHit", "status": "missing", "pob": None, "server": None, "diff": None,
                 "stat": "hit-dealt", "sample": run["error"]}]
    if not pob or pob.get("averageHit") is None:
        return [{"key": prefix + "AverageHit", "status": "missing", "pob": None, "server": None, "diff": None,
                 "stat": "hit-dealt lasting source", "sample": f"no {kind} numbers in expected/"}]
    found = run.get("lastingSource")
    if found is None:
        return [{"key": prefix + "AverageHit", "status": "missing", "pob": pob["averageHit"], "server": None, "diff": None,
                 "stat": "hit-dealt lasting source", "sample": "no lasting source: hits not all minion or totem (by kind: "
                           + ", ".join(f"{k} {v['hits']}" for k, v in (run.get("byKind") or {}).items()) + ")"}]
    rows = []
    hits = found["hits"]
    se = found["stdHit"] / math.sqrt(hits) if hits else 0
    allowed = max(AVOIDANCE_SIGMAS * se, 0.5)
    ok = hits > 0 and abs(found["avgHit"] - pob["averageHit"]) <= allowed
    rows.append({"key": prefix + "AverageHit", "status": "match" if ok else "mismatch", "pob": round(pob["averageHit"], 2),
                 "server": found["avgHit"], "diff": found["avgHit"] - pob["averageHit"], "stat": "hit-dealt lasting source",
                 "sample": f"{hits} hits, ±{allowed:.2f}"})
    share = found["crits"] / hits if hits else 0
    chance = pob.get("critChance", 0) / 100
    ok = within_share(share, chance, hits) if 0 < chance < 1 else abs(share - chance) < 1e-9
    rows.append({"key": prefix + "CritChance", "status": "match" if ok else "mismatch", "pob": round(chance * 100, 2),
                 "server": round(share * 100, 2), "diff": round((share - chance) * 100, 2),
                 "stat": "hit-dealt lasting source", "sample": f"{hits} hits"})
    sources = found["sources"]
    if not sources:
        rows.append({"key": prefix + "Speed", "status": "missing", "pob": round(pob.get("speed", 0), 4), "server": None,
                     "diff": None, "stat": "hit-dealt lasting source", "sample": f"{kind}s at the end: none"})
    else:
        speed = found["hitsPerSecond"] / sources
        ok = math.isclose(pob.get("speed", 0), speed, rel_tol=SPEED_TOLERANCE)
        rows.append({"key": prefix + "Speed", "status": "match" if ok else "mismatch", "pob": round(pob.get("speed", 0), 4),
                     "server": round(speed, 4), "diff": speed - pob.get("speed", 0), "stat": "hit-dealt lasting source",
                     "sample": f"{sources} {kind}s, {found['hitsPerSecond']} hits/s"})
    return rows


def compare_source_kind(kind, run):
    """A trap's or mine's hits are of its own kind: every hit in the run's byKind is of that kind."""
    if "error" in run or "byKind" not in run:
        return {"key": "SourceKind", "status": "missing", "pob": kind, "server": None, "diff": None,
                "stat": "hit-dealt byKind", "sample": run.get("error", "no byKind")}
    by_kind = run["byKind"]
    total = sum(v["hits"] for v in by_kind.values())
    ok = total > 0 and set(by_kind) == {kind}
    return {"key": "SourceKind", "status": "match" if ok else "mismatch", "pob": kind,
            "server": ", ".join(sorted(by_kind)) or None, "diff": None, "stat": "hit-dealt byKind",
            "sample": f"{total} hits"}


def compare_hit(offence, dealt):
    """The main skill's hit on the plain target (Path of Building's offence section) against the server's hit-dealt run.

    Rows: the average hit, critical strikes weighted in, and each damage type the hit has (within AVOIDANCE_SIGMAS standard
    errors of the server's per-hit sample, at least half a point); the critical strike share of the hits and the hit share
    of the uses (within AVOIDANCE_SIGMAS standard errors of Path of Building's chances); uses per second (within 1%)."""
    if offence is None or not offence.get("skill"):
        return [{"key": "offence", "status": "missing", "pob": None, "server": None, "diff": None, "stat": "offence",
                 "sample": "no main skill in expected/"}]
    run = dealt["run"]
    if "error" in run:
        return [{"key": "offence", "status": "missing", "pob": offence["skill"], "server": None, "diff": None,
                 "stat": "hit-dealt", "sample": run["error"]}]
    rows = []
    hits, uses = run["hits"], run["uses"]
    if not offence["averageHit"]:
        # A skill with no hit (Righteous Fire): its damage is its damage over time, compared with the ailments.
        ok = hits == 0
        return [{"key": "AverageHit", "status": "match" if ok else "mismatch", "pob": 0, "server": run["avgHit"],
                 "diff": run["avgHit"], "stat": "hit-dealt", "sample": f"no hit expected, {hits} landed"}]
    se = run["stdHit"] / math.sqrt(hits) if hits else 0
    allowed = max(AVOIDANCE_SIGMAS * se, 0.5)

    def hit_row(key, pob, server):
        ok = hits > 0 and abs(server - pob) <= allowed
        rows.append({"key": key, "status": "match" if ok else "mismatch", "pob": round(pob, 2), "server": server,
                     "diff": server - pob, "stat": "hit-dealt", "sample": f"{hits} hits, ±{allowed:.2f}"})

    hit_row("AverageHit", offence["averageHit"], run["avgHit"])
    by_type = run.get("avgByType") or {}
    # Path of Building's per-type hit leaves critical strikes out (its AverageHit weighs them in); the server's per-type
    # averages are of the hits as dealt, so each type gets the same critical factor as the whole hit.
    non_crit = sum(offence["hitByType"].values())
    crit_factor = offence["averageHit"] / non_crit if non_crit else 1
    for damage_type in DAMAGE_TYPES:
        pob = offence["hitByType"].get(damage_type, 0) * crit_factor
        server = by_type.get(damage_type, 0)
        if pob or server:
            hit_row(f"{damage_type}HitAverage", pob, server)
    per_use = max(1, round(offence.get("hitsPerUse") or 1))
    for key, pob, share, n in (
            ("CritChance", offence["critChance"] / 100, run["crits"] / hits if hits else 0, hits),
            # A use can hit the target several times (Double Strike): each of its hitsPerUse hits rolls to hit.
            ("HitChance", offence["hitChance"] / 100, hits / (uses * per_use) if uses else 0, uses * per_use)):
        ok = within_share(share, pob, n) if 0 < pob < 1 else abs(share - pob) < 1e-9
        rows.append({"key": key, "status": "match" if ok else "mismatch", "pob": round(pob * 100, 2),
                     "server": round(share * 100, 2), "diff": round((share - pob) * 100, 2), "stat": "hit-dealt",
                     "sample": f"{n} {'hits' if key == 'CritChance' else 'uses' if per_use == 1 else 'hit rolls'}"})
    speed = run.get("usesPerSecond")
    if speed is None:
        # The game leaves a spell's cast time to the client (hit-dealt's pacedBy "client"): nothing to compare.
        rows.append({"key": "Speed", "status": "missing", "pob": round(offence["speed"], 4), "server": None, "diff": None,
                     "stat": "hit-dealt uses per second", "sample": f"paced by the {run.get('pacedBy', 'client')}"})
        return rows
    ok = math.isclose(offence["speed"], speed, rel_tol=SPEED_TOLERANCE)
    rows.append({"key": "Speed", "status": "match" if ok else "mismatch", "pob": round(offence["speed"], 4),
                 "server": speed, "diff": speed - offence["speed"], "stat": "hit-dealt uses per second",
                 "sample": f"{uses} uses"})
    return rows


DURATION_TOLERANCE = 0.01  # relative: an ailment's duration comes from the skill's stats, not a roll


def compare_ailments(ailments, dealt):
    """The main skill's ailments on the plain target (Path of Building's ailments section) against what the server's
    hit-dealt run read off the target before each hit (its "ailments").

    Rows, for each ailment either side applies: the chance (the share of the readings that found it, within
    AVOIDANCE_SIGMAS standard errors of Path of Building's per-hit chance, taken over the hits a reading covers); for
    ignite, bleed and poison the damage per second of one instance (within AVOIDANCE_SIGMAS standard errors of the
    server's sample, at least half a point) and its duration (within 1%); for shock and chill the effect the target took,
    against Path of Building's maximum (the plain target is level 1, so any hit reaches it)."""
    if ailments is None:
        return [{"key": "ailments", "status": "missing", "pob": None, "server": None, "diff": None,
                 "stat": "ailments", "sample": "no ailments section in expected/"}]
    run = dealt["run"]
    found = run.get("ailments")
    if run.get("hits") == 0 and not any(a.get("chance") for a in ailments.values() if isinstance(a, dict)):
        return []  # no hit and none expected (Righteous Fire): nothing to read
    if "error" in run or not found or not found.get("samples"):
        return [{"key": "ailments", "status": "missing", "pob": None, "server": None, "diff": None,
                 "stat": "hit-dealt ailments", "sample": run.get("error", "no readings")}]
    n = found["samples"]
    per_reading = found["hits"] / n if n else 1
    rows = []
    for kind in ("ignite", "bleed", "poison", "shock", "chill", "freeze"):
        pob, server = ailments.get(kind, {}), found.get(kind, {})
        chance = min(1.0, pob.get("chance", 0) / 100)
        share = server.get("pct", 0) / 100
        if chance == 0 and share == 0:
            continue
        title = kind.capitalize()
        # A reading covers the hits that landed since the last one: it finds the ailment if any of them applied it.
        expected = 1 - (1 - chance) ** per_reading
        ok = within_share(share, expected, n) if 0 < expected < 1 else abs(share - expected) < 1e-9
        rows.append({"key": f"{title}Chance", "status": "match" if ok else "mismatch", "pob": round(expected * 100, 2),
                     "server": round(share * 100, 2), "diff": round((share - expected) * 100, 2),
                     "stat": "hit-dealt ailments", "sample": f"{n} readings"})
        applied = round(share * n)
        if kind in ("ignite", "bleed", "poison") and applied > 0 and pob.get("dps"):
            count = applied if kind != "poison" else max(applied, round(server.get("stacks", 1) * applied))
            se = server.get("dpsSd", 0) / math.sqrt(count)
            allowed = max(AVOIDANCE_SIGMAS * se, 0.5)
            ok = abs(server["dps"] - pob["dps"]) <= allowed
            rows.append({"key": f"{title}DPS", "status": "match" if ok else "mismatch", "pob": round(pob["dps"], 2),
                         "server": server["dps"], "diff": server["dps"] - pob["dps"], "stat": "hit-dealt ailments",
                         "sample": f"{count} {'stacks' if kind == 'poison' else 'instances'}, ±{allowed:.2f}"})
            ok = math.isclose(server["seconds"], pob["seconds"], rel_tol=DURATION_TOLERANCE)
            rows.append({"key": f"{title}Duration", "status": "match" if ok else "mismatch", "pob": pob["seconds"],
                         "server": server["seconds"], "diff": server["seconds"] - pob["seconds"],
                         "stat": "hit-dealt ailments", "sample": f"{count} {'stacks' if kind == 'poison' else 'instances'}"})
        if kind in ("shock", "chill") and applied > 0 and pob.get("max"):
            ok = math.isclose(server["magnitude"], pob["max"], abs_tol=0.5)
            rows.append({"key": f"{title}Effect", "status": "match" if ok else "mismatch", "pob": pob["max"],
                         "server": server["magnitude"], "diff": server["magnitude"] - pob["max"],
                         "stat": "hit-dealt ailments", "sample": f"{applied} readings, against the maximum"})
    return rows


DOT_TOLERANCE = 0.01  # relative: a skill's damage over time has no roll; whole-number ticks round it a little
FRAME_SECONDS = 0.034  # a little over one server frame (1/30 s): a duration measured in frames is within one of it


def compare_skill_dot(skill_dot, dealt):
    """The main skill's own damage over time (Path of Building's skillDot: one instance) against the server's hit-dealt
    skillDot measurement: damage per second (within 1%) and, for a skill with a duration, the duration (within a frame).
    Nothing when neither side has any."""
    found = dealt["run"].get("skillDot")
    if not skill_dot and not found:
        return []
    if not skill_dot or not found or found.get("error") or not found.get("ticks"):
        why = (found or {}).get("error") or ("no damage over time expected" if not skill_dot else "no ticks")
        return [{"key": "SkillDotDPS", "status": "missing" if skill_dot else "mismatch",
                 "pob": round(skill_dot["dps"], 2) if skill_dot else 0, "server": (found or {}).get("dps"), "diff": None,
                 "stat": "hit-dealt skillDot", "sample": why}]
    ok = math.isclose(found["dps"], skill_dot["dps"], rel_tol=DOT_TOLERANCE)
    rows = [{"key": "SkillDotDPS", "status": "match" if ok else "mismatch", "pob": round(skill_dot["dps"], 2),
             "server": found["dps"], "diff": found["dps"] - skill_dot["dps"], "stat": "hit-dealt skillDot",
             "sample": f"{found['ticks']} ticks"}]
    if skill_dot.get("seconds") or found.get("seconds"):
        pob, server = skill_dot.get("seconds"), found.get("seconds")
        ok = pob is not None and server is not None and abs(server - pob) <= FRAME_SECONDS
        rows.append({"key": "SkillDotDuration", "status": "match" if ok else "mismatch", "pob": pob, "server": server,
                     "diff": None if pob is None or server is None else server - pob, "stat": "hit-dealt skillDot",
                     "sample": "one use" if not found.get("lasting") else "outlasted the window"})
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
