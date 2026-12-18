-- Imports one character read by the LocalExile exporter into a new build and saves it as build XML.
-- The tree and item import is the same code the Import tab runs (Modules/LocalExile.lua ApplyImport).
local dkjson = require("dkjson")

local file = assert(io.open(EB_CHARACTER_JSON, "rb"))
local text = file:read("*a")
file:close()
local character = assert(dkjson.decode(text), "character JSON did not parse")

newBuild()
local mode = __mainObject__.main.modes["BUILD"]
local localExile = assert(dofile(EB_POB .. "/Modules/LocalExile.lua"))
local skipped = localExile.ApplyImport(mode.importTab, character, { tree = true, items = true })
runCallback("OnFrame")
for _, name in ipairs(skipped) do print("skipped tattoo override: " .. tostring(name)) end

local xml, errMsg = mode:SaveDB(character.name)
assert(xml, "SaveDB failed: " .. tostring(errMsg))
local out = assert(io.open(EB_SAVE_XML, "wb"))
out:write(xml)
out:close()
