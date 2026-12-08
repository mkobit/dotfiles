# Hammerspoon configuration

## Custom config directory

- **Default Override**: We override the default `~/.hammerspoon` path.
- **Location**: `{{ .chezmoi.destDir }}/.dotfiles/hammerspoon/init.lua`
- **Preference Key**: `MJConfigFile` is set to point to this location.

**Important**: Spoons are relative to this config file. Restart Hammerspoon after changing the path.

## Hammerspoon 2 migration

Keep this Lua configuration on Hammerspoon 1 until the migration.
For Hammerspoon 2, prefer strict TypeScript compiled to JavaScript.
Use JavaScript directly if a TypeScript build is not practical.
See the [TypeScript API reference](https://www.hammerspoon.org/2/latest/ts/index.html) and the [migration guide](https://www.hammerspoon.org/2/main/js/migration-guide.html).

Check for conflicts with Alfred when you add or change hotkeys.

## Action entry points

Reuse the same action for keyboard shortcuts and menu items.
Keep shared actions here and work shortcuts and actions in the overlay.
