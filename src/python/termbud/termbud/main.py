import typer

from termbud.watch import app as watch_app
from termbud.zellij import app as zellij_app

app = typer.Typer(help="Terminal caddy tool")

app.add_typer(zellij_app, name="zellij")
app.add_typer(watch_app, name="watch")

if __name__ == "__main__":
    app()
