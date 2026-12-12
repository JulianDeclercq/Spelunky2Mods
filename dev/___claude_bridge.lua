meta = {
    name = "___claude_bridge",
    description = "DEV ONLY. Runs Lua sent over UDP from 127.0.0.1 and replies with the result. Needs unsafe mode.",
    author = "Jools",
    unsafe = true
}

local HOST, PORT = "127.0.0.1", 39393
local server, interval

local function to_text(v)
    if type(v) == "table" then
        local ok, s = pcall(json.encode, v)
        if ok then return s end
    end
    return tostring(v)
end

-- Run a chunk; try it as an expression first so "state.theme" returns a value
local function run(code)
    local fn = load("return " .. code, "bridge", "t", _G)
    if not fn then
        local err
        fn, err = load(code, "bridge", "t", _G)
        if not fn then return "ERR " .. err end
    end
    local out = {}
    local results = table.pack(pcall(fn))
    if not results[1] then return "ERR " .. tostring(results[2]) end
    for i = 2, results.n do out[#out + 1] = to_text(results[i]) end
    return "OK " .. table.concat(out, "\t")
end

-- dev_load(path): run a mod file inside the bridge, replacing callbacks from its previous dev_load
local loaded = {}
function dev_load(path)
    for _, id in ipairs(loaded[path] or {}) do clear_callback(id) end
    local ids, real_cb, real_iv = {}, set_callback, set_global_interval
    set_callback = function(...) local id = real_cb(...); ids[#ids + 1] = id; return id end
    set_global_interval = function(...) local id = real_iv(...); ids[#ids + 1] = id; return id end
    local saved_meta = meta
    local ok, err = pcall(dofile, path)
    set_callback, set_global_interval, meta = real_cb, real_iv, saved_meta
    loaded[path] = ids
    return ok and ("loaded " .. #ids .. " callbacks") or ("ERR " .. tostring(err))
end

local function stop()
    if server then server:close() end
    if interval then clear_callback(interval) end
    server, interval = nil, nil
end

local function start()
    stop()
    server = UdpServer:new(HOST, PORT)
    if not server:is_open() then
        print("Claude Bridge: failed to open " .. HOST .. ":" .. PORT .. " " .. server:last_error_str())
        return
    end
    print("Claude Bridge listening on " .. server:address())
    -- Poll every frame, on the game thread
    interval = set_global_interval(function()
        local ret
        repeat
            ret = server:read(function(msg, src)
                -- message format: "<id>\n<lua code>", reply "<id>\n<OK|ERR> <result>"
                local id, code = msg:match("^(%d+)\n(.*)$")
                if not id then id, code = "0", msg end
                server:send(id .. "\n" .. run(code), src)
            end)
        until ret == -1
    end, 1)
end

start()
set_callback(start, ON.LOAD)
set_callback(start, ON.SCRIPT_ENABLE)
set_callback(stop, ON.SCRIPT_DISABLE)
