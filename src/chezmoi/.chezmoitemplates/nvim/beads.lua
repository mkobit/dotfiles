-- Beads issue highlighting and hover (scrollback-first)
if vim.fn.executable("bd") == 1 then
  local ok, beads = pcall(require, "beads")
  if ok then
    beads.setup()
  end
end
