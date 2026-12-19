meta.name = "Online Freeze Fix"
meta.version = "1.1"
meta.description = "Fixes the online freeze at the start of a level (stuck on the fade-in until you Shift+Tab). The game gets stuck when it renders faster than 60 fps while it waits for the other players, so this mod holds the frame rate just under 60 fps from the end of a level until the next level starts moving. Online only."
meta.author = "Jools"
meta.online_safe = true

-- Why: at an online level start the game resets its update clock to "now + 1/60 s" on every
-- rendered frame until all players are ready. Above 60 fps the next frame always comes before
-- that time, so the update never runs (the freeze). A frame of 17 ms or longer breaks the loop.

local FRAME_MS = 17
local MAX_LEVEL_MS = 1000 -- safety limit: never cap longer than this once the level screen is up

local capping = false
local frame_at_level = -1
local level_since = 0
local last_frame_ms = 0

local function is_online()
    return online ~= nil and online.lobby ~= nil and online.lobby.code ~= 0
end

set_callback(function()
    -- loading 1/2 = the game is loading the next screen; 3 = fade-in, where the wait for players happens
    local loading_next = state.loading == 1 or state.loading == 2
    if (loading_next or state.screen == SCREEN.TRANSITION) and not capping and is_online() then
        capping = true
    end
    if capping then
        if loading_next or state.screen ~= SCREEN.LEVEL then
            frame_at_level = -1
            if state.screen ~= SCREEN.LEVEL and state.screen ~= SCREEN.TRANSITION and state.loading == 0 then
                capping = false -- left to a menu, the camp, etc.
            end
        elseif frame_at_level < 0 then
            frame_at_level = get_frame()
            level_since = get_ms()
        elseif get_frame() ~= frame_at_level or get_ms() - level_since > MAX_LEVEL_MS then
            -- the first game update in the new level: the wait for players is over (or the safety limit hit)
            capping = false
        end
        if capping then
            while get_ms() - last_frame_ms < FRAME_MS do end
        end
    end
    last_frame_ms = get_ms()
end, ON.GUIFRAME)
