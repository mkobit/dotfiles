const catalogs = {
  bin: [
    "agy",
    "bat",
    "betterleaks",
    "bkt",
    "btop",
    "claude",
    "codex",
    "delta",
    "eza",
    "fd",
    "fzf",
    "gh-actions-lock",
    "gh-stack",
    "gh",
    "hadolint",
    "jq",
    "mise",
    "nvim",
    "pi",
    "ripgrep",
    "sbx",
    "shellcheck",
    "starship",
    "watchexec",
    "zellij",
    "zoxide",
  ],
  "ai/plugins": ["chezmoi", "egm", "obsidian"],
};

export default {
  platform: "github",
  repositories: ["mkobit/dotfiles"],
  dryRun: "full",
  onboarding: false,
  requireConfig: "required",
  enabledManagers: ["pep621", "dockerfile", "mise", "custom.regex"],
  binarySource: "global",
  allowShellExecutorForPostUpgradeCommands: false,
  allowPlugins: false,
  allowScripts: false,
  allowCustomCrateGitRegistries: false,
  allowedUnsafeExecutions: [],
  allowedCommands: [
    "^/opt/bin-updater/bin-updater-sync --file src/chezmoi/\\.chezmoidata/(bin|ai/plugins)/[a-z0-9][a-z0-9_-]*\\.toml$",
  ],
  // Renovate 45.47.1 uses fileFilters as literal minimatch inputs.
  packageRules: Object.entries(catalogs).flatMap(([directory, names]) =>
    names.map((name) => {
      const path = `src/chezmoi/.chezmoidata/${directory}/${name}.toml`;
      return {
        matchManagers: ["custom.regex"],
        matchFileNames: [path],
        postUpgradeTasks: {
          commands: ["/opt/bin-updater/bin-updater-sync --file {{{packageFile}}}"],
          fileFilters: [path],
        },
      };
    }),
  ),
  customEnvVariables: {
    UV_NO_BUILD: "1",
    UV_EXCLUDE_NEWER: "21d",
    BIN_UPDATER_DRY_RUN_GITHUB_TOKEN: process.env.BIN_UPDATER_DRY_RUN_GITHUB_TOKEN ?? "",
    BIN_UPDATER_TRUSTED_MAIN: process.env.BIN_UPDATER_TRUSTED_MAIN ?? "",
  },
  // This blanket rule covers every mandatory exclusion during the pilot.
  force: {
    dryRun: "full",
    automerge: false,
    platformAutomerge: false,
  },
};
