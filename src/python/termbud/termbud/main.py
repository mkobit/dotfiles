import typer

from termbud.cli.beads import app as beads_app
from termbud.cli.watch import app as watch_app
from termbud.cli.zellij import app as zellij_app

app = typer.Typer(help="Terminal caddy tool")

app.add_typer(beads_app, name="beads")
app.add_typer(zellij_app, name="zellij")
app.add_typer(watch_app, name="watch")

if __name__ == "__main__":
    app()
