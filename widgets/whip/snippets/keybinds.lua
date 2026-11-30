--# Whip crack on a fast double click, anywhere; a third fast click is a bigger slap.
-- (toggle: the whip button in the bar). Left clicks less than 250 ms apart form a chain:
-- the 2nd plays one of sounds/whip-1.wav, whip-2.wav, ... (random, never the same twice in a
-- row; scripts/import_whips.py makes them from any audio files), the 3rd sounds/whip-big.wav, and each tells the overlay
-- (overlay/shell.qml, watches $XDG_RUNTIME_DIR/whip.crack) to draw a lash at the cursor.
-- non_consuming + transparent: the clicks still reach the app. State lives in
-- ~/.local/state/whip-click ("on"/"off", missing = on), written by the bar button.
do
    local sounds = HOME .. "/.config/hypr/custom/sounds/"
    local state = HOME .. "/.local/state/whip-click"
    local event = (os.getenv("XDG_RUNTIME_DIR") or "/tmp") .. "/whip.crack"
    local chain, gen, n = 0, 0, 0

    -- the double-click variants present on disk: whip-1.wav, whip-2.wav, ... (stops at the first gap)
    local variants = {}
    while true do
        local path = sounds .. "whip-" .. (#variants + 1) .. ".wav"
        local f = io.open(path, "r")
        if not f then break end
        f:close()
        variants[#variants + 1] = path
    end
    math.randomseed(os.time())
    local last = 0
    local function next_variant()
        if #variants == 0 then return nil end
        if #variants == 1 then return variants[1] end
        local i
        if last == 0 then
            i = math.random(#variants)
        else
            i = math.random(#variants - 1)  -- skip the one played last
            if i >= last then i = i + 1 end
        end
        last = i
        return variants[i]
    end

    local function enabled()
        local f = io.open(state, "r")
        if not f then return true end
        local s = f:read("*l")
        f:close()
        return s ~= "off"
    end

    local function crack(level)  -- 1 = double click, 2 = triple click
        if not enabled() then return end
        n = n + 1
        local p = hl.get_cursor_pos()
        local f = p and io.open(event, "w")
        if f then
            f:write(string.format('{"x": %d, "y": %d, "level": %d, "t": %d}\n', math.floor(p.x), math.floor(p.y), level, n))
            f:close()
        end
        if level == 2 then
            hl.exec_cmd("pw-play --volume 0.8 " .. sounds .. "whip-big.wav")
        else
            local v = next_variant()
            if v then hl.exec_cmd("pw-play --volume 0.55 " .. v) end
        end
    end

    -- Whipping a Claude Code CLI also presses keys (scripts/whip-claude.sh, which only acts when
    -- the focused window is a kitty running claude): a double click moves the running command
    -- to the background and sends the typed message now; a triple click types "faster!" and
    -- sends it. The double click's keys wait until the chain ends, so a triple click doesn't
    -- fire both.
    local function keys(level)
        if not enabled() then return end
        hl.exec_cmd("bash " .. HOME .. "/.config/hypr/custom/scripts/whip-claude.sh " .. level)
    end

    hl.bind("mouse:272", function()
        gen = gen + 1
        chain = chain + 1
        if chain == 2 then crack(1) elseif chain == 3 then crack(2) end
        if chain >= 3 then
            chain = 0
            keys(2)
            return
        end
        local mine = gen
        hl.timer(function()
            if gen == mine then
                if chain == 2 then keys(1) end
                chain = 0
            end
        end, { timeout = 250, type = "oneshot" })
    end, { ignore_mods = true, non_consuming = true, transparent = true })
end
