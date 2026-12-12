meta.name = "___sync_probe"
meta.version = "0.1"
meta.description = "DEV ONLY. Logs the game state between levels to find out why online sync gets stuck, runs commands from cmd.lua, and Ctrl+F10 nudges the frame time."
meta.author = "Jools"
meta.online_safe = true -- only reads the game and writes its own files; the Ctrl+F10 nudge changes local frame timing only

-- Files live in this mod's own folder (io.open_mod)
local LOG, CMD, OUT = "probe_log.txt", "cmd.lua", "out.txt"
local NUDGE_FRAMETIME, NUDGE_SECONDS = 1 / 33, 2 -- whole seconds (os.time), so 1-2 s; like the game's unfocused frame time

local buffer, last_flush = {}, 0
local last_cmd, poll = nil, 0
local nudge_left, nudge_until = 0, 0
local last_key, tick = nil, 0

local function write_file(name, text, mode)
    local f = io.open_mod(name, mode)
    if not f then return false end
    f:write(text)
    f:close()
    return true
end

local function read_file(name)
    local f = io.open_mod(name, "r")
    if not f then return nil end
    local text = f:read("a")
    f:close()
    return text
end

local function log(line)
    buffer[#buffer + 1] = string.format("%s\t%s", os.date("%H:%M:%S"), line)
end

local function flush()
    if #buffer == 0 then return end
    write_file(LOG, table.concat(buffer, "\n") .. "\n", "a")
    buffer = {}
end

local function snapshot()
    local s = state
    return string.format("screen=%s next=%s loading=%s pause=%s startup=%s global=%s frame=%s ft=%.4f ftu=%.4f nudge=%d",
        s.screen, s.screen_next, s.loading, s.pause, s.time_startup, get_global_frame(), get_frame(),
        get_frametime() or -1, get_frametime_unfocused() or -1, nudge_left)
end

-- Run "<id>\n<lua>" from cmd.lua once per new id, write "<id>\n<OK|ERR> <result>" to out.txt
local function run_command()
    local text = read_file(CMD)
    if not text then return end
    local id, code = text:match("^(%d+)\n(.*)$")
    if not id or id == last_cmd then return end
    last_cmd = id
    local fn = load("return " .. code) or load(code)
    local res = fn and table.pack(pcall(fn)) or { false, "compile error", n = 2 }
    local out = {}
    for i = 2, res.n do out[#out + 1] = tostring(res[i]) end
    write_file(OUT, id .. "\n" .. (res[1] and "OK " or "ERR ") .. table.concat(out, "\t"), "w")
end

local function start_nudge(source)
    nudge_until = os.time() + NUDGE_SECONDS
    nudge_left = 1
    log("NUDGE start (" .. source .. ") " .. snapshot())
    set_frametime(NUDGE_FRAMETIME)
end
nudge = start_nudge -- callable from cmd.lua as nudge("cmd")
-- get_io() crashes the game under Playlunky, so use a Windows hotkey (also works while unfocused).
-- Plain F10 is a Windows system key and never fires; F8 is Overlunky's, so Ctrl+F10.
-- Registered on the first rendered frame: at script load the game window doesn't exist yet.
local hotkey_id

-- GUIFRAME keeps running while the game itself waits on sync
set_callback(function()
    if not hotkey_id then
        hotkey_id = set_hotkey(function() start_nudge("Ctrl+F10") end, KEY.OL_MOD_CTRL | KEY.F10)
        log("hotkey registered " .. tostring(hotkey_id))
    end

    -- Outside of a level (transition, loading, syncing): log every change, plus every 15th rendered frame
    if state.screen ~= SCREEN.LEVEL or state.loading ~= 0 then
        local key = string.format("%s/%s/%s/%s", state.screen, state.screen_next, state.loading, state.pause)
        tick = tick + 1
        if key ~= last_key or tick >= 15 or nudge_left > 0 then
            last_key, tick = key, 0
            log(snapshot())
        end
    end

    if nudge_left > 0 then
        if os.time() >= nudge_until then
            nudge_left = 0
            set_frametime() -- back to default
            log("NUDGE end " .. snapshot())
        end
    end

    poll = poll + 1
    if poll >= 10 then
        poll = 0
        run_command()
    end

    -- Count rendered frames, not engine frames: the engine counter may stop while stuck
    last_flush = last_flush + 1
    if last_flush >= 30 then
        last_flush = 0
        flush()
    end
end, ON.GUIFRAME)

for _, screen in ipairs({ "TRANSITION", "LOADING", "LEVEL", "CAMP", "ONLINE_LOADING", "ONLINE_LOBBY" }) do
    set_callback(function() log("EVENT ON." .. screen .. " " .. snapshot()) end, ON[screen])
end

write_file(LOG, "", "w") -- fresh log every launch
log("probe loaded " .. snapshot())
