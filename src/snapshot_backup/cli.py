import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import typer
from rich.console import Console

from .catalog import Repository
from .domain import BackupError
from .filesystem import disjoint
from .filesystem import scan as scan_source

app = typer.Typer(no_args_is_help=True)
console = Console()
errors = Console(stderr=True)


def execute(action: Callable[[], None]) -> None:
    try:
        action()
    except BackupError as exc:
        errors.print(str(exc), markup=False)
        raise typer.Exit(exc.code) from exc
    except (OSError, sqlite3.Error) as exc:
        errors.print(str(exc), markup=False)
        raise typer.Exit(1) from exc


@app.callback()
def options(ctx: typer.Context, repo: Annotated[Path, typer.Option()]) -> None:
    ctx.obj = repo


@app.command()
def init(ctx: typer.Context) -> None:
    execute(lambda: Repository.initialize(ctx.obj))


@app.command()
def scan(ctx: typer.Context, source: Path) -> None:
    def action() -> None:
        disjoint(ctx.obj, source)
        with Repository(ctx.obj):
            for entry in scan_source(source):
                console.print(f"{entry.kind} {entry.path!r} {entry.size}", markup=False)

    execute(action)
