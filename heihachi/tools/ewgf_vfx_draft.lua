-- DRAFT, NOT LOADED BY THE GAME (Playlunky only loads main.lua). The game closed during its first test at the punch
-- frame on 2026-12-12; one of the punch-frame calls below is the suspect. Test each call alone before moving it back.
meta.name = "Heihachi"
meta.version = "1.1"
meta.description =
"Heihachi Mishima over Au. His whip is an Electric Wind God Fist; this script adds sparks, embers, a flash of light and a small camera shake to it. Effects only: the whip itself is unchanged. Does nothing online."
meta.author = "Jools"

-- The whip attack plays player frames 64-69 (3 game frames each). The sprites carry the move;
-- this only adds what a sprite cannot: particles, light and a shake at the punch frame (67).
-- Nothing runs per frame unless an Au whip exists: a whip spawning starts the frame callback,
-- and the callback removes itself when the last tracked whip is gone.

local PUNCH_FRAME <const> = 67
local LIGHT_FRAMES <const> = 10

local whips = {}    -- whip uid -> { step = 0|1|2, emitters = {}, light = Illumination|nil, light_left = n }
local frame_cb = nil

local function is_online()
    return online ~= nil and online.lobby ~= nil and online.lobby.code ~= 0
end

-- Particles that follow the player, offset to the fist (x flips with the facing).
local function emit(fx, id, owner, dx, dy)
    local e = generate_world_particles(id, owner.uid)
    if e then
        e.offset_x = test_flag(owner.flags, ENT_FLAG.FACING_LEFT) and -dx or dx
        e.offset_y = dy
        fx.emitters[#fx.emitters + 1] = e
    end
end

local function finish(uid)
    local fx = whips[uid]
    if not fx then return end
    for _, e in ipairs(fx.emitters) do extinguish_particles(e) end
    whips[uid] = nil
end

local function on_frame()
    for uid, fx in pairs(whips) do
        local whip = get_entity(uid)
        local owner = whip and whip.overlay
        if not owner or owner.type.id ~= ENT_TYPE.CHAR_AU then
            finish(uid)
        else
            local frame = owner.animation_frame
            if fx.step == 0 then
                -- the charge: blue sparks at the hip fist
                emit(fx, PARTICLEEMITTER.BLUESPARKS, owner, -0.15, -0.25)
                fx.step = 1
            end
            if fx.step == 1 and frame >= PUNCH_FRAME then
                -- the punch: a burst of sparks and embers off the raised fist, light, a small shake
                emit(fx, PARTICLEEMITTER.HITEFFECT_SPARKS, owner, 0.45, 0.05)
                emit(fx, PARTICLEEMITTER.OUROBORO_EMBERS, owner, 0.5, 0.0)
                fx.light = create_illumination(Color:new(0.55, 0.7, 1.0, 1.0), 3.0, owner.uid)
                fx.light_left = LIGHT_FRAMES
                state.camera.shake_amplitude = 0.04
                state.camera.shake_multiplier_x = 1.0
                state.camera.shake_multiplier_y = 1.0
                state.camera.shake_countdown_start = 6
                state.camera.shake_countdown = 6
                fx.step = 2
            end
            if fx.light and fx.light_left > 0 then
                fx.light.brightness = 2.0 * fx.light_left / LIGHT_FRAMES
                refresh_illumination(fx.light)
                fx.light_left = fx.light_left - 1
            end
        end
    end
    if next(whips) == nil and frame_cb then
        clear_callback(frame_cb)
        frame_cb = nil
    end
end

set_post_entity_spawn(function(whip)
    if is_online() then return end
    whips[whip.uid] = { step = 0, emitters = {}, light = nil, light_left = 0 }
    if not frame_cb then frame_cb = set_callback(on_frame, ON.GAMEFRAME) end
end, SPAWN_TYPE.ANY, MASK.ITEM, ENT_TYPE.ITEM_WHIP)

-- Level change: entities are gone, drop everything.
set_callback(function()
    whips = {}
end, ON.PRE_LEVEL_GENERATION)
