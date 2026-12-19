-- Runs before HeadlessWrapper.lua. Sets the Lua search paths for the evryBuild folder and redirects the one
-- dofile the wrapper makes for its SimpleGraphic stubs, which ship with the source tree, not the package.
local pob, support = EB_POB, EB_SUPPORT
package.path = pob .. "/lua/?.lua;" .. pob .. "/lua/?/init.lua;" .. pob .. "/?.lua;" .. package.path

local packageDofile = dofile
function dofile(name)
	if name == "_SimpleGraphic.def.lua" then
		local result = packageDofile(support .. "/_SimpleGraphic.def.lua")
		Inflate = EB_Inflate -- the stub's Inflate returns nothing: a timeless jewel's lookup table needs the real one (LuaHost.cs)
		return result
	end
	return packageDofile(name)
end
