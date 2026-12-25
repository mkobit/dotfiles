local client = require("beads.client")

local M = {}

M.ns = vim.api.nvim_create_namespace("beads_highlights")

local STATUS_HL = {
  open = "BeadsOpen",
  in_progress = "BeadsInProgress",
  blocked = "BeadsBlocked",
  closed = "BeadsClosed",
  deferred = "BeadsDeferred",
}

local _enabled = false
local _win_ctx = {}

function M.define_highlights()
  vim.api.nvim_set_hl(0, "BeadsOpen", { link = "DiagnosticInfo", default = true })
  vim.api.nvim_set_hl(0, "BeadsInProgress", { link = "DiagnosticWarn", default = true })
  vim.api.nvim_set_hl(0, "BeadsBlocked", { link = "DiagnosticError", default = true })
  vim.api.nvim_set_hl(0, "BeadsClosed", { link = "Comment", default = true })
  vim.api.nvim_set_hl(0, "BeadsDeferred", { link = "NonText", default = true })
  vim.api.nvim_set_hl(0, "BeadsDefault", { link = "Identifier", default = true })
end

---@param status string|nil
---@return string
function M.hl_for_status(status)
  if not status then
    return "BeadsDefault"
  end
  return STATUS_HL[status] or "BeadsDefault"
end

local function trigger_redraw()
  if vim.api.nvim__redraw then
    pcall(vim.api.nvim__redraw, { valid = false })
  else
    pcall(vim.cmd, "redraw")
  end
end

--- Return cached or newly resolved root for a buffer.
---@param bufnr integer
---@return string|nil
function M.buf_root(bufnr)
  if not vim.api.nvim_buf_is_valid(bufnr) then
    return nil
  end
  local cached = vim.b[bufnr].beads_root
  if cached ~= nil then
    return cached or nil
  end
  local root = client.resolve_root(bufnr)
  vim.b[bufnr].beads_root = root or false
  return root
end

function M.clear_buf_root(bufnr)
  if bufnr and vim.api.nvim_buf_is_valid(bufnr) then
    vim.b[bufnr].beads_root = nil
  end
end

--- Compute ephemeral extmark specs for a single line (also used by tests).
---@param line string
---@param prefix string
---@param issues table<string, table>
---@return table[]
function M.line_highlights(line, prefix, issues)
  if not line or line == "" or not prefix or prefix == "" or not issues then
    return {}
  end
  if not line:find(prefix, 1, true) then
    return {}
  end

  local result = {}
  local matches = client.find_ids_in_line(line, prefix)
  for _, m in ipairs(matches) do
    local issue = issues[m.id]
    if issue then
      result[#result + 1] = {
        id = m.id,
        start_col = m.start_col,
        end_col = m.end_col,
        hl_group = M.hl_for_status(issue.status),
      }
    end
  end
  return result
end

function M.enable()
  if _enabled then
    return
  end
  _enabled = true
  M.define_highlights()

  vim.api.nvim_set_decoration_provider(M.ns, {
    on_start = function()
      _win_ctx = {}
    end,
    on_win = function(_, winid, bufnr)
      if not vim.api.nvim_buf_is_valid(bufnr) then
        return false
      end
      if vim.b[bufnr].beads_disable or vim.b[bufnr].beads_hover then
        return false
      end
      local bt = vim.bo[bufnr].buftype
      if bt ~= "" then
        return false
      end

      local root = M.buf_root(bufnr)
      if not root then
        return false
      end

      local st = client.peek_state(root)
      if not st or st.prefix == nil or st.issues == nil then
        client.ensure_loaded(root, function()
          trigger_redraw()
        end)
        return false
      end

      if not st.prefix or not next(st.issues) then
        return false
      end

      _win_ctx[winid] = {
        prefix = st.prefix,
        issues = st.issues,
      }
      return true
    end,
    on_line = function(_, winid, bufnr, row)
      local ctx = _win_ctx[winid]
      if not ctx then
        return
      end
      local line = vim.api.nvim_buf_get_lines(bufnr, row, row + 1, false)[1]
      local spans = M.line_highlights(line, ctx.prefix, ctx.issues)
      for _, sp in ipairs(spans) do
        pcall(vim.api.nvim_buf_set_extmark, bufnr, M.ns, row, sp.start_col, {
          end_row = row,
          end_col = sp.end_col,
          hl_group = sp.hl_group,
          ephemeral = true,
          priority = 150,
        })
      end
    end,
  })
end

return M
