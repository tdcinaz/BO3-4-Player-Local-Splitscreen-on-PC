-- BO3 Local Splitscreen: render resolution by local player count.
--
-- Graphics > Render Resolution is the hardware profile value
-- r_sceneResolutionMultiplier (stock StartMenu_Options_Graphics_PC.lua, PC ship
-- 2025-05-31): one global percentage, and every pane renders its 3D scene at that
-- percentage of its own size. A single-screen value such as 60% upscales each pane
-- by a non-integer 1.67x. During a match this script uses 100% (native) for two
-- local players and 50% (an exact 2x upscale on even pane sizes) for three or
-- four, then puts the player's own value back when the match ends or only one
-- player is left. Menus keep the player's value, and the override is never saved
-- by this script, so quitting from the menus leaves config.ini untouched.
--
-- The LUI VM restarts between the frontend and a match, so the player's value and
-- whether an override is active live in session dvars (`set` creates an unknown
-- dvar as a string, see component/splitscreen/16_update_check.inl).
-- BOIII's LUI sandbox has no pcall: every global is checked for nil first.

if rawget(_G, "__zz_splitscreen_resolution_loaded") then
	return
end
if Engine == nil or LUI == nil or LUI.roots == nil or LUI.roots.UIRoot0 == nil
	or LUI.UIElement == nil or LUI.UITimer == nil
	or Engine.GetHardwareProfileValueAsString == nil or Engine.SetHardwareProfileValue == nil
	or Engine.ApplyHardwareProfileSettings == nil or Engine.GetUsedControllerCount == nil
	or Engine.IsInGame == nil or Engine.DvarString == nil or Engine.Exec == nil then
	return
end
rawset(_G, "__zz_splitscreen_resolution_loaded", true)

local KEY = "r_sceneResolutionMultiplier"
local OWN_DVAR = "splitscreen_resolution_own"
local ACTIVE_DVAR = "splitscreen_resolution_active"
local MATCH_PERCENT = {[2] = 100, [3] = 50, [4] = 50}

local loaded = false   -- session dvars read by this VM
local active = false   -- an override is in effect (possibly set by an earlier VM)
local own = nil        -- the player's value, restored when the override ends
local applied = nil    -- target this VM applied; a later menu change is respected

local function current()
	return tonumber(Engine.GetHardwareProfileValueAsString(KEY))
end

local function remember(name, value)
	Engine.Exec(0, "set " .. name .. " " .. tostring(value))
end

local function apply(percent)
	Engine.SetHardwareProfileValue(KEY, percent)
	Engine.ApplyHardwareProfileSettings()
end

local function supported(percent)
	if Engine.GetMaxSceneResolutionMultiplier == nil or string == nil or string.match == nil then
		return percent
	end
	local w, h = string.match(Engine.GetHardwareProfileValueAsString("r_mode") or "", "(%d+)x(%d+)")
	local max = w ~= nil and tonumber(Engine.GetMaxSceneResolutionMultiplier(w, h)) or nil
	if max ~= nil and percent > max then
		return max
	end
	return percent
end

local function update()
	if not loaded then
		loaded = true
		active = tonumber(Engine.DvarString(nil, ACTIVE_DVAR)) == 1
		own = tonumber(Engine.DvarString(nil, OWN_DVAR))
	end
	local value = current()
	if value == nil then
		return
	end
	local target = nil
	if Engine.IsInGame() then
		target = MATCH_PERCENT[Engine.GetUsedControllerCount()]
	end
	if target ~= nil then
		target = supported(target)
		if not active then
			own, active = value, true
			remember(OWN_DVAR, own)
			remember(ACTIVE_DVAR, 1)
		end
		if target ~= applied then
			applied = target
			if value ~= target then
				apply(target)
			end
		end
	elseif active then
		if own ~= nil and value ~= own then
			apply(own)
		end
		active, own, applied = false, nil, nil
		remember(ACTIVE_DVAR, 0)
	end
end

local watcher = LUI.UIElement.new()
watcher.id = "zz_splitscreen_resolution"
watcher:registerEventHandler("zz_splitscreen_resolution_tick", function()
	update()
	return true
end)
LUI.roots.UIRoot0:addElement(watcher)
watcher:addElement(LUI.UITimer.new(500, "zz_splitscreen_resolution_tick", false, watcher))
update()
