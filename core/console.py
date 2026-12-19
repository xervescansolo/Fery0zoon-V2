"""Stylish coloured console output for startup and runtime logs.

ANSI colours are used only when stdout is a TTY and NO_COLOR is not set,
so log files and hosted panels that capture plain text stay clean.
"""
from __future__ import annotations

import logging
import os
import sys

RESET = "\033[0m"
BOLD = "\033[1m"
DIM = "\033[2m"
COLORS = {
    "red": "\033[31m", "green": "\033[32m", "yellow": "\033[33m",
    "blue": "\033[34m", "magenta": "\033[35m", "cyan": "\033[36m",
    "white": "\033[37m", "gold": "\033[93m", "purple": "\033[95m",
    "teal": "\033[96m",
}


def colors_enabled() -> bool:
    if os.getenv("NO_COLOR") or os.getenv("TERM") == "dumb":
        return False
    try:
        return sys.stdout.isatty()
    except Exception:
        return False


def paint(text: str, color: str = "white", bold: bool = False) -> str:
    if not colors_enabled():
        return text
    return f"{BOLD if bold else ''}{COLORS.get(color, '')}{text}{RESET}"


def banner(bot_name: str, version: str) -> None:
    line = "═" * 52
    print(paint(line, "purple", bold=True), flush=True)
    print(paint(f"  👑 {bot_name}  ", "gold", bold=True)
          + paint(f"· {version} · professional edition", "teal"), flush=True)
    print(paint(line, "purple", bold=True), flush=True)


def step(icon: str, message: str, color: str = "cyan") -> None:
    print(f"{paint(icon, color, bold=True)} {message}", flush=True)


def ok(message: str) -> None:
    step("✔", message, "green")


def warn(message: str) -> None:
    step("⚠", paint(message, "yellow"), "yellow")


def fail(message: str) -> None:
    step("✘", paint(message, "red"), "red")


def cog_line(name: str, index: int, total: int) -> None:
    bar_len = 18
    filled = int(bar_len * index / max(total, 1))
    bar = "█" * filled + "░" * (bar_len - filled)
    print(f"{paint('⚙', 'magenta', bold=True)} Loading cog "
          f"{paint(name, 'white', bold=True)} "
          f"{paint(bar, 'purple')} {index}/{total}", flush=True)


class ColorFormatter(logging.Formatter):
    LEVEL_COLORS = {
        logging.DEBUG: "blue", logging.INFO: "teal",
        logging.WARNING: "yellow", logging.ERROR: "red",
        logging.CRITICAL: "red",
    }
    LEVEL_ICONS = {
        logging.DEBUG: "·", logging.INFO: "ℹ", logging.WARNING: "⚠",
        logging.ERROR: "✘", logging.CRITICAL: "✘",
    }

    def format(self, record: logging.LogRecord) -> str:
        ts = self.formatTime(record, "%H:%M:%S")
        icon = self.LEVEL_ICONS.get(record.levelno, "ℹ")
        level = paint(f"{icon} {record.levelname:<7}",
                      self.LEVEL_COLORS.get(record.levelno, "white"), bold=True)
        name = paint(record.name, "magenta")
        msg = record.getMessage()
        line = f"{paint(ts, 'blue')} {level} {name} │ {msg}"
        if record.exc_info:
            line += "\n" + self.formatException(record.exc_info)
        return line


def setup_logging(level: int = logging.INFO) -> None:
    handler = logging.StreamHandler(sys.stdout)
    handler.setFormatter(ColorFormatter())
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(level)
    # discord.py is chatty at INFO; keep warnings and errors.
    logging.getLogger("discord").setLevel(logging.WARNING)
    logging.getLogger("discord.http").setLevel(logging.WARNING)
