local client = require("beads.client")
local highlight = require("beads.highlight")
local ui = require("beads.ui")

local M = {}

local _setup_done = false

local function fallback_hover()
  local clients = vim.lsp.get_clients({ bufnr = 0, method = "textDocument/hover" })
  if #clients > 0 then
    vim.lsp.buf.hover()
  else
    pcall(vim.cmd, "normal! K")
  end
end

function M.hover_or_fallback()
  if ui.hover() then
    return
  end
  fallback_hover()
end

---@param opts? table
function M.setup(opts)
  opts = opts or {}
  if _setup_done then
    return
  end
  _setup_done = true

  highlight.enable()

  local group = vim.api.nvim_create_augroup("BeadsNvim", { clear = true })

  vim.api.nvim_create_autocmd("ColorScheme", {
    group = group,
    callback = function()
      highlight.define_highlights()
    end,
  })

  vim.api.nvim_create_autocmd({ "BufEnter", "BufWinEnter" }, {
    group = group,
    callback = function(ev)
      if vim.bo[ev.buf].buftype ~= "" then
        return
      end
      local root = highlight.buf_root(ev.buf)
      if root then
        client.ensure_loaded(root)
      end
    end,
  })

  vim.api.nvim_create_autocmd("DirChanged", {
    group = group,
    callback = function()
      highlight.clear_buf_root(vim.api.nvim_get_current_buf())
    end,
  })

  vim.api.nvim_create_user_command("BeadsHover", function()
    if not ui.hover() then
      vim.notify("beads: no Bead ID under cursor", vim.log.levels.INFO)
    end
  end, { desc = "Show Beads issue hover preview under cursor" })

  vim.api.nvim_create_user_command("BeadsOpen", function(cmd_opts)
    local id = cmd_opts.args ~= "" and cmd_opts.args or nil
    ui.open_under_cursor(id)
  end, { nargs = "?", desc = "Open Beads issue in Zellij floating pane or scratch split" })

  vim.api.nvim_create_user_command("BeadsRefresh", function()
    local root = highlight.buf_root(vim.api.nvim_get_current_buf())
    client.refresh(root, function()
      vim.notify("beads: cache refreshed", vim.log.levels.INFO)
    end)
  end, { desc = "Refresh cached Beads issues for the current repository" })

  if opts.keymaps ~= false then
    vim.keymap.set("n", "K", M.hover_or_fallback, {
      silent = true,
      desc = "Beads hover preview (falls back to K)",
    })
    vim.keymap.set("n", "gB", function()
      ui.open_under_cursor()
    end, {
      silent = true,
      desc = "Open Bead in Zellij floating pane",
    })
  end
end

return M
