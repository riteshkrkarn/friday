# Modified by the Friday project from OpenJarvis. See NOTICE and LICENSE.
"""Startup banner — OpenJarvis wordmark + tagline."""

from __future__ import annotations

# "OpenJarvis" rendered in the figlet "standard" font. Stored as plain text
# (no inline Rich markup) so the backslashes in the glyphs don't collide with
# Rich's [tag] markup or Python raw-string escaping — colour is applied at
# print time via a style argument. The "standard" font renders a clearly
# readable capital J (the bottom-left \___/ hook), unlike the cramped prior
# art where the J read as an I.
_WORDMARK = (
    "  ___                       _                  _     ",
    " / _ \\ _ __   ___ _ __     | | __ _ _ ____   _(_)___ ",
    "| | | | '_ \\ / _ \\ '_ \\ _  | |/ _` | '__\\ \\ / / / __|",
    "| |_| | |_) |  __/ | | | |_| | (_| | |   \\ V /| \\__ \\",
    " \\___/| .__/ \\___|_| |_|\\___/ \\__,_|_|    \\_/ |_|___/",
    "      |_|                                            ",
)

_TAGLINE = "Your personal AI assistant"

# "FRIDAY" in the same figlet "standard" font, used by `jarvis serve`.
_FRIDAY_WORDMARK = (
    " _____  ____   ___  ____      _    __   __",
    "|  ___||  _ \\ |_ _||  _ \\    / \\   \\ \\ / /",
    "| |_   | |_) | | | | | | |  / _ \\   \\ V / ",
    "|  _|  |  _ <  | | | |_| | / ___ \\   | |  ",
    "|_|    |_| \\_\\|___||____/ /_/   \\_\\  |_|  ",
)


def print_banner(quiet: bool = False, brand: str = "friday") -> None:
    """Print the startup banner. No-op when quiet.

    ``brand="friday"`` prints the Friday wordmark instead of OpenJarvis.
    """
    wordmark = _FRIDAY_WORDMARK if brand == "friday" else _WORDMARK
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
