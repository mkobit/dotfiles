# Append personal-base tool directories without overwriting PATH.
case ":$PATH:" in
    *":/home/agent/.local/bin:"*) ;;
    *) export PATH="$PATH:/home/agent/.local/bin" ;;
esac
case ":$PATH:" in
    *":/home/agent/.local/share/mise/shims:"*) ;;
    *) export PATH="$PATH:/home/agent/.local/share/mise/shims" ;;
esac
