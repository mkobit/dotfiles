-- Headless Neovim test suite for lua/beads.
-- Run from the repo/worktree root:
--   nvim --headless -u NONE -l tests/nvim/beads_spec.lua

local root_dir = vim.fn.getcwd()
vim.opt.rtp:prepend(root_dir .. "/src/chezmoi/dot_config/nvim")

local client = require("beads.client")
local highlight = require("beads.highlight")
local ui = require("beads.ui")
local beads = require("beads")

local failures = {}
local passed = 0

local function assert_eq(actual, expected, msg)
  if not vim.deep_equal(actual, expected) then
    error(string.format("%s\n  expected: %s\n  actual:   %s", msg or "assert_eq failed", vim.inspect(expected), vim.inspect(actual)), 2)
  end
end

local function assert_true(cond, msg)
  if not cond then
    error(msg or "expected truthy value", 2)
  end
end

local function test(name, fn)
  client._reset()
  client._set_runner(nil)
  ui._reset()
  ui._set_system(nil)
  local ok, err = pcall(fn)
  if ok then
    passed = passed + 1
    io.write("PASS: " .. name .. "\n")
  else
    failures[#failures + 1] = { name = name, err = err }
    io.write("FAIL: " .. name .. "\n  " .. tostring(err) .. "\n")
  end
end

local function make_temp_beads_repo(config_lines, metadata_json)
  local dir = vim.fn.tempname()
  vim.fn.mkdir(dir .. "/.beads", "p")
  if config_lines then
    vim.fn.writefile(config_lines, dir .. "/.beads/config.yaml")
  end
  if metadata_json then
    vim.fn.writefile({ metadata_json }, dir .. "/.beads/metadata.json")
  end
  return vim.fs.normalize(dir)
end

test("find_ids_in_line matches valid IDs and rejects false positives", function()
  local line = "See dotfiles-g7l.6. Also (dotfiles-8jv), `dotfiles-42`, dotfiles-g7l.6.2: ok"
  local got = client.find_ids_in_line(line, "dotfiles")
  local ids = vim.tbl_map(function(m)
    return m.id
  end, got)
  assert_eq(ids, { "dotfiles-g7l.6", "dotfiles-8jv", "dotfiles-42", "dotfiles-g7l.6.2" }, "valid IDs")
  assert_eq(line:sub(got[1].start_col + 1, got[1].end_col), "dotfiles-g7l.6", "byte span 1")
  assert_eq(line:sub(got[4].start_col + 1, got[4].end_col), "dotfiles-g7l.6.2", "byte span 4")

  local noisy = "foo/dotfiles-g7l my.dotfiles-g7l dotfiles-sbx-rules dotfiles-g7l_extra dotfiles-a"
  assert_eq(client.find_ids_in_line(noisy, "dotfiles"), {}, "false positives rejected")

  -- Escapes Lua pattern characters in prefix
  local dashed = "check my-app.v1-ab12 in text"
  local dashed_ids = client.find_ids_in_line(dashed, "my-app.v1")
  assert_eq(#dashed_ids, 1, "escaped prefix match count")
  assert_eq(dashed_ids[1].id, "my-app.v1-ab12", "escaped prefix id")
end)

test("id_at_col locates Bead ID under cursor", function()
  local line = "◐ dotfiles-g7l.6 P0 title"
  -- "◐ " is 4 bytes in UTF-8 (3 bytes for ◐ + 1 space)
  local start = line:find("dotfiles", 1, true) - 1
  assert_eq(client.id_at_col(line, start, "dotfiles"), "dotfiles-g7l.6", "start of ID")
  assert_eq(client.id_at_col(line, start + 10, "dotfiles"), "dotfiles-g7l.6", "middle of ID")
  assert_eq(client.id_at_col(line, start - 1, "dotfiles"), nil, "before ID")
  assert_eq(client.id_at_col(line, start + #"dotfiles-g7l.6", "dotfiles"), nil, "after ID")
end)

test("resolve_root falls back to cwd for /tmp scrollback buffers", function()
  local repo = make_temp_beads_repo(nil, '{"dolt_database":"demo"}')
  local tmp_file = "/tmp/zellij-scrollback-" .. tostring(vim.uv.now()) .. ".txt"
  local buf = vim.api.nvim_create_buf(false, true)
  vim.api.nvim_buf_set_name(buf, tmp_file)

  local resolved = client.resolve_root(buf, repo)
  assert_eq(resolved, repo, "fallback to cwd when buffer is in /tmp")

  local outside = vim.fn.tempname()
  vim.fn.mkdir(outside, "p")
  assert_eq(client.resolve_root(buf, outside), nil, "nil when neither buffer nor cwd has .beads")

  vim.api.nvim_buf_delete(buf, { force = true })
end)

test("get_prefix deduplicates in-flight calls and falls back to config/metadata", function()
  local repo = make_temp_beads_repo({ '# comment', 'issue-prefix: "yamlpref"' }, '{"dolt_database":"metapref"}')
  local calls = 0
  local pending_cb = nil

  client._set_runner(function(cmd, _, on_exit)
    calls = calls + 1
    assert_eq(cmd, { "bd", "-C", repo, "config", "get", "issue_prefix" }, "bd command")
    pending_cb = on_exit
  end)

  local results = {}
  client.get_prefix(repo, function(p)
    results[#results + 1] = p
  end)
  client.get_prefix(repo, function(p)
    results[#results + 1] = p
  end)
  assert_eq(calls, 1, "in-flight dedup invokes bd once")

  pending_cb({ code = 0, stdout = "dotfiles\n", stderr = "" })
  vim.wait(200, function()
    return #results == 2
  end)
  assert_eq(results, { "dotfiles", "dotfiles" }, "both callbacks receive prefix")

  -- Fallback to config.yaml when bd fails
  client._reset()
  client._set_runner(function(_, _, on_exit)
    on_exit({ code = 1, stdout = "", stderr = "err" })
  end)
  local fallback_p = nil
  client.get_prefix(repo, function(p)
    fallback_p = p
  end)
  vim.wait(200, function()
    return fallback_p ~= nil
  end)
  assert_eq(fallback_p, "yamlpref", "fallback reads config.yaml")

  -- Fallback to metadata.json when config.yaml has no issue-prefix
  local repo2 = make_temp_beads_repo({ "# issue-prefix: commented" }, '{"dolt_database":"metapref"}')
  local fallback_p2 = nil
  client.get_prefix(repo2, function(p)
    fallback_p2 = p
  end)
  vim.wait(200, function()
    return fallback_p2 ~= nil
  end)
  assert_eq(fallback_p2, "metapref", "fallback reads metadata.json dolt_database")
end)

test("line_highlights filters to known issues and maps statuses", function()
  local issues = {
    ["dotfiles-a1b"] = { id = "dotfiles-a1b", status = "open" },
    ["dotfiles-c2d"] = { id = "dotfiles-c2d", status = "in_progress" },
    ["dotfiles-e3f"] = { id = "dotfiles-e3f", status = "blocked" },
    ["dotfiles-g4h"] = { id = "dotfiles-g4h", status = "closed" },
    ["dotfiles-i5j"] = { id = "dotfiles-i5j", status = "deferred" },
  }
  local line = "dotfiles-a1b dotfiles-c2d dotfiles-e3f dotfiles-g4h dotfiles-i5j dotfiles-zzz"
  local spans = highlight.line_highlights(line, "dotfiles", issues)
  assert_eq(#spans, 5, "unknown ID dotfiles-zzz is not highlighted")
  assert_eq(spans[1].hl_group, "BeadsOpen", "open hl")
  assert_eq(spans[2].hl_group, "BeadsInProgress", "in_progress hl")
  assert_eq(spans[3].hl_group, "BeadsBlocked", "blocked hl")
  assert_eq(spans[4].hl_group, "BeadsClosed", "closed hl")
  assert_eq(spans[5].hl_group, "BeadsDeferred", "deferred hl")
end)

test("hover opens floating markdown preview and upgrades asynchronously", function()
  local repo = make_temp_beads_repo(nil, '{"dolt_database":"dotfiles"}')
  client._set_runner(function(cmd, _, on_exit)
    if cmd[4] == "config" then
      on_exit({ code = 0, stdout = "dotfiles\n", stderr = "" })
    elseif cmd[4] == "list" then
      on_exit({
        code = 0,
        stdout = vim.json.encode({
          { id = "dotfiles-8jv.5", title = "Minimal Neovim Beads", status = "in_progress", priority = 2, issue_type = "task" },
        }),
        stderr = "",
      })
    elseif cmd[4] == "show" then
      on_exit({
        code = 0,
        stdout = vim.json.encode({
          {
            id = "dotfiles-8jv.5",
            title = "Minimal Neovim Beads",
            description = "Scrollback highlighting and hover.",
            status = "in_progress",
            priority = 2,
            issue_type = "task",
            parent = "dotfiles-8jv",
            comment_count = 1,
            dependencies = {
              { id = "dotfiles-8jv", title = "Epic", status = "open", priority = 2, dependency_type = "parent-child" },
            },
          },
        }),
        stderr = "",
      })
    end
  end)

  local loaded = false
  client.ensure_loaded(repo, function()
    loaded = true
  end)
  assert_true(vim.wait(300, function()
    return loaded
  end), "cache loaded")

  local buf = vim.api.nvim_create_buf(false, true)
  vim.api.nvim_buf_set_lines(buf, 0, -1, false, { "Working on dotfiles-8jv.5 now" })
  vim.b[buf].beads_root = repo
  vim.api.nvim_set_current_buf(buf)

  -- Cursor on non-ID word returns false
  vim.api.nvim_win_set_cursor(0, { 1, 0 })
  assert_eq(ui.hover(), false, "hover returns false off Bead ID")

  -- Cursor on Bead ID opens float and upgrades with detail JSON
  vim.api.nvim_win_set_cursor(0, { 1, 12 })
  assert_eq(ui.hover(), true, "hover returns true on Bead ID")

  local float_buf = nil
  for _, win in ipairs(vim.api.nvim_list_wins()) do
    local b = vim.api.nvim_win_get_buf(win)
    if vim.b[b].beads_hover then
      float_buf = b
      break
    end
  end
  assert_true(float_buf ~= nil, "hover float buffer exists")

  local upgraded = vim.wait(300, function()
    if not vim.api.nvim_buf_is_valid(float_buf) then
      return false
    end
    local content = table.concat(vim.api.nvim_buf_get_lines(float_buf, 0, -1, false), "\n")
    return content:find("Scrollback highlighting and hover.", 1, true) ~= nil
  end)
  assert_true(upgraded, "hover float upgraded with bd show details")
end)

test("build_viewer_cmd and build_zellij_cmd construct expected argv", function()
  assert_eq(
    ui.build_viewer_cmd("dotfiles-8jv.5", true),
    { "termbud", "beads", "show", "dotfiles-8jv.5" },
    "prefers termbud beads show when available"
  )
  assert_eq(
    ui.build_viewer_cmd("dotfiles-8jv.5", false),
    { "bd", "show", "--id=dotfiles-8jv.5", "--watch" },
    "falls back to bd show --watch"
  )
  assert_eq(
    ui.build_zellij_cmd("/repo", "dotfiles-8jv.5", { "bd", "show", "--id=dotfiles-8jv.5", "--watch" }),
    {
      "zellij",
      "run",
      "--floating",
      "--close-on-exit",
      "--cwd",
      "/repo",
      "--name",
      "bead:dotfiles-8jv.5",
      "--",
      "bd",
      "show",
      "--id=dotfiles-8jv.5",
      "--watch",
    },
    "zellij floating run argv"
  )
end)

test("beads.setup is idempotent and registers commands and keymaps", function()
  beads.setup()
  beads.setup()
  local cmds = vim.api.nvim_get_commands({})
  assert_true(cmds.BeadsHover ~= nil, "BeadsHover command registered")
  assert_true(cmds.BeadsOpen ~= nil, "BeadsOpen command registered")
  assert_true(cmds.BeadsRefresh ~= nil, "BeadsRefresh command registered")
end)

test("live smoke check resolves current worktree .beads from /tmp buffer", function()
  local buf = vim.api.nvim_create_buf(false, true)
  vim.api.nvim_buf_set_name(buf, "/tmp/zellij-smoke-test.txt")
  local root = client.resolve_root(buf, root_dir)
  assert_eq(root, vim.fs.normalize(root_dir), "resolves worktree .beads root")
  vim.api.nvim_buf_delete(buf, { force = true })
end)

io.write(string.format("\nSummary: %d passed, %d failed\n", passed, #failures))
if #failures > 0 then
  vim.cmd("cq 1")
end
