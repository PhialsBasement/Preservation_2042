-- What a script sees besides the game's own functions. Runs once per
-- match, before the script, and hands back what the DLL calls.
local find, log, clock, take = ...
local exports, timers, lastTimer = {}, {}, 0

function print(...)
    local words = {}
    for i = 1, select("#", ...) do
        words[i] = tostring((select(i, ...)))
    end
    log(table.concat(words, " "))
end

-- an async function of TypeScript hands back a promise, whose error
-- nobody would hear of otherwise
local function watchPromise(promise)
    if type(promise) ~= "table" or type(promise.catch) ~= "function" then
        return
    end
    promise:catch(function(_, problem)
        log(tostring(problem))
    end)
end

-- runs a part of the script, whose error ends only that part
local function guard(part, ...)
    local fine, result = pcall(part, ...)
    if not fine then
        log(tostring(result))
        return
    end
    watchPromise(result)
    return result
end

function setTimeout(run, milliseconds)
    lastTimer = lastTimer + 1
    timers[lastTimer] = { run = run, due = clock() + (milliseconds or 0) }
    return lastTimer
end

function clearTimeout(id)
    timers[id] = nil
end

-- the game's functions and enums, looked up the first time they are used
mod = setmetatable({}, {
    __index = function(self, name)
        local found = find(name)
        rawset(self, name, found)
        return found
    end,
})

-- the game's lists arrive as Lua tables, so these need no game call
function mod.CountOf(list)
    return #list
end

function mod.ValueInArray(list, index)
    return list[index + 1]
end

function mod.RandomValueInArray(list)
    return #list > 0 and list[math.random(#list)] or nil
end

local compile = loadstring

local function load(source)
    local chunk, problem = compile(source, "=script")
    if not chunk then
        log(problem)
        return
    end
    local result = guard(chunk)
    if type(result) ~= "table" then
        log("not started, it has to return a table of functions")
        return
    end
    exports = result
    log("started")
end

local function raise(event, ...)
    if exports[event] then
        guard(exports[event], ...)
    end
end

local function deliver(event, ...)
    if event then
        raise(event, ...)
    end
    return event
end

local function tick()
    while deliver(take()) do end
    local now, due = clock(), {}
    for id, timer in pairs(timers) do
        if timer.due <= now then
            due[#due + 1] = id
        end
    end
    table.sort(due)
    for _, id in ipairs(due) do
        local timer = timers[id]
        timers[id] = nil
        if timer then
            guard(timer.run)
        end
    end
    raise("OngoingGlobal")
end

-- for when the DLL had to step in
local function drop()
    log("stopped, it took too long")
    exports, timers = {}, {}
end

-- TypeScript's Error asks for its caller and a trace. the rest of debug
-- can reach into the DLL
debug = { traceback = debug.traceback, getinfo = function() end }

-- these could run compiled Lua, which is able to crash the game
for _, name in ipairs({ "dofile", "loadfile", "load", "loadstring", "jit" }) do
    _G[name] = nil
end

return load, tick, drop
