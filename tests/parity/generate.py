"""Builds from templates: a template is a Path of Building build in templates/<template>.xml (a level 100 character with
its passive tree and gear); templates/<template>.json lists its swaps, each one suite build:

{"variants": [
  {"name": "mirage",                                    # the build is "<template>--<name>"
   "skills": [{"slot": "Body Armour", "main": true,     # replaces the template's skill group in that slot (or adds one)
               "gems": [["Tornado Shot", 21, 20, true, {"part": 2}],     # name, level, quality, enabled, options:
                       ["Mirage Archer", 20, 20, false]]}],     # "part" is the skill part (Path of Building's skillPart),
                                                                # "minion" the minion raised (skillMinion, a monster id: a
                                                                # Raise Spectre gem's also becomes the build's <Spectre>),
                                                                # "minionSkill" the minion's skill (skillMinionSkill)
   "items": {"Helmet": "Rarity: RARE\\n...",            # Path of Building item text, put in that slot,
             "Ring 1": {"unique": "The Taming"}},      # or a unique by name: its current version, top rolls
   "config": {"conditionOnConsecratedGround": true},   # Config inputs: true/false is a boolean, a number a number
   "jewels": [{"node": 46882, "unique": "Lethal Pride",  # a passive tree jewel in the socket with that node id (the socket must
                "server": {"timeless": {"name": "Lethal Pride", "seed": 10000, "conqueror": 1}}}],  # be allocated by the tree), as
                                                           # "unique" (its Path of Building text, top rolls) or "text" (item text);
                                                           # "server" says how the Gateway's set-jewels makes the same jewel
                                                           # (run.py: {"spec": {...ItemCrafter spec}}, {"timeless": ...}, {"escape": ...})
   "state": {"charges": ["frenzy", "power", "endurance"],  # the combat state, the same in Path of Building and on the
             "flasks": true, "buffs": ["onslaught"]}}],    # server: charges at maximum, the flasks in the flask slots
                                                           # active, buffs on (a variant's state replaces the base's)
 "base": {"skills": [...], "items": {...}, "config": {...}},  # optional: applied to every variant first, in the same
                                                              # shape, so the template's gems can be named, not given by id
 "xml": "ranger-bow-crit"}  # optional: another template's character (its templates/<xml>.xml) in place of its own

Gem names are Path of Building's (Data/Gems.lua of the evryBuild folder): "Tornado Shot", "Mirage Archer Support" or
"Mirage Archer" both work, and transfigured gems by their full name. The build names need only the JSON; writing the
build files needs the evryBuild folder (the gem ids), as the export and --update-expected do.
"""
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
TEMPLATES = HERE / "templates"


# Path of Building's Config inputs for a state (Modules/ConfigOptions.lua).
CHARGE_INPUTS = {"frenzy": "useFrenzyCharges", "power": "usePowerCharges", "endurance": "useEnduranceCharges"}
BUFF_INPUTS = {"onslaught": "buffOnslaught"}


def state_of(build):
    """The combat state a build is compared in ({"charges": [...], "flasks": bool, "buffs": [...]}), or None."""
    found = variant_builds().get(build)
    return (found[1].get("state") or found[1]["base"].get("state")) if found else None


def variant_builds():
    """{build name: (template, variant)} for every template's variants, in file order."""
    builds = {}
    for spec in sorted(TEMPLATES.glob("*.json")):
        data = json.loads(spec.read_text(encoding="utf-8"))
        character = data.get("xml", spec.stem)
        if not (TEMPLATES / f"{character}.xml").exists():
            raise ValueError(f"{spec.name} has no {character}.xml")
        for variant in data["variants"]:
            name = f"{spec.stem}--{variant['name']}"
            if name in builds:
                raise ValueError(f"two variants named {name}")
            builds[name] = (character, {**variant, "base": data.get("base", {})})
    return builds


def gem_table(pob_dir):
    """Path of Building's gems by lower-case name (a support also as "<name> support"): (gemId, variantId, skillId, name)."""
    text = (Path(pob_dir) / "Data" / "Gems.lua").read_text(encoding="utf-8")
    table = {}
    for key, body in re.findall(r'^\t\["([^"]+)"\] = \{(.*?)^\t\},', text, re.S | re.M):
        fields = dict(re.findall(r'^\t\t(\w+) = "([^"]*)",', body, re.M))
        if "name" not in fields or "grantedEffectId" not in fields:
            continue
        # gemId is the game's id (gameId), as Path of Building saves it (SkillsTab: gemData.gameId) and finds it again
        # (gemsByGameId); its data key differs for most gems (SkillGemSupportElementalDamageWithAttacks is the game's
        # SupportGemWeaponElementalDamage).
        entry = (fields.get("gameId", key), fields.get("variantId", fields["grantedEffectId"]), fields["grantedEffectId"],
                 fields["name"])
        name = fields["name"].lower()
        table.setdefault(name, entry)
        if "SupportGem" in key or "/SkillGemSupport" in key:
            table.setdefault(name + " support", entry)
    return table


def unique_text(pob_dir, name, variant=None):
    """Path of Building item text of a unique (Data/Uniques): the modifiers of one variant at their top rolls.

    `variant` is the variant's name as Path of Building lists it ("Raised Spectres"); without it, the last variant (the
    current version). A unique with variants is written the way Path of Building saves an item: its "Variant:" lines and
    "Selected Variant: N" (the exporter reads the selection from that line)."""
    for path in sorted((Path(pob_dir) / "Data" / "Uniques").glob("*.lua")):
        for block in re.findall(r"\[\[\n(.*?)\]\]", path.read_text(encoding="utf-8"), re.S):
            lines = block.strip("\n").split("\n")
            if lines[0] != name:
                continue
            variants = [l[len("Variant: "):] for l in lines if l.startswith("Variant: ")]
            if variant is not None and variant not in variants:
                raise ValueError(f"{name!r} has no variant {variant!r} (it has {variants})")
            current = str(variants.index(variant) + 1 if variant is not None else len(variants)) if variants else None
            header, mods, implicits = [], [], None
            has_implicits = any(l.startswith("Implicits: ") for l in lines)
            if not has_implicits:
                implicits = 0  # an entry with no "Implicits:" line has only explicit modifiers
            for line in lines[2:]:
                if implicits is None:
                    if line.startswith("Implicits: "):
                        implicits = int(line.split(": ")[1])
                    elif line.startswith(("Requires ", "LevelReq: ", "Radius: ", "Limited to: ")):
                        header.append(line)
                    continue
                if not has_implicits and line.startswith(("Variant: ", "Source: ", "League: ", "Upgrade: ", "Requires ",
                                                          "LevelReq: ", "Radius: ", "Limited to: ", "Has Alt Variant")):
                    if line.startswith(("Requires ", "LevelReq: ", "Radius: ", "Limited to: ")):
                        header.append(line)
                    continue
                tags = re.match(r"((?:\{[^}]*\})*)(.*)", line)
                wanted = re.search(r"\{variant:([\d,]+)\}", tags.group(1))
                mods.append((len(mods) < implicits, None if wanted and current not in wanted.group(1).split(",")
                             else re.sub(r"\((-?[\d.]+)-(-?[\d.]+)\)", r"\2", tags.group(2))))
            kept = [(imp, m) for imp, m in mods if m is not None]
            listing = [f"Variant: {v}" for v in variants] + [f"Selected Variant: {current}"] if variants else []
            return "\n".join(["Rarity: UNIQUE", lines[0], lines[1], *listing, *header,
                              f"Implicits: {sum(1 for imp, _ in kept if imp)}", *(m for _, m in kept)])
    raise ValueError(f"no unique named {name!r} in Path of Building's Data/Uniques")


def _gem_element(gems, spec):
    name, level, quality, *rest = spec
    options = rest.pop() if rest and isinstance(rest[-1], dict) else {}
    enabled = rest[0] if rest else True
    found = gems.get(name.lower())
    if found is None:
        raise ValueError(f"no gem named {name!r} in Path of Building's Data/Gems.lua")
    gem_id, variant_id, skill_id, full_name = found
    gem = ET.Element("Gem", {"gemId": gem_id, "variantId": variant_id, "skillId": skill_id, "nameSpec": full_name,
                             "level": str(level), "quality": str(quality), "enabled": "true" if enabled else "false"})
    for key, attribute in (("part", "skillPart"), ("minion", "skillMinion"), ("minionSkill", "skillMinionSkill")):
        if key in options:
            gem.set(attribute, str(options[key]))
    unknown = set(options) - {"part", "minion", "minionSkill"}
    if unknown:
        raise ValueError(f"gem {name!r}: unknown options {sorted(unknown)}")
    return gem


def render(template, variant, gems, pob_dir):
    """The build file text of one variant of a template: the template's base first, then the variant."""
    root = ET.parse(TEMPLATES / f"{template}.xml").getroot()
    _apply(root, variant.get("base", {}), gems, pob_dir)
    _apply(root, variant, gems, pob_dir)
    _apply_state(root, variant.get("state") or variant.get("base", {}).get("state"))
    _fit_sockets(root, socket_limits(pob_dir))
    return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding="unicode")


def jewels_of(build):
    """The passive tree jewels of a build, [{"node", "server": {...}}]: the template's base jewels, then the variant's (a variant's
    jewel replaces the base's in the same socket). run.py gives them to the Gateway's set-jewels."""
    found = variant_builds().get(build)
    if not found:
        return []
    merged = {}
    for jewel in [*found[1]["base"].get("jewels", []), *found[1].get("jewels", [])]:
        merged[jewel["node"]] = {"node": jewel["node"], "server": jewel["server"]}
    return list(merged.values())


def _apply_jewels(root, jewels, pob_dir):
    """Passive tree jewels: an item in <Items> and a <Socket nodeId itemId> in the active Spec (Path of Building's own saved form).
    The socket must be allocated: a jewel in an unallocated socket does nothing in either program."""
    items = root.find("Items")
    spec = root.find("Tree").find("Spec")
    allocated = set(spec.get("nodes", "").split(","))
    sockets = spec.find("Sockets")
    if sockets is None:
        sockets = ET.SubElement(spec, "Sockets")
    for jewel in jewels:
        node = str(jewel["node"])
        if node not in allocated:
            raise ValueError(f"jewel socket {node} is not allocated by the template's tree")
        text = unique_text(pob_dir, jewel["unique"]) if "unique" in jewel and "text" not in jewel else jewel["text"]
        new_id = str(max([int(i.get("id")) for i in items.findall("Item")] + [0]) + 1)
        item = ET.Element("Item", {"id": new_id})
        item.text = "\n" + text.strip() + "\n"
        items.insert(len(items.findall("Item")), item)
        for old in [c for c in sockets.findall("Socket") if c.get("nodeId") == node]:
            sockets.remove(old)
        ET.SubElement(sockets, "Socket", {"nodeId": node, "itemId": new_id})


def _apply(root, variant, gems, pob_dir):
    build = root.find("Build")
    skill_set = root.find("Skills").find("SkillSet")
    for group in variant.get("skills", []):
        skills = list(skill_set.findall("Skill"))
        skill = next((s for s in skills if s.get("slot") == group.get("slot")), None)
        if skill is None:
            skill = ET.SubElement(skill_set, "Skill", {"enabled": "true", "mainActiveSkill": "1"})
            if group.get("slot"):
                skill.set("slot", group["slot"])
        for gem in list(skill.findall("Gem")):
            skill.remove(gem)
        for spec in group["gems"]:
            gem = _gem_element(gems, spec)
            skill.append(gem)
            if gem.get("skillId") == "RaiseSpectre" and gem.get("skillMinion"):
                # a spectre is also listed in the build (Path of Building's spectre list), the gem names it by id
                for old in build.findall("Spectre"):
                    build.remove(old)
                ET.SubElement(build, "Spectre", {"id": gem.get("skillMinion")})
        if group.get("main"):
            build.set("mainSocketGroup", str(list(skill_set.findall("Skill")).index(skill) + 1))
    items = root.find("Items")
    item_set = items.find("ItemSet")
    for slot, text in variant.get("items", {}).items():
        new_id = str(max([int(i.get("id")) for i in items.findall("Item")] + [0]) + 1)
        item = ET.Element("Item", {"id": new_id})
        if isinstance(text, dict):
            text = unique_text(pob_dir, text["unique"], text.get("variant"))
        item.text = "\n" + text.strip() + "\n"
        items.insert(len(items.findall("Item")), item)
        placed = next((s for s in item_set.findall("Slot") if s.get("name") == slot), None)
        if placed is None:
            placed = ET.SubElement(item_set, "Slot", {"name": slot})
        placed.set("itemId", new_id)
    _apply_jewels(root, variant.get("jewels", []), pob_dir)
    config = root.find("Config").find("ConfigSet")
    for key, value in variant.get("config", {}).items():
        for old in [i for i in config.findall("Input") if i.get("name") == key]:
            config.remove(old)
        kind = "boolean" if isinstance(value, bool) else "number" if isinstance(value, (int, float)) else "string"
        ET.SubElement(config, "Input", {"name": key, kind: str(value).lower() if kind == "boolean" else str(value)})


def socket_limits(pob_dir):
    """{item base name: most sockets it can hold} (Path of Building's Data/Bases: socketLimit)."""
    limits = {}
    for path in (Path(pob_dir) / "Data" / "Bases").glob("*.lua"):
        for name, body in re.findall(r'^itemBases\["([^"]+)"\] = \{(.*?)^\}', path.read_text(encoding="utf-8"), re.S | re.M):
            found = re.search(r"socketLimit = (\d+)", body)
            limits[name] = int(found.group(1)) if found else 0
    return limits


# where a skill group moves when its slot's item cannot hold its gems (the exporter refuses more sockets than the base
# holds: a helmet 4, a one-handed weapon or shield 3, a body armour or two-handed weapon 6)
SLOT_PREFERENCE = ["Body Armour", "Weapon 1", "Weapon 2", "Helmet", "Gloves", "Boots"]


def _fit_sockets(root, limits):
    """Makes each skill group's gems fit the sockets of the item in its slot, as the exporter requires: a group the item's
    base cannot hold moves to the first slot that can (a group there moves in turn); sockets are capped at the base's
    limit, and a group's item gets as many linked sockets as it has gems (missing ones white: a skill gem sits in any)."""
    items = root.find("Items")
    by_id = {i.get("id"): i for i in items.findall("Item")}
    slots = {s.get("name"): s.get("itemId") for s in items.find("ItemSet").findall("Slot")}

    def lines_of(item):
        return item.text.strip("\n").split("\n")

    def capacity(slot):
        item = by_id.get(slots.get(slot))
        if item is None:
            return 0
        lines = lines_of(item)
        for line in lines[1:3]:
            if line in limits:
                return limits[line]
        return 6

    groups = [s for s in root.find("Skills").find("SkillSet").findall("Skill") if s.get("slot") and s.findall("Gem")]
    taken = set()
    for group in sorted(groups, key=lambda g: -len(g.findall("Gem"))):
        need = len(group.findall("Gem"))
        own = group.get("slot")
        options = [own] + [s for s in SLOT_PREFERENCE if s != own]
        slot = next((s for s in options if s not in taken and capacity(s) >= need), None)
        if slot is None:
            raise ValueError(f"no slot holds a group of {need} gems (its slot {own})")
        taken.add(slot)
        group.set("slot", slot)
        item = by_id[slots[slot]]
        lines = lines_of(item)
        at = next((n for n, l in enumerate(lines) if l.startswith("Sockets: ")), None)
        colours = lines[at][len("Sockets: "):].split("-") if at is not None and " " not in lines[at][9:] else []
        colours = (colours + ["W"] * need)[:max(len(colours), need)]
        if at is None:
            lines.insert(3, "Sockets: " + "-".join(colours))
        else:
            lines[at] = "Sockets: " + "-".join(colours)
        item.text = "\n" + "\n".join(lines) + "\n"
    for slot in slots:  # no item holds more sockets than its base can
        item = by_id[slots[slot]]
        lines = lines_of(item)
        at = next((n for n, l in enumerate(lines) if l.startswith("Sockets: ")), None)
        limit = capacity(slot)
        if at is not None:
            groups_text = lines[at][len("Sockets: "):]
            if len(re.findall(r"[RGBWA]", groups_text)) > limit:
                kept = groups_text.split("-")[:limit] if " " not in groups_text else None
                if kept is None:
                    raise ValueError(f"{slot}: sockets {groups_text!r} over the base's {limit}")
                if kept:
                    lines[at] = "Sockets: " + "-".join(kept)
                else:
                    del lines[at]
                item.text = "\n" + "\n".join(lines) + "\n"


def _apply_state(root, state):
    """The state in Path of Building's terms: the Config inputs of the charges and buffs, and every flask slot active."""
    if not state:
        return
    config = root.find("Config").find("ConfigSet")
    inputs = [CHARGE_INPUTS[c] for c in state.get("charges", [])] + [BUFF_INPUTS[b] for b in state.get("buffs", [])]
    for key in inputs:
        for old in [i for i in config.findall("Input") if i.get("name") == key]:
            config.remove(old)
        ET.SubElement(config, "Input", {"name": key, "boolean": "true"})
    if state.get("flasks"):
        for slot in root.find("Items").find("ItemSet").findall("Slot"):
            if slot.get("name", "").startswith("Flask "):
                slot.set("active", "true")


def write_all(out_dir, pob_dir, only=None):
    """Writes <out_dir>/<build>.xml for every variant build (or those in `only`)."""
    gems = gem_table(pob_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for name, (template, variant) in variant_builds().items():
        if only is None or name in only:
            (out_dir / f"{name}.xml").write_text(render(template, variant, gems, pob_dir), encoding="utf-8")
