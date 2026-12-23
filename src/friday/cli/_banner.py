# Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE.
"""Startup banner — Friday wordmark + tagline."""

from __future__ import annotations

_TAGLINE = "Your personal AI assistant"

# "FRIDAY" in the same figlet "standard" font, used by `friday serve`.
_FRIDAY_WORDMARK = (
    " _____  ____   ___  ____      _    __   __",
    "|  ___||  _ \\ |_ _||  _ \\    / \\   \\ \\ / /",
    "| |_   | |_) | | | | | | |  / _ \\   \\ V / ",
    "|  _|  |  _ <  | | | |_| | / ___ \\   | |  ",
    "|_|    |_| \\_\\|___||____/ /_/   \\_\\  |_|  ",
)


def print_banner(quiet: bool = False, brand: str = "friday") -> None:
    """Keep the brand parameter for callers using the previous signature."""
    wordmark = _FRIDAY_WORDMARK
    if quiet:
        return
    try:
        from rich.console import Console

        console = Console()
        for line in wordmark:
            console.print(line, style="bold bright_blue", highlight=False, markup=False)
        console.print(f"      {_TAGLINE}", style="cyan", highlight=False, markup=False)
        console.print()
    except ImportError:
        for line in wordmark:
            print(line)
        print(f"      {_TAGLINE}")
        print()
