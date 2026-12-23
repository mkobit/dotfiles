"""A fake of the claude, codex, and agy plugin commands. It keeps all state below HOME.

It copies the behavior of Claude Code 2.1.355, codex-cli 0.178.0, and agy 1.6.2 that was observed
in a temporary HOME. Each change is a line in ``$HOME/calls``. A change that contains a line of
``$HOME/fail`` fails.
"""

import json
import os
import shutil
import sys
from pathlib import Path

HOME = Path(os.environ["HOME"])


def read(path, default):
    return json.loads(path.read_text()) if path.exists() else default


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value))


def fail(message):
    sys.exit(f"Error: {message}")


def index(folder, host):
    names = [".agents/plugins/marketplace.json"] if host == "codex" else []
    for name in [*names, ".claude-plugin/marketplace.json"]:
        if (Path(folder) / name).is_file():
            value = json.loads((Path(folder) / name).read_text())
            entries = {}
            for item in value["plugins"]:
                source = item["source"]
                entries[item["name"]] = Path(folder) / (source["path"] if isinstance(source, dict) else source)
            return value["name"], entries
    return None


def manifest(folder, host):
    for name in (f".{host}-plugin/plugin.json", ".claude-plugin/plugin.json"):
        if (folder / name).is_file():
            return json.loads((folder / name).read_text())
    return {}


def add_marketplace(host, state, locator):
    if not locator.startswith("/"):
        name, source = locator.split("/")[-1], None
    else:
        found = index(locator, host)
        if found is None:
            fail("no manifest")
        name, source = found[0], locator
    old = state["marketplaces"].get(name, {})
    if host == "codex" and old and old["path"] != source:
        fail(f"marketplace '{name}' is already added from a different source")
    if host == "claude" and old and source is None:
        fail("its source doesn't match its extraKnownMarketplaces entry")
    state["marketplaces"][name] = {"path": source}


def claude(state, args):  # noqa: C901 - one branch for each command
    plugins, marketplaces = state["plugins"], state["marketplaces"]
    if args == ["list", "--json"]:
        try:
            read(HOME / ".claude/plugins/installed_plugins.json", {})
        except ValueError:
            plugins = {}  # Claude Code reads a damaged file as empty.
        rows = [{"id": "privacy@builtin", "scope": "user", "enabled": True, "version": "unknown"}]
        for name, plugin in plugins.items():
            row = {"id": name, "scope": "user", "enabled": True, "version": "1", "installPath": "/cache", **plugin}
            folder = marketplaces.get(name.split("@")[1], {}).get("path")
            if folder:
                row["readFromFolder"] = str(index(folder, "claude")[1].get(name.split("@")[0]))
            rows.append(row)
        return print(json.dumps(rows))
    if args == ["marketplace", "list", "--json"]:
        rows = []
        for name, item in marketplaces.items():
            local = {"source": "directory", "path": item["path"], "installLocation": item["path"]}
            rows.append({"name": name, **(local if item["path"] else {"source": "github", "repo": f"x/{name}"})})
        return print(json.dumps(rows))
    if args[:2] == ["marketplace", "add"]:
        add_marketplace("claude", state, args[2])
    elif args[:2] == ["marketplace", "remove"]:
        if marketplaces.pop(args[2], None) is None:
            fail("not found")
        for name in [name for name in plugins if name.endswith("@" + args[2])]:
            del plugins[name]
    elif args[:2] == ["marketplace", "update"]:
        pass
    elif args[0] == "install":
        name, marketplace = args[1].split("@")
        folder = marketplaces[marketplace]["path"]
        if folder:
            source = index(folder, "claude")[1].get(name)
            if source is None:
                fail("no such plugin")
            for other in manifest(source, "claude").get("dependencies", []):
                plugins.setdefault(f"{other}@{marketplace}", {})
        plugins[args[1]] = {}
    elif args[0] == "uninstall":
        if plugins.pop(args[1], None) is None:
            fail("not found")
    elif args[0] == "enable":
        plugins[args[1]]["enabled"] = True
    elif args[0] != "update":
        fail(f"unknown command {args}")
    folder = HOME / ".claude/plugins"
    write(folder / "installed_plugins.json", {"plugins": {name: [{"scope": "user"}] for name in plugins}})
    known = {name: {"installLocation": item["path"]} for name, item in marketplaces.items()}
    write(folder / "known_marketplaces.json", known)
    return None


def codex(state, args):  # noqa: C901 - one branch for each command
    plugins, marketplaces = state["plugins"], state["marketplaces"]
    cache = HOME / ".codex/plugins/cache"
    if args[-2:] == ["list", "--json"]:
        broken = [
            f"- `{name}` at {item['path']}: marketplace root does not contain a supported manifest"
            for name, item in marketplaces.items()
            if item["path"] and index(item["path"], "codex") is None
        ]
        if broken:
            fail("failed to load marketplace(s):\n" + "\n".join(broken))
        if args[0] == "marketplace":
            rows = []
            for name, item in marketplaces.items():
                source = {"sourceType": "local" if item["path"] else "git", "source": item["path"] or f"x/{name}"}
                rows.append({"name": name, **({} if item.get("built_in") else {"marketplaceSource": source})})
            return print(json.dumps({"marketplaces": rows}))
        rows = []
        for name, plugin in plugins.items():
            item = marketplaces.get(name.split("@")[1])
            if item is None:
                continue
            entries = index(item["path"], "codex")[1] if item["path"] else {name.split("@")[0]: None}
            if name.split("@")[0] not in entries:
                continue
            source = str(entries[name.split("@")[0]])
            rows.append({"pluginId": name, "installed": True, "source": {"path": source}, **plugin})
        return print(json.dumps({"installed": rows, "available": []}))
    if args[:2] == ["marketplace", "add"]:
        add_marketplace("codex", state, args[2])
    elif args[:2] == ["marketplace", "remove"]:
        if marketplaces.get(args[2], {"built_in": True}).get("built_in"):
            fail(f"marketplace `{args[2]}` is not configured or installed")
        del marketplaces[args[2]]
    elif args[:2] == ["marketplace", "upgrade"]:
        pass
    elif args[0] == "add":
        name, marketplace = args[1].split("@")
        folder = marketplaces[marketplace]["path"]
        version = "1"
        if folder:
            source = index(folder, "codex")[1].get(name)
            if source is None:
                fail("no such plugin")
            version = manifest(source, "codex").get("version", "local")
            shutil.rmtree(cache / marketplace / name, ignore_errors=True)
            skip = lambda current, names: [name for name in names if (Path(current) / name).is_symlink()]  # noqa: E731
            shutil.copytree(source, cache / marketplace / name / version, ignore=skip)
        plugins[args[1]] = {"enabled": True, "version": version}
    elif args[0] == "remove":
        name, marketplace = args[1].split("@")
        plugins.pop(args[1], None)
        shutil.rmtree(cache / marketplace / name, ignore_errors=True)
    else:
        fail(f"unknown command {args}")
    return None


def agy(state, args):
    plugins, root = state["plugins"], HOME / ".gemini/config/plugins"
    if args == ["list", "--json"]:
        rows = [{"name": name, "enabled": True, "path": str(root / name), **item} for name, item in plugins.items()]
        return print(json.dumps(rows))
    if args[0] == "install":
        name = json.loads(Path(args[1], "plugin.json").read_text())["name"]
        shutil.rmtree(root / name, ignore_errors=True)
        shutil.copytree(args[1], root / name)
        plugins.setdefault(name, {})
    elif args[0] == "uninstall":
        if plugins.pop(args[1], None) is None:
            fail("not installed")
        shutil.rmtree(root / args[1])
    else:
        fail(f"unknown command {args}")
    return None


def main():
    host, (plugin, *args) = sys.argv[1], sys.argv[2:]
    assert plugin == "plugin"
    path = HOME / f"{host}.json"
    state = read(path, {"marketplaces": {}, "plugins": {}})
    call = " ".join([host, *args])
    failures = HOME / "fail"
    if failures.exists() and any(line in call for line in failures.read_text().splitlines()):
        fail("made to fail")
    if "list" not in args:
        with (HOME / "calls").open("a") as calls:
            calls.write(call + "\n")
    {"claude": claude, "codex": codex, "agy": agy}[host](state, args)
    if "list" not in args:
        write(path, state)


main()
