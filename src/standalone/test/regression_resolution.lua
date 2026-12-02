-- Full production chunk; offline harness, NOT game evidence.
-- Contract checked against stock PC ship 2025-05-31 (KingslayerKyle/T7LuaRepo
-- 5f45af23887a1d850fba748c45a16ab746da3600): StartMenu_Options_Graphics_PC.lua
-- (r_sceneResolutionMultiplier, GetMaxSceneResolutionMultiplier(w, h) with the
-- r_mode strings) and actions.lua ApplyPCGraphicsOptions (Set/Apply/Save).
-- Each production() call after clearing the load guard is a fresh LUI VM, as on a
-- frontend <-> match transition; the profile and session dvars survive it.
local tests = {}

local function fixture(production, options)
    options = options or {}
    local s = {profile = {r_sceneResolutionMultiplier = "60", r_mode = "3270x2180"},
        dvars = {}, queued = {}, used = 1, in_game = false, max = 200, sets = {}, applies = 0}
    local function element()
        local node = {handlers = {}, children = {}}
        function node:registerEventHandler(name, handler) self.handlers[name] = handler end
        function node:addElement(child)
            self.children[#self.children + 1] = child
            child.parent = self
        end
        return node
    end
    Engine = {
        GetHardwareProfileValueAsString = function(key) return s.profile[key] end,
        SetHardwareProfileValue = function(key, value)
            assert(key == "r_sceneResolutionMultiplier" and type(value) == "number")
            s.sets[#s.sets + 1] = value
            s.pending = tostring(value)
        end,
        ApplyHardwareProfileSettings = function()
            s.applies = s.applies + 1
            s.profile.r_sceneResolutionMultiplier = s.pending or s.profile.r_sceneResolutionMultiplier
        end,
        SaveHardwareProfile = function() error("the override must never be saved") end,
        SyncHardwareProfileWithDvars = function() error("the override must never be saved") end,
        GetMaxSceneResolutionMultiplier = function(w, h)
            assert(w == "3270" and h == "2180")
            return s.max
        end,
        GetUsedControllerCount = function() return s.used end,
        IsInGame = function() return s.in_game end,
        DvarString = function(_, name) return s.dvars[name] or "" end,
        Exec = function(controller, command)
            assert(controller == 0)
            s.queued[#s.queued + 1] = command -- Cbuf: runs on a later frame.
        end,
    }
    if options.without_apply then Engine.ApplyHardwareProfileSettings = nil end
    function s:vm()
        LUI = {roots = {UIRoot0 = element()}, UIElement = {new = element},
            UITimer = {new = function(interval, event, one_shot, target)
                assert(interval == 500 and one_shot == false and target.handlers[event] ~= nil)
                return element()
            end}}
        __zz_splitscreen_resolution_loaded = nil
        production()
        self.watcher = LUI.roots.UIRoot0.children[1]
    end
    function s:tick(count)
        for _ = 1, count or 1 do
            for _, command in ipairs(self.queued) do
                local name, value = string.match(command, "^set (%S+) (%S+)$")
                assert(name ~= nil, command)
                self.dvars[name] = value
            end
            self.queued = {}
            assert(self.watcher.handlers.zz_splitscreen_resolution_tick(self.watcher, {}) == true)
        end
    end
    function s:value() return tonumber(self.profile.r_sceneResolutionMultiplier) end
    s:vm()
    return s
end

function tests.two_players_native_in_match_restored_in_frontend(production)
    local s = fixture(production)
    s.used = 2
    s:tick(4)
    assert(s:value() == 60 and #s.sets == 0) -- Menus keep the player's value.
    s.in_game = true
    s:vm()
    s:tick(4)
    assert(s:value() == 100 and #s.sets == 1 and s.applies == 1)
    assert(s.dvars.splitscreen_resolution_own == "60" and s.dvars.splitscreen_resolution_active == "1")
    s.in_game = false
    s:vm()
    s:tick(2)
    assert(s:value() == 60 and #s.sets == 2 and s.dvars.splitscreen_resolution_active == "0")
    s:tick(4)
    assert(#s.sets == 2)
end

function tests.three_and_four_players_half_and_last_player_restores(production)
    local s = fixture(production)
    s.used, s.in_game = 3, true
    s:vm()
    s:tick()
    assert(s:value() == 50)
    s.used = 4
    s:tick(3)
    assert(s:value() == 50 and #s.sets == 1)
    s.used = 2
    s:tick()
    assert(s:value() == 100)
    s.used = 1
    s:tick()
    assert(s:value() == 60 and #s.sets == 3)
    s:tick()
    assert(s.dvars.splitscreen_resolution_active == "0")
end

function tests.match_vm_reload_keeps_players_value(production)
    local s = fixture(production)
    s.used, s.in_game = 2, true
    s:vm()
    s:tick(2)
    assert(s:value() == 100)
    s:vm() -- Next round or map restart without the frontend.
    s:tick(2)
    assert(s:value() == 100 and #s.sets == 1 and s.dvars.splitscreen_resolution_own == "60")
    s.in_game = false
    s:vm()
    s:tick()
    assert(s:value() == 60)
end

function tests.menu_change_during_match_is_respected_until_count_changes(production)
    local s = fixture(production)
    s.used, s.in_game = 4, true
    s:vm()
    s:tick()
    assert(s:value() == 50)
    s.profile.r_sceneResolutionMultiplier = "80" -- Graphics menu during the match.
    s:tick(3)
    assert(s:value() == 80 and #s.sets == 1)
    s.used = 2
    s:tick()
    assert(s:value() == 100)
    s.in_game = false
    s:vm()
    s:tick()
    assert(s:value() == 60)
end

function tests.target_capped_by_supported_maximum(production)
    local s = fixture(production)
    s.max, s.used, s.in_game = 90, 2, true
    s:vm()
    s:tick()
    assert(s:value() == 90)
end

function tests.single_player_and_missing_api_untouched(production)
    local s = fixture(production)
    s.in_game = true
    s:vm()
    s:tick(4)
    assert(#s.sets == 0 and next(s.queued) == nil and next(s.dvars) == nil)
    s = fixture(production, {without_apply = true})
    assert(s.watcher == nil and __zz_splitscreen_resolution_loaded == nil)
end

return tests
