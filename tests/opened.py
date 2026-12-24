"""Copies of standard modules for tests that look inside."""
from pathlib import Path
import re


def opened(folder, *names):
    """Write modules into a folder without the word private. A program there loads one with `use ./tls`."""
    for name in names:
        text = (Path(__file__).resolve().parents[1] / f"std/{name}.duo").read_text()
        (Path(folder) / f"{name}.duo").write_text(re.sub(r"^private ", "", text, flags=re.MULTILINE))
