# Disable the native updater: https://antigravity.google/docs/cli/troubleshooting/#resolution-3
export AGY_CLI_DISABLE_AUTO_UPDATE=true
{{- if dig "starship" "openshell_guest" false . }}

case "${AGY_AUTH_ACCESS_TOKEN:-}" in
  openshell:resolve:env:*)
    if command -v agy-openshell-auth-init >/dev/null 2>&1; then
      agy-openshell-auth-init
    fi
    ;;
esac
{{- end }}
