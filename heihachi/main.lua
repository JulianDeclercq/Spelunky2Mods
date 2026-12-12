meta.name = "Heihachi"
meta.version = "1.1"
meta.description =
"Heihachi Mishima over Au. His whip plays an Electric Wind God Fist sound instead of the whip sound, and Au's golden sparkles are gone. Other characters are unchanged. Does nothing online."
meta.author = "Jools"

-- Sound: an Au whip spawning plays the EWGF sound and books one WHIP1 and one WHIP2 (every whip plays
-- both); the vanilla sound callbacks silence booked sounds only, so other players' whips sound normal.
-- Sparkles: Au's constant gold sparkles are the particle type AU_GOLD_SPARKLES, which only Au uses;
-- it is flagged invisible. Online, both are left vanilla.

local SOUND_FILE <const> = "sounds/ewgf_a.wav"
-- Optional personal shout layered on top, e.g. your own "DORYA!". The folder is gitignored and is
-- not part of the published pack; with no file there, only the EWGF sound plays.
local SHOUT_FILE <const> = "sounds/local/shout.wav"
local BOOKING_FRAMES <const> = 15   -- unclaimed bookings expire after this (the vanilla sound starts right after the spawn)

-- dev_load in the Overlunky bridge: drop the previous instance's hooks (dev_load only clears set_callback ids)
if HEIHACHI_UNLOAD then HEIHACHI_UNLOAD() end

local function is_online()
    return (online ~= nil and online.lobby ~= nil and online.lobby.code ~= 0)
        or state.screen == SCREEN.ONLINE_LOBBY or state.screen == SCREEN.ONLINE_LOADING
end

local ewgf = create_sound((HEIHACHI_DEV_ROOT or "") .. SOUND_FILE)
local shout = create_sound(HEIHACHI_DEV_SHOUT or ((HEIHACHI_DEV_ROOT or "") .. SHOUT_FILE))   -- nil when the file is absent
local booked = { 0, 0 }   -- vanilla WHIP1 / WHIP2 starts still to silence
local generation = 0
local dbg = HEIHACHI_DEBUG   -- dev only: a table set before dev_load collects events

-- Runs on the audio thread: touch only these Lua locals.
local function silencer(i)
    return function(sound)
        if booked[i] > 0 then
            booked[i] = booked[i] - 1
            sound:set_volume(0)   -- set_mute returns false on vanilla sounds; volume 0 works
            if dbg then dbg[#dbg + 1] = "mute" .. i end
        elseif dbg then
            dbg[#dbg + 1] = "pass" .. i
        end
    end
end
local sound_cbs = {
    set_vanilla_sound_callback(VANILLA_SOUND.PLAYER_WHIP1, VANILLA_SOUND_CALLBACK_TYPE.STARTED, silencer(1)),
    set_vanilla_sound_callback(VANILLA_SOUND.PLAYER_WHIP2, VANILLA_SOUND_CALLBACK_TYPE.STARTED, silencer(2)),
}

-- whip.overlay is still nil in the post-spawn callback; the owner is the attacking player standing on it.
local function whip_owner(whip)
    local best, best_d = nil, 0.5
    local wx, wy = get_position(whip.uid)
    for _, p in ipairs(players) do
        if p.state == CHAR_STATE.ATTACKING then
            local px, py = get_position(p.uid)   -- world position, also when riding a mount
            local d = math.abs(px - wx) + math.abs(py - wy)
            if p.layer == whip.layer and d < best_d then best, best_d = p, d end
        end
    end
    return best
end

local spawn_cb = set_post_entity_spawn(function(whip)
    if not ewgf or is_online() then return end
    local owner = whip_owner(whip)
    if not owner or owner.type.id ~= ENT_TYPE.CHAR_AU then return end
    booked[1], booked[2] = booked[1] + 1, booked[2] + 1
    generation = generation + 1
    local g = generation
    set_timeout(function()
        if g == generation then booked[1], booked[2] = 0, 0 end
    end, BOOKING_FRAMES)
    -- Started paused with an explicit volume: played straight as SFX it is inaudible in game.
    local playing = ewgf:play(true, SOUND_TYPE.SFX)
    if playing then
        playing:set_volume(1.0)
        playing:set_pause(false)
    end
    if shout then
        local voice = shout:play(true, SOUND_TYPE.SFX)
        if voice then
            voice:set_volume(1.0)
            voice:set_pause(false)
        end
    end
    if dbg then dbg[#dbg + 1] = "ewgf" end
end, SPAWN_TYPE.ANY, MASK.ITEM, ENT_TYPE.ITEM_WHIP)

local function apply_sparkles()
    get_particle_type(PARTICLEEMITTER.AU_GOLD_SPARKLES).invisible = not is_online()
end
apply_sparkles()
set_callback(apply_sparkles, ON.SCREEN)
set_callback(apply_sparkles, ON.LOAD)
set_callback(apply_sparkles, ON.SCRIPT_ENABLE)
-- the flag outlives the script: put the sparkles back when it is switched off (or Playlunky turns it off online)
set_callback(function()
    get_particle_type(PARTICLEEMITTER.AU_GOLD_SPARKLES).invisible = false
end, ON.SCRIPT_DISABLE)

function HEIHACHI_UNLOAD()
    for _, id in ipairs(sound_cbs) do clear_vanilla_sound_callback(id) end
    clear_callback(spawn_cb)
    booked[1], booked[2] = 0, 0
    get_particle_type(PARTICLEEMITTER.AU_GOLD_SPARKLES).invisible = false
    HEIHACHI_UNLOAD = nil
end
