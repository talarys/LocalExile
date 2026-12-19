# Parity tests against Path of Building

Path of Building (the evryBuild edition for LocalExile) is the source of truth for character math. For each build in
`tests/parity/builds/`, `tests/parity/run.py` compares Path of Building's saved numbers (`expected/<build>.json`) with
the numbers LocalExile computes for the same character, and writes `tests/parity/reports/<date>/report.md`.
`tests/parity/README.md` is the in-folder quick reference; this page is the guide.

## What it compares

| Stage | Compares |
|---|---|
| Character sheet | attributes, life, mana, energy shield, resistances, armour, evasion, block, suppression, movement speed, regeneration, maximum charges |
| Damage taken | 1000 plain monster hits per damage type through the game's real monster-hit code: average per landed hit, evade and block shares |
| Damage dealt | the main skill used 1000 times on the Target Dummy: average hit, per-type split, critical and hit shares, uses per second |
| Ailments and damage over time | ailment chances and damage, skill damage over time, from the same dealt-damage samples |
| Minion, totem, trap, mine | the same skill stages, for skills that summon or place something |
| Combat states | the same stages with charges, flasks and buffs on (`"state"` in a template variant) |

Everything runs offline: the Gateway's `character-stats`, `hit-taken` and `hit-dealt` commands load the character from
the save database the way a login does, with no client or socket, in a combat area (default 1_1_2 The Coast, because
saved auras are restored only outside towns).

## Setup

You need: a built Gateway; a test database (`data/characters.db`, `world.db`, `auth.db`, `client.db`); a test account
named `parity` with its password in `data/parity-test-password.txt` (git-ignored); PobHeadless built
(`tests/parity/PobHeadless`); and, to export builds or regenerate expected numbers, an evryBuild install with
`lua51.dll` and `LocalExile/evryBuild.Export.exe`.

```
python -I tests/parity/setup.py [--pob <evryBuild folder>]
```

It checks all of that, creates the `parity` account and its password file if missing (through the Auth server's own
`register` command in a scratch database; only that one row is added to `data/auth.db`), builds PobHeadless, fetches the
support files when `--pob` and `gh` are available, and prints what is left to do by hand (installing evryBuild;
the live stage's client, probe mod and `frida`). Rerunning it changes nothing that exists.

Run the suite in a worktree beside your checkout (`git worktree add .claude/worktrees/parity -b parity/run`) with copies
of the databases, so your own saves and servers are never touched. `--pob` exports reset the test database.
The README has the full copy list.

## Running it

```
python tests/parity/run.py --quick                       # pull requests: 12 builds, 250 samples, about 40 s plus a build
python tests/parity/run.py                               # everything, 1000 samples; much longer
python tests/parity/run.py --build attack-crit           # named builds (repeatable)
python tests/parity/run.py --quick --no-build            # use the Gateway as built; skips the build
python tests/parity/run.py --jobs 8                      # parallel Gateway processes (default: min(4, CPUs))
python tests/parity/run.py --hit-taken-hits 5000 --hit-dealt-uses 5000   # more samples for a close call
python tests/parity/run.py --pob <evryBuild folder>      # export the builds first (see below)
python tests/parity/run.py --update-expected --pob <evryBuild folder> [--build NAME]
```

- `--pob` exports each build's character into the test database with evryBuild's exporter. It restores the base
  database first, so the test database ends up holding only the builds that run named. An account holds at most 24
  characters, so builds are exported in batches of 20.
- `--update-expected --pob` recomputes `expected/<build>.json` with PobHeadless. Do it when a build file or Path of
  Building changes, and commit the result.
- `--live` (with `--pob`) is the older stage that logs a headless client into a real server stack on its own ports.
  It is slower; use it to check that the offline numbers match a running server.

## Writing builds

A hand build is `builds/<name>.xml`, a Path of Building build whose character exists in the test database under the
same name with a `P` prefix in CamelCase (`bare-marauder-1` is `PBareMarauder1`). Add the name to `HAND_BUILDS` in
`run.py` and run `--update-expected --pob <folder> --build <name>`.

A template is `templates/<template>.xml` (a character with tree and gear) plus `templates/<template>.json` listing
variants, each a build named `<template>--<variant>`. A variant can:

- swap the skill group in a slot (gems by Path of Building's names, with level, quality, enabled);
- set a gem's options as a last element, `["Raise Spectre", 20, 20, true, {"part": 2, "minion": "<monster id>", "minionSkill": 1}]`:
  `part` is the skill part (`skillPart`), `minion` the minion raised (`skillMinion`; a Raise Spectre gem's also becomes the
  build's `<Spectre>`), `minionSkill` the minion's skill (`skillMinionSkill`);
- put items in slots (Path of Building item text), including uniques;
- reuse another build's XML with `"xml"`;
- set a combat state with `"state": {"charges": [...], "flasks": true, "buffs": [...]}`.

`generate.py` has the exact format, and the build names come from the JSON alone. With `--pob` the variants' files are
written to `pob-out/generated/`. A name too long for a character name (23 characters) gets a hashed ending.
`templates/archetypes.md` lists the template ideas.

## Reading the report

Each row is `match`, `mismatch` or `missing` (the server has no such number; the reason is given, for example a spell's
speed, "paced by the client").

- Averages from samples (damage taken, damage dealt, chances) match within 3 standard errors of the sample, so more
  samples tighten the test. Fixed numbers (the character sheet, uses per second of an attack, average taken per landed
  hit) match within 1%.
- A build whose items or gems need more Str, Dex or Int than the character has is reported `invalid: requirements not
  met` and counts as a failure.
- A mismatch is a finding, not a verdict: the server may be wrong, Path of Building's import may have missed something,
  the two may assume a different state, or the mapping may be off. Find out which. Never change game rules to make a
  test pass.

## Limits

- A life or mana flask is refused at full life, so its regeneration is not compared; only utility flasks apply in a
  combat state.
- The server does not pace spell casts (the client does), so Speed is `missing` for spells, traps and mines.
- The exporter refuses builds with duplicate base names, and saves some implicits as another modifier with the same
  stat (README, "Known export issues"): check the saved item mods when an item's numbers differ.
- Level requirements are not checked, and suppression is not measured for monster hits (a monster's melee hit is never
  suppressed).
