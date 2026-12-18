-- Loads one Path of Building build XML headless and writes its character sheet numbers to EB_OUT.
-- phase1 holds the stats the parity suite compares; requirements the highest Str/Dex/Int a socketed or equipped item or gem
-- needs (Path of Building's ReqStr/ReqDex/ReqInt, which the game enforces: an item whose requirement the character does not
-- meet is disabled); raw holds every number and string in calcsTab.mainOutput.
local dkjson = require("dkjson")

local file = assert(io.open(EB_BUILD_XML, "rb"))
local xml = file:read("*a")
file:close()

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

local requirements = {
	Str = output.ReqStr or 0,
	Dex = output.ReqDex or 0,
	Int = output.ReqInt or 0,
}

local raw = {}
for key, value in pairs(output) do
	local kind = type(value)
	if kind == "number" or kind == "boolean" or kind == "string" then raw[key] = value end
end

local out = assert(io.open(EB_OUT, "wb"))
out:write(dkjson.encode({ build = EB_BUILD_XML, phase1 = phase1, requirements = requirements, raw = raw }, { indent = true, keyorder = phase1Keys }))
out:close()
