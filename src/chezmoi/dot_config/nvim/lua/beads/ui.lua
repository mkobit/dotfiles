local client = require("beads.client")
local highlight = require("beads.highlight")

local M = {}

local STATUS_ICON = {
  open = "○",
  in_progress = "◐",
  blocked = "●",
  closed = "✓",
  deferred = "◇",
}

local _termbud_has_beads = nil
local _system_fn = nil

function M._set_system(fn)
  _system_fn = fn
end

function M._reset()
  _termbud_has_beads = nil
end

local function system_call(cmd, opts, cb)
  local fn = _system_fn or vim.system
  return fn(cmd, opts, cb)
end

---@param status string|nil
---@return string
function M.status_icon(status)
  return STATUS_ICON[status or ""] or "•"
end

--- Render a Bead issue table into Markdown lines for the floating preview.
---@param issue table
---@param opts? { loading?: boolean }
---@return string[]
function M.format_issue_markdown(issue, opts)
  opts = opts or {}
  local lines = {}
  local icon = M.status_icon(issue.status)
  local title = issue.title or "(untitled)"
  lines[#lines + 1] = string.format("### %s %s — %s", icon, issue.id or "?", title)

  local meta = {}
  if issue.status then
    meta[#meta + 1] = "**Status:** `" .. issue.status .. "`"
  end
  if issue.priority ~= nil then
    meta[#meta + 1] = "**Priority:** `P" .. tostring(issue.priority) .. "`"
  end
  if issue.issue_type then
    meta[#meta + 1] = "**Type:** `" .. issue.issue_type .. "`"
  end
  if issue.assignee and issue.assignee ~= "" then
    meta[#meta + 1] = "**Assignee:** " .. issue.assignee
  end
  if #meta > 0 then
    lines[#lines + 1] = table.concat(meta, " | ")
  end

  if issue.description and issue.description ~= "" then
    lines[#lines + 1] = ""
    for dl in (issue.description .. "\n"):gmatch("([^\n]*)\n") do
      lines[#lines + 1] = dl
    end
  end

  if issue.parent and issue.parent ~= "" then
    lines[#lines + 1] = ""
    lines[#lines + 1] = "**Parent:** `" .. issue.parent .. "`"
  end

  if type(issue.dependencies) == "table" and #issue.dependencies > 0 then
    lines[#lines + 1] = ""
    lines[#lines + 1] = "**Dependencies:**"
    for _, dep in ipairs(issue.dependencies) do
      local dep_id = dep.id or dep.depends_on_id
      if dep_id then
        local dep_icon = M.status_icon(dep.status)
        local rel = dep.dependency_type or dep.type or "rel"
        local dep_title = dep.title and (" — " .. dep.title) or ""
        local prio = dep.priority ~= nil and (" P" .. tostring(dep.priority)) or ""
        lines[#lines + 1] = string.format("- %s `%s` (%s%s)%s", dep_icon, dep_id, rel, prio, dep_title)
      end
    end
  end

  if issue.comment_count and issue.comment_count > 0 then
    lines[#lines + 1] = ""
    lines[#lines + 1] = string.format("**Comments:** %d", issue.comment_count)
  end

  if opts.loading then
    lines[#lines + 1] = ""
    lines[#lines + 1] = "_Loading details…_"
  end

  lines[#lines + 1] = ""
  lines[#lines + 1] = "_`<CR>` jump to ID · `z` open in Zellij · `q` close_"
  return lines
end

--- Resolve Bead ID under the cursor in `bufnr` / `winid`.
---@param bufnr? integer
---@param winid? integer
---@return string|nil root
---@return string|nil id
function M.cursor_bead(bufnr, winid)
  bufnr = bufnr or vim.api.nvim_get_current_buf()
  winid = winid or vim.api.nvim_get_current_win()

  local root = vim.b[bufnr].beads_root
  if root == nil then
    root = highlight.buf_root(bufnr)
  elseif root == false then
    root = nil
  end
  if not root then
    return nil, nil
  end

  local st = client.peek_state(root)
  local prefix = st and st.prefix or nil
  if not prefix then
    prefix = client.read_prefix_fallback(root)
  end
  if not prefix then
    return root, nil
  end

  local cursor = vim.api.nvim_win_get_cursor(winid)
  local line = vim.api.nvim_buf_get_lines(bufnr, cursor[1] - 1, cursor[1], false)[1] or ""
  local id = client.id_at_col(line, cursor[2], prefix)
  if not id then
    return root, nil
  end

  if st and st.issues and next(st.issues) and not st.issues[id] then
    return root, nil
  end

  return root, id
end

--- Build the viewer command for a Bead ID.
--- Uses `termbud beads show <id>` when available, otherwise `bd show --id=<id> --watch`.
---@param id string
---@param has_termbud_beads boolean
---@return string[]
function M.build_viewer_cmd(id, has_termbud_beads)
  if has_termbud_beads then
    return { "termbud", "beads", "show", id }
  end
  return { "bd", "show", "--id=" .. id, "--watch" }
end

--- Build the `zellij run` command to open a Bead in a floating pane.
---@param root string
---@param id string
---@param viewer_cmd string[]
---@return string[]
function M.build_zellij_cmd(root, id, viewer_cmd)
  local cmd = {
    "zellij",
    "run",
    "--floating",
    "--close-on-exit",
    "--cwd",
    root,
    "--name",
    "bead:" .. id,
    "--",
  }
  for _, arg in ipairs(viewer_cmd) do
    cmd[#cmd + 1] = arg
  end
  return cmd
end

local function detect_termbud_beads(cb)
  if _termbud_has_beads ~= nil then
    cb(_termbud_has_beads)
    return
  end
  if vim.fn.executable("termbud") ~= 1 then
    _termbud_has_beads = false
    cb(false)
    return
  end
  system_call({ "termbud", "beads", "--help" }, { text = true }, function(res)
    vim.schedule(function()
      _termbud_has_beads = (res and res.code == 0) or false
      cb(_termbud_has_beads)
    end)
  end)
end

--- Open a read-only Neovim scratch split showing `bd show --no-color`.
---@param root string
---@param id string
function M.open_scratch_split(root, id)
  vim.cmd("botright new")
  local bufnr = vim.api.nvim_get_current_buf()
  local winid = vim.api.nvim_get_current_win()
  vim.bo[bufnr].buftype = "nofile"
  vim.bo[bufnr].bufhidden = "wipe"
  vim.bo[bufnr].swapfile = false
  vim.bo[bufnr].filetype = "beads"
  vim.b[bufnr].beads_root = root
  vim.b[bufnr].beads_id = id

  vim.api.nvim_buf_set_lines(bufnr, 0, -1, false, { "Loading " .. id .. "…" })
  vim.bo[bufnr].modifiable = false

  local close = function()
    if vim.api.nvim_win_is_valid(winid) then
      pcall(vim.api.nvim_win_close, winid, true)
    end
  end
  vim.keymap.set("n", "q", close, { buffer = bufnr, silent = true, desc = "Close Beads view" })
  vim.keymap.set("n", "<Esc>", close, { buffer = bufnr, silent = true, desc = "Close Beads view" })

  system_call({ "bd", "-C", root, "show", "--id=" .. id, "--no-color" }, { text = true }, function(res)
    vim.schedule(function()
      if not vim.api.nvim_buf_is_valid(bufnr) then
        return
      end
      local out = (res and res.code == 0 and res.stdout) or ((res and res.stderr) or ("Failed to load " .. id))
      local lines = vim.split(out, "\n", { plain = true })
      vim.bo[bufnr].modifiable = true
      vim.api.nvim_buf_set_lines(bufnr, 0, -1, false, lines)
      vim.bo[bufnr].modifiable = false
    end)
  end)
end

--- Open a Bead in a Zellij floating pane when inside Zellij, or a Neovim scratch split otherwise.
---@param root string
---@param id string
function M.open_bead(root, id)
  if vim.env.ZELLIJ and vim.env.ZELLIJ ~= "" and vim.fn.executable("zellij") == 1 then
    detect_termbud_beads(function(has_tb)
      local viewer_cmd = M.build_viewer_cmd(id, has_tb)
      local zellij_cmd = M.build_zellij_cmd(root, id, viewer_cmd)
      system_call(zellij_cmd, { text = true }, function(res)
        if res and res.code ~= 0 then
          vim.schedule(function()
            vim.notify("beads: zellij run failed: " .. (res.stderr or ""), vim.log.levels.WARN)
          end)
        end
      end)
    end)
    return
  end

  M.open_scratch_split(root, id)
end

local function show_float(root, id)
  local summary = client.peek_issue(root, id)
  local initial_lines
  if summary then
    initial_lines = M.format_issue_markdown(summary, { loading = summary.dependencies == nil })
  else
    initial_lines = {
      string.format("### • %s", id),
      "",
      "_Loading details…_",
    }
  end

  local fbuf, fwin = vim.lsp.util.open_floating_preview(initial_lines, "markdown", {
    border = "rounded",
    focus_id = "beads_hover",
    max_width = 84,
    max_height = 24,
  })
  if not fbuf or not vim.api.nvim_buf_is_valid(fbuf) then
    return
  end

  vim.b[fbuf].beads_hover = true
  vim.b[fbuf].beads_root = root
  vim.b[fbuf].beads_id = id

  local close = function()
    if fwin and vim.api.nvim_win_is_valid(fwin) then
      pcall(vim.api.nvim_win_close, fwin, true)
    end
  end

  vim.keymap.set("n", "q", close, { buffer = fbuf, silent = true, desc = "Close Beads hover" })
  vim.keymap.set("n", "<Esc>", close, { buffer = fbuf, silent = true, desc = "Close Beads hover" })
  vim.keymap.set("n", "z", function()
    local _, target_id = M.cursor_bead(fbuf, fwin)
    local open_id = target_id or vim.b[fbuf].beads_id or id
    close()
    M.open_bead(root, open_id)
  end, { buffer = fbuf, silent = true, desc = "Open Bead in Zellij floating pane" })

  vim.keymap.set("n", "<CR>", function()
    local _, target_id = M.cursor_bead(fbuf, fwin)
    if target_id and target_id ~= vim.b[fbuf].beads_id then
      close()
      show_float(root, target_id)
    end
  end, { buffer = fbuf, silent = true, desc = "Jump to referenced Bead ID" })

  client.get_issue_detail(root, id, function(issue, err)
    if not vim.api.nvim_buf_is_valid(fbuf) or vim.b[fbuf].beads_id ~= id then
      return
    end
    local updated
    if issue then
      updated = M.format_issue_markdown(issue, { loading = false })
    elseif summary then
      updated = M.format_issue_markdown(summary, { loading = false })
    else
      updated = {
        string.format("### ! %s", id),
        "",
        err or "Issue not found",
      }
    end
    vim.bo[fbuf].modifiable = true
    vim.api.nvim_buf_set_lines(fbuf, 0, -1, false, updated)
    vim.bo[fbuf].modifiable = false

    if fwin and vim.api.nvim_win_is_valid(fwin) then
      local height = math.min(math.max(#updated, 3), 24)
      pcall(vim.api.nvim_win_set_height, fwin, height)
    end
  end)
end

--- Hover the Bead ID under cursor. Returns true if handled, false otherwise.
---@return boolean
function M.hover()
  local root, id = M.cursor_bead()
  if not root or not id then
    return false
  end
  show_float(root, id)
  return true
end

--- Open the Bead ID under cursor (or explicit `id`) in Zellij or a scratch split.
---@param explicit_id? string
---@return boolean
function M.open_under_cursor(explicit_id)
  local bufnr = vim.api.nvim_get_current_buf()
  local root, id = M.cursor_bead(bufnr, vim.api.nvim_get_current_win())
  if explicit_id and explicit_id ~= "" then
    root = root or highlight.buf_root(bufnr)
    id = explicit_id
  end
  if not root or not id then
    vim.notify("beads: no Bead ID under cursor", vim.log.levels.INFO)
    return false
  end
  M.open_bead(root, id)
  return true
end

return M
