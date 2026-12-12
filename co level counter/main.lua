meta.name = "CO Level Counter"
meta.version = "1.0"
meta.description = "Counts every Cosmic Ocean level you complete, across all runs. Shown in the top HUD bar, next to the money, while you're in the Cosmic Ocean."
meta.author = "Jools"

local total = 0
local inCosmicOcean = false -- true while playing a CO level that hasn't been exited yet

local function count_completion()
    if not inCosmicOcean then return end
    inCosmicOcean = false -- only count each level once
    total = total + 1
    save_script()
end

-- Remember whether the level we just entered is a Cosmic Ocean level
set_callback(function()
    inCosmicOcean = state.theme == THEME.COSMIC_OCEAN
end, ON.LEVEL)

-- Exiting a CO level goes to the transition screen
set_callback(count_completion, ON.TRANSITION)
-- Exiting 7-98, the last CO level, goes to the constellation ending instead of a transition
set_callback(count_completion, ON.CONSTELLATION)

-- Dying doesn't count
set_callback(function()
    inCosmicOcean = false
end, ON.DEATH)

-- Persist the lifetime total
set_callback(function(ctx)
    ctx:save(tostring(total))
end, ON.SAVE)

set_callback(function(ctx)
    total = tonumber(ctx:load()) or 0
end, ON.LOAD)

-- HUD element: orb icon + count, one element slot left of the money in the top bar, only in the Cosmic Ocean
local ORB_TEXTURE, ORB_ROW, ORB_COLUMN = TEXTURE.DATA_TEXTURES_ITEMS_0, 14, 11 -- the floating Cosmic Ocean orb

set_callback(function(render_ctx, hud)
    if state.screen ~= SCREEN.LEVEL or state.theme ~= THEME.COSMIC_OCEAN then return end

    -- Everything is measured from the vanilla dollar icon, so we follow the HUD size and layout
    local dollar = hud.data.dollar_icon
    local w = dollar.destination_top_right_x - dollar.destination_bottom_left_x -- icon slot, wider than the drawn icon
    local h = dollar.destination_top_right_y - dollar.destination_bottom_left_y
    local x, y = dollar.x - w * 2.85, dollar.y -- same distance as between the vanilla elements
    local color = Color:new(1, 1, 1, hud.data.money.dim and 0.73 or 1) -- dim together with the money

    -- Orb, the size of the vanilla icons
    local iconW, iconH = w * 0.65, h * 0.65
    render_ctx:draw_screen_texture(ORB_TEXTURE, ORB_ROW, ORB_COLUMN, x - iconW / 2, y + iconH / 2, x + iconW / 2, y - iconH / 2, color)

    -- Number, placed and sized like the money digits
    local scale = w * 0.0075
    render_ctx:draw_text(tostring(total), x + w * 0.51, y, scale, scale, color, VANILLA_TEXT_ALIGNMENT.LEFT, VANILLA_FONT_STYLE.NORMAL)
end, ON.RENDER_POST_HUD)
