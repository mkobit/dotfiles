local M = {}

M.defaults = {
  prefix_ttl_ms = 5 * 60 * 1000,
  issues_ttl_ms = 45 * 1000,
  detail_ttl_ms = 30 * 1000,
}

local _runner = nil
local _state = {}

local function now_ms()
  return vim.uv.now()
end

local function trim(s)
  if not s then
    return ""
  end
  return (s:gsub("^%s+", ""):gsub("%s+$", ""))
end

local function escape_lua_pattern(str)
  return (str:gsub("([%(%)%.%%%+%-%*%?%[%]%^%$])", "%%%1"))
end

function M._set_runner(fn)
  _runner = fn
end

function M._reset()
  _state = {}
end

local function run_cmd(cmd, opts, on_exit)
  local runner = _runner or vim.system
  return runner(cmd, opts, on_exit)
end

--- Resolve the nearest directory containing `.beads`.
--- Checks the buffer's path first, then falls back to `getcwd()` so `/tmp`
--- Zellij `EditScrollback` buffers inherit the active pane's repository.
---@param bufnr? integer
---@param cwd? string
---@return string|nil
function M.resolve_root(bufnr, cwd)
  local root = nil
  if bufnr and vim.api.nvim_buf_is_valid(bufnr) then
    local name = vim.api.nvim_buf_get_name(bufnr)
    if name ~= "" then
      root = vim.fs.root(name, ".beads")
    end
  end
  if not root then
    local dir = cwd or vim.fn.getcwd()
    if dir and dir ~= "" then
      root = vim.fs.root(dir, ".beads")
    end
  end
  if root then
    return vim.fs.normalize(root)
  end
  return nil
end

--- Fallback prefix reader from `.beads/config.yaml` or `.beads/metadata.json`
--- when `bd config get issue_prefix` is unavailable or returns empty.
---@param root string
---@return string|nil
function M.read_prefix_fallback(root)
  local config_path = root .. "/.beads/config.yaml"
  if vim.fn.filereadable(config_path) == 1 then
    local ok, lines = pcall(vim.fn.readfile, config_path)
    if ok and lines then
      for _, line in ipairs(lines) do
        local stripped = line:gsub("#.*$", "")
        local val = stripped:match("^%s*issue[%-%_]prefix%s*:%s*[\"']?([%w_%-]+)[\"']?%s*$")
        if val and val ~= "" then
          return val
        end
      end
    end
  end

  local meta_path = root .. "/.beads/metadata.json"
  if vim.fn.filereadable(meta_path) == 1 then
    local ok_read, lines = pcall(vim.fn.readfile, meta_path)
    if ok_read and lines then
      local ok_json, decoded = pcall(vim.json.decode, table.concat(lines, "\n"))
      if ok_json and type(decoded) == "table" and type(decoded.dolt_database) == "string" and decoded.dolt_database ~= "" then
        return decoded.dolt_database
      end
    end
  end

  return nil
end

local function get_root_state(root)
  local st = _state[root]
  if not st then
    st = {
      prefix = nil,
      prefix_at = 0,
      prefix_inflight = nil,
      issues = nil,
      issues_at = 0,
      issues_inflight = nil,
      details = {},
      details_inflight = {},
    }
    _state[root] = st
  end
  return st
end

function M.peek_state(root)
  return _state[root]
end

function M.peek_issue(root, id)
  local st = _state[root]
  if not st then
    return nil
  end
  local detail = st.details[id]
  if detail and detail.data then
    return detail.data
  end
  if st.issues then
    return st.issues[id]
  end
  return nil
end

--- Find all repo-scoped Bead IDs in a single line.
--- Returns 0-indexed half-open byte column spans `{ id, start_col, end_col }`.
---@param line string
---@param prefix string
---@return table[]
function M.find_ids_in_line(line, prefix)
  if not line or line == "" or not prefix or prefix == "" then
    return {}
  end

  local matches = {}
  local escaped = escape_lua_pattern(prefix)
  local base_pattern = escaped .. "%-([a-z0-9]+)"
  local pos = 1
  local len = #line

  while pos <= len do
    local s, e, suffix = line:find(base_pattern, pos)
    if not s then
      break
    end

    -- Extend across hierarchical child segments (.1, .12.3, etc.)
    local cur_end = e
    while cur_end < len do
      local seg_s, seg_e = line:find("^%.%d+", cur_end + 1)
      if seg_s then
        cur_end = seg_e
      else
        break
      end
    end

    local left_ok = (s == 1) or not line:sub(s - 1, s - 1):match("[%w_%.%/%-]")
    local right_ok = (cur_end == len) or not line:sub(cur_end + 1, cur_end + 1):match("[%w_%-]")
    local suffix_ok = (#suffix >= 2) or (suffix:match("^%d+$") ~= nil)

    if left_ok and right_ok and suffix_ok then
      matches[#matches + 1] = {
        id = line:sub(s, cur_end),
        start_col = s - 1,
        end_col = cur_end,
      }
      pos = cur_end + 1
    else
      pos = s + 1
    end
  end

  return matches
end

--- Return the Bead ID under 0-indexed byte column `col`, or nil.
---@param line string
---@param col integer
---@param prefix string
---@return string|nil
function M.id_at_col(line, col, prefix)
  local matches = M.find_ids_in_line(line, prefix)
  for _, m in ipairs(matches) do
    if col >= m.start_col and col < m.end_col then
      return m.id
    end
  end
  return nil
end

--- Fetch the repository's Beads issue prefix asynchronously (cached + deduped).
---@param root string
---@param cb fun(prefix: string|nil)
function M.get_prefix(root, cb)
  local st = get_root_state(root)
  local now = now_ms()
  if st.prefix ~= nil and (now - st.prefix_at) < M.defaults.prefix_ttl_ms then
    cb(st.prefix or nil)
    return
  end

  if st.prefix_inflight then
    st.prefix_inflight[#st.prefix_inflight + 1] = cb
    return
  end

  st.prefix_inflight = { cb }
  run_cmd({ "bd", "-C", root, "config", "get", "issue_prefix" }, { text = true }, function(res)
    vim.schedule(function()
      local prefix = nil
      if res and res.code == 0 then
        local out = trim(res.stdout)
        if out ~= "" then
          prefix = out
        end
      end
      if not prefix then
        prefix = M.read_prefix_fallback(root)
      end

      st.prefix = prefix or false
      st.prefix_at = now_ms()
      local cbs = st.prefix_inflight or {}
      st.prefix_inflight = nil
      for _, fn in ipairs(cbs) do
        fn(prefix)
      end
    end)
  end)
end

--- Fetch all issues for `root` asynchronously (cached + deduped).
---@param root string
---@param cb fun(issues: table<string, table>|nil)
function M.get_issues(root, cb)
  local st = get_root_state(root)
  local now = now_ms()
  if st.issues ~= nil and (now - st.issues_at) < M.defaults.issues_ttl_ms then
    cb(st.issues)
    return
  end

  if st.issues_inflight then
    st.issues_inflight[#st.issues_inflight + 1] = cb
    return
  end

  st.issues_inflight = { cb }
  run_cmd({ "bd", "-C", root, "list", "--all", "--json", "--limit", "0" }, { text = true }, function(res)
    vim.schedule(function()
      local map = st.issues or {}
      if res and res.code == 0 and res.stdout and res.stdout ~= "" then
        local ok, decoded = pcall(vim.json.decode, res.stdout)
        if ok and type(decoded) == "table" then
          map = {}
          for _, item in ipairs(decoded) do
            if type(item) == "table" and type(item.id) == "string" then
              map[item.id] = item
            end
          end
        end
      end

      st.issues = map
      st.issues_at = now_ms()
      local cbs = st.issues_inflight or {}
      st.issues_inflight = nil
      for _, fn in ipairs(cbs) do
        fn(st.issues)
      end
    end)
  end)
end

--- Ensure both prefix and issue index are loaded for `root`.
---@param root string
---@param cb? fun(prefix: string|nil, issues: table<string, table>|nil)
function M.ensure_loaded(root, cb)
  local pending = 2
  local resolved_prefix = nil
  local resolved_issues = nil

  local function finish()
    pending = pending - 1
    if pending == 0 and cb then
      cb(resolved_prefix, resolved_issues)
    end
  end

  M.get_prefix(root, function(prefix)
    resolved_prefix = prefix
    finish()
  end)
  M.get_issues(root, function(issues)
    resolved_issues = issues
    finish()
  end)
end

--- Fetch detailed issue JSON via `bd show --id=<id> --json --brief-deps`.
---@param root string
---@param id string
---@param cb fun(issue: table|nil, err: string|nil)
function M.get_issue_detail(root, id, cb)
  local st = get_root_state(root)
  local cached = st.details[id]
  if cached and (now_ms() - cached.at) < M.defaults.detail_ttl_ms then
    cb(cached.data, nil)
    return
  end

  if st.details_inflight[id] then
    st.details_inflight[id][#st.details_inflight[id] + 1] = cb
    return
  end

  st.details_inflight[id] = { cb }
  run_cmd({ "bd", "-C", root, "show", "--id=" .. id, "--json", "--brief-deps" }, { text = true }, function(res)
    vim.schedule(function()
      local issue = nil
      local err = nil
      if res and res.code == 0 and res.stdout and res.stdout ~= "" then
        local ok, decoded = pcall(vim.json.decode, res.stdout)
        if ok and type(decoded) == "table" then
          if decoded[1] and type(decoded[1]) == "table" then
            issue = decoded[1]
          elseif decoded.id then
            issue = decoded
          end
        end
      else
        err = (res and trim(res.stderr)) or "bd show failed"
      end

      if issue then
        st.details[id] = { data = issue, at = now_ms() }
        if st.issues then
          st.issues[id] = issue
        end
      end

      local cbs = st.details_inflight[id] or {}
      st.details_inflight[id] = nil
      for _, fn in ipairs(cbs) do
        fn(issue, err)
      end
    end)
  end)
end

--- Invalidate cached state for `root` (or all roots if nil) and optionally reload.
---@param root? string
---@param cb? fun()
function M.refresh(root, cb)
  if root then
    local st = _state[root]
    if st then
      st.prefix_at = 0
      st.issues_at = 0
      st.details = {}
    end
    M.ensure_loaded(root, function()
      if cb then
        cb()
      end
    end)
  else
    for r, st in pairs(_state) do
      st.prefix_at = 0
      st.issues_at = 0
      st.details = {}
      M.ensure_loaded(r)
    end
    if cb then
      cb()
    end
  end
end

return M
