# Opt out of GitHub CLI telemetry and other tracking
# https://cli.github.com/telemetry#how-to-opt-out
export DO_NOT_TRACK=1
export GH_TELEMETRY=false
export OPENSPEC_TELEMETRY=0
{{- if dig "pi" "offline" false . }}
export PI_OFFLINE=1
{{- end }}
{{- if dig "pi" "skip_version_check" false . }}
export PI_SKIP_VERSION_CHECK=1
{{- end }}
