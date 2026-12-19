-- Loads one Path of Building build XML headless and writes its character sheet numbers to EB_OUT.
-- phase1 holds the stats the parity suite compares; offence the main skill's hit on a plain target; defence the damage the standard enemy hit deals and the avoidance chances; requirements the highest Str/Dex/Int a socketed or equipped item or gem
-- needs (Path of Building's ReqStr/ReqDex/ReqInt, which the game enforces: an item whose requirement the character does not
-- meet is disabled); raw holds every number and string in calcsTab.mainOutput.
local dkjson = require("dkjson")

local file = assert(io.open(EB_BUILD_XML, "rb"))
local xml = file:read("*a")
file:close()

-- The standard enemy hit the defence section measures (tests/parity/hit-taken: the same hit in the server's hit-taken run).
-- A plain enemy: level 1 (its accuracy), a melee attack, no critical strikes, no penetration. Each damage type
-- is 1000, so each TakenHit is that type's damage after the build's mitigation.
local HIT_SIZE = 1000
local ENEMY_INPUTS = '\t\t\t<Input name="enemyLevel" number="1"/>\n'
	.. '\t\t\t<Input name="enemyDamageType" string="Melee"/>\n'
	.. '\t\t\t<Input name="enemyCritChance" number="0"/>\n'
	.. '\t\t\t<Input name="enemyPhysicalDamage" number="' .. HIT_SIZE .. '"/>\n'
	.. '\t\t\t<Input name="enemyFireDamage" number="' .. HIT_SIZE .. '"/>\n'
	.. '\t\t\t<Input name="enemyColdDamage" number="' .. HIT_SIZE .. '"/>\n'
	.. '\t\t\t<Input name="enemyLightningDamage" number="' .. HIT_SIZE .. '"/>\n'
	.. '\t\t\t<Input name="enemyChaosDamage" number="' .. HIT_SIZE .. '"/>\n'
	-- Path of Building's default penetration is 3% for the elements at level 1 (its placeholder): the plain enemy has none.
	.. '\t\t\t<Input name="enemyFirePen" number="0"/>\n'
	.. '\t\t\t<Input name="enemyColdPen" number="0"/>\n'
	.. '\t\t\t<Input name="enemyLightningPen" number="0"/>\n'
	.. '\t\t\t<Input name="enemyChaosPen" number="0"/>\n'
	.. '\t\t\t<Input name="enemyPhysicalPen" number="0"/>\n'
	-- The plain target the offence section measures (tests/parity hit-dealt: the game's Target Dummy with no defences). Path of
	-- Building's default enemy is a pinnacle boss with its resistances: this one is no boss, with none.
	.. '\t\t\t<Input name="enemyIsBoss" string="None"/>\n'
	.. '\t\t\t<Input name="enemyPhysicalReduction" number="0"/>\n'
	.. '\t\t\t<Input name="enemyFireResist" number="0"/>\n'
	.. '\t\t\t<Input name="enemyColdResist" number="0"/>\n'
	.. '\t\t\t<Input name="enemyLightningResist" number="0"/>\n'
	.. '\t\t\t<Input name="enemyChaosResist" number="0"/>\n'
	.. '\t\t\t<Input name="enemyArmour" number="0"/>\n'
	.. '\t\t\t<Input name="enemyEvasion" number="0"/>\n'
	.. '\t\t\t<Input name="enemyBlockChance" number="0"/>\n'
	-- The target stands 6 grid cells from the character (Modules/Core/Game/HitDealt.cs), about 65 units: the distance a
	-- projectile travels to it (Far Shot and other distance ramps).
	.. '\t\t\t<Input name="projectileDistance" number="65"/>\n'
local injected
xml, injected = xml:gsub("(%s*</ConfigSet>)", "\n" .. ENEMY_INPUTS:gsub("%%", "%%%%") .. "%1", 1)
assert(injected == 1, "build has no config set to hold the enemy hit")

loadBuildFromXML(xml, EB_BUILD_XML)
runCallback("OnFrame")
runCallback("OnFrame")

local mode = __mainObject__.main.modes["BUILD"]
local output = assert(mode.calcsTab.mainOutput, "build produced no main output")

local phase1Keys = {
	"Str", "Dex", "Int",
	"Life", "Mana", "EnergyShield", "LifeUnreserved", "ManaUnreserved",
	"FireResist", "ColdResist", "LightningResist", "ChaosResist",
	"FireResistTotal", "ColdResistTotal", "LightningResistTotal", "ChaosResistTotal",
	"FireResistMax", "ColdResistMax", "LightningResistMax", "ChaosResistMax",
	"Armour", "Evasion", "BlockChance", "SpellBlockChance", "SpellSuppressionChance",
	"MovementSpeedMod", "EffectiveMovementSpeedMod", "LifeRegenRecovery", "ManaRegenRecovery",
	"EnduranceChargesMax", "FrenzyChargesMax", "PowerChargesMax",
}

local phase1 = {}
for _, key in ipairs(phase1Keys) do
	local value = output[key]
	phase1[key] = value == nil and dkjson.null or value
end

-- The defence section: the damage an enemy's standard hit deals per type (the server's hit-taken run is compared with it) and
-- the chances the hit avoids it: MeleeEvadeChance (the attack evaded), BlockChance (blocked, an attack), and
-- SpellSuppressionChance (for information: a melee hit is never suppressed).
local defenceTypes = { "Physical", "Fire", "Cold", "Lightning", "Chaos" }
local takenHit = {}
for _, damageType in ipairs(defenceTypes) do
	takenHit[damageType] = output[damageType .. "TakenHit"] or 0
end
local defence = {
	hitSize = HIT_SIZE,
	enemyLevel = 1,
	takenHit = takenHit,
	meleeEvadeChance = output.MeleeEvadeChance or 0,
	blockChance = output.BlockChance or 0,
	spellSuppressionChance = output.SpellSuppressionChance or 0,
}

-- The offence section: the main skill's hit on the plain target (the server's hit-dealt run is compared with it). AverageHit
-- is the hit with critical strikes weighted in; HitChance and CritChance are percentages; Speed is uses per second.
local mainSkillName = dkjson.null
pcall(function() mainSkillName = mode.calcsTab.mainEnv.player.mainSkill.activeEffect.grantedEffect.name end)
-- Hits on one target per use (Double Strike 2; a projectile skill's count when they all can hit, as Path of Building assumes).
local hitsPerUse = 1
pcall(function() hitsPerUse = mode.calcsTab.mainEnv.player.mainSkill.skillData.dpsMultiplier or 1 end)
-- An attack keeps its hit per hand, a spell at the top. The main hand's, unless only the off hand hits (Shield Crush
-- attacks with the shield); a dual wielder's off hand is not compared yet.
local function hitHand(o)
	if o.MainHand and (o.MainHand.AverageHit or 0) > 0 then return o.MainHand end
	if o.OffHand and (o.OffHand.AverageHit or 0) > 0 then return o.OffHand end
	return o.MainHand or o
end
local hand = hitHand(output)
local hitByType, hitRangeByType = {}, {}
-- The ranges exist only in the Calcs tab's output (CalcOffence writes <Type>Min/Max in CALCS mode).
local calcsOutput = mode.calcsTab.calcsOutput or {}
local calcsHand = hitHand(calcsOutput)
for _, damageType in ipairs(defenceTypes) do
	hitByType[damageType] = hand[damageType .. "HitAverage"] or 0
	-- The non-critical hit's range of the type (for finding where a difference starts).
	if (calcsHand[damageType .. "Max"] or 0) > 0 then
		hitRangeByType[damageType] = { calcsHand[damageType .. "Min"] or 0, calcsHand[damageType .. "Max"] }
	end
end
-- The source of the main skill's damage: a minion's, a totem's, a trap's or a mine's hit (the server's hits carry the same kinds).
local function skillFlag(flag)
	local value = false
	pcall(function() value = mode.calcsTab.mainEnv.player.mainSkill.skillFlags[flag] and true or false end)
	return value
end
local kind = "hit"
if skillFlag("minion") then kind = "minion"
elseif skillFlag("totem") then kind = "totem"
elseif skillFlag("trap") then kind = "trap"
elseif skillFlag("mine") then kind = "mine" end
-- A minion's own hit (Raise Zombie's, Path of Building's output.Minion): per minion; null when the skill has none.
local minion = dkjson.null
if output.Minion then
	-- An attacking minion (a zombie) keeps its hit under MainHand, as the player's own attack does.
	local own = output.Minion.MainHand or output.Minion
	minion = { averageHit = own.AverageHit, speed = output.Minion.Speed, critChance = own.CritChance or output.Minion.CritChance, hitChance = own.HitChance or output.Minion.HitChance }
end
local offence = {
	skill = mainSkillName,
	kind = kind,
	enemyLevel = 1,
	averageHit = hand.AverageHit or output.AverageHit or 0,
	averageDamage = output.AverageDamage or 0,
	hitByType = hitByType,
	hitRangeByType = hitRangeByType,
	critChance = output.CritChance or 0,
	critMultiplier = output.CritMultiplier or 0,
	hitChance = output.HitChance or 0,
	hitsPerUse = hitsPerUse,
	speed = output.Speed or 0,
	totalDPS = output.TotalDPS or 0,
	minion = minion,
	totemLimit = output.ActiveTotemLimit or dkjson.null,
}

-- The main skill's ailments on the plain target, per hit (the server's hit-dealt reads them off the target before each
-- hit). A chance per hit, critical strikes weighted in: Path of Building's own per-hit value where it has one, else its
-- chance on a non-critical and on a critical hit weighed by the critical strike chance. A damaging ailment counts only
-- when it deals damage (a critical strike's ignite chance with no fire damage ignites nothing). Chill has no chance:
-- any hit that can chill does, Path of Building's rule as the game's.
local function perHit(name)
	if output[name .. "ChancePerHit"] then return output[name .. "ChancePerHit"] end
	if output[name .. "ChanceOnHit"] or output[name .. "ChanceOnCrit"] then
		local crit = (output.CritChance or 0) / 100
		return (1 - crit) * (output[name .. "ChanceOnHit"] or 0) + crit * (output[name .. "ChanceOnCrit"] or 0)
	end
	return output[name .. "Chance"] or 0
end
-- Path of Building gives shock and freeze a chance whatever the hit holds; it inflicts them only from the damage types
-- that can (calcAverageSourceDamage): the ailment's own type unless the skill has <Type>Cannot<Ailment>, any other with
-- <Type>Can<Ailment>.
local skillModList, skillCfg
pcall(function()
	local skill = mode.calcsTab.mainEnv.player.mainSkill
	skillModList, skillCfg = skill.skillModList, skill.skillCfg
end)
local function canInflict(ailment, ownType)
	for damageType, average in pairs(hitByType) do
		if average > 0 then
			if damageType == ownType then
				if not (skillModList and skillModList:Flag(skillCfg, damageType .. "Cannot" .. ailment)) then return true end
			elseif skillModList and skillModList:Flag(skillCfg, damageType .. "Can" .. ailment) then
				return true
			end
		end
	end
	return false
end
local function damaging(name)
	local dps = output[name .. "DPS"] or 0
	return { chance = dps > 0 and perHit(name) or 0, dps = dps, seconds = output[name .. "Duration"] or 0 }
end
local ailments = {
	ignite = damaging("Ignite"),
	bleed = damaging("Bleed"),
	poison = damaging("Poison"),
	shock = { chance = canInflict("Shock", "Lightning") and perHit("Shock") or 0, max = output.MaximumShock or 0 },
	chill = { chance = canInflict("Chill", "Cold") and 100 or 0, max = output.MaximumChill or 0 },
	freeze = { chance = canInflict("Freeze", "Cold") and perHit("Freeze") or 0 },
}
ailments.poison.totalDps = output.TotalPoisonDPS or 0

-- The main skill's own damage over time (not an ailment's): one instance's damage per second, and its duration when it
-- has one (Righteous Fire has none). A skill whose instances stack (dotCanStack) deals more at once; the server measures
-- one instance, which is TotalDotInstance either way.
local skillDot = dkjson.null
if (output.TotalDotInstance or 0) > 0 then
	skillDot = {
		dps = output.TotalDotInstance,
		seconds = (output.Duration or 0) > 0 and output.Duration or dkjson.null,
		stacks = skillModList and skillModList:Flag(nil, "dotCanStack") or false,
	}
end

local requirements = {
	Str = output.ReqStr or 0,
	Dex = output.ReqDex or 0,
	Int = output.ReqInt or 0,
}

-- The main ascendancy and its allocated nodes (its start node included): the export leaves characters unascended, and
-- run.py puts this in place afterwards (the Gateway's set-ascendancy).
local spec = mode.spec
local ascendancy = { name = spec.curAscendClassName ~= "None" and spec.curAscendClassName or nil, nodes = {} }
for id, node in pairs(spec.allocNodes) do
	if node.ascendancyName and node.ascendancyName == spec.curAscendClassName then table.insert(ascendancy.nodes, id) end
end
table.sort(ascendancy.nodes)

local raw = {}
for key, value in pairs(output) do
	local kind = type(value)
	if kind == "number" or kind == "boolean" or kind == "string" then raw[key] = value end
end

local out = assert(io.open(EB_OUT, "wb"))
out:write(dkjson.encode({ build = EB_BUILD_XML, phase1 = phase1, requirements = requirements, ascendancy = ascendancy, ailments = ailments, skillDot = skillDot, defence = defence, offence = offence, raw = raw }, { indent = true, keyorder = phase1Keys }))
out:close()
