meta.name = "CO Lifetime Level Counter"
meta.version = "1.0"
meta.description = "Counts every Cosmic Ocean level you complete across all runs and shows the lifetime total in the HUD next to your money."
meta.author = "Jools"

local total = 0
local inCosmicOcean = false

local function count_completion()
    if not inCosmicOcean then return end
    inCosmicOcean = false -- only count each level once
    total = total + 1
    save_script()
end

set_callback(function()
    inCosmicOcean = state.theme == THEME.COSMIC_OCEAN
end, ON.LEVEL)

set_callback(count_completion, ON.TRANSITION)
-- 7-98 goes to the constellation instead of a transition
set_callback(count_completion, ON.CONSTELLATION)

-- dying doesn't count
set_callback(function()
    inCosmicOcean = false
end, ON.DEATH)

set_callback(function(ctx)
    ctx:save(tostring(total))
end, ON.SAVE)

set_callback(function(ctx)
    total = tonumber(ctx:load()) or 0
end, ON.LOAD)

local ORB_TEXTURE, ORB_ROW, ORB_COLUMN = TEXTURE.DATA_TEXTURES_ITEMS_0, 14, 11 -- CO orb

set_callback(function(render_ctx, hud)
    if state.screen ~= SCREEN.LEVEL or state.theme ~= THEME.COSMIC_OCEAN then return end

    -- position everything relative to the dollar icon so it follows the HUD scale
    local dollar = hud.data.dollar_icon
    local w = dollar.destination_top_right_x - dollar.destination_bottom_left_x
    local h = dollar.destination_top_right_y - dollar.destination_bottom_left_y
    local x, y = dollar.x - w * 2.85, dollar.y -- one slot left of the money
    local color = Color:new(1, 1, 1, hud.data.money.dim and 0.73 or 1) -- dim along with the money

    local iconW, iconH = w * 0.65, h * 0.65
    render_ctx:draw_screen_texture(ORB_TEXTURE, ORB_ROW, ORB_COLUMN, x - iconW / 2, y + iconH / 2, x + iconW / 2, y - iconH / 2, color)

    local scale = w * 0.0075
    render_ctx:draw_text(tostring(total), x + w * 0.51, y, scale, scale, color, VANILLA_TEXT_ALIGNMENT.LEFT, VANILLA_FONT_STYLE.NORMAL)
end, ON.RENDER_POST_HUD)
