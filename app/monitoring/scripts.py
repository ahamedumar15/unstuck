"""Name the script an interpreter is running, so "python.exe" can be pinpointed as "python.exe (leaky.py)".

Privacy (a deliberate, narrow exception to "no command lines"):
- only processes whose name is a known script interpreter are looked at;
- only the script's FILE NAME is kept (no folder, no arguments, no other command-line text);
- it stays on this laptop. Cloud AI sees the whole process label as "application A" unless
  the user allowed sharing process names.
"""

from __future__ import annotations

from pathlib import PureWindowsPath

INTERPRETERS = frozenset({
    "python.exe", "pythonw.exe", "py.exe", "pyw.exe", "node.exe", "deno.exe", "bun.exe", "java.exe", "javaw.exe",
    "powershell.exe", "pwsh.exe", "wscript.exe", "cscript.exe", "ruby.exe", "perl.exe", "php.exe", "rscript.exe",
    "cmd.exe",
})
SCRIPT_EXTENSIONS = (".py", ".pyw", ".js", ".mjs", ".cjs", ".ts", ".jar", ".ps1", ".psm1", ".vbs", ".wsf", ".rb",
                     ".pl", ".php", ".r", ".bat", ".cmd")
MAX_LABEL = 60


def is_interpreter(name: str | None) -> bool:
    return bool(name) and name.lower() in INTERPRETERS


def script_name(cmdline: list[str]) -> str | None:
    """The script file name from an interpreter's command line, or None.

    ``["C:\\\\Python\\\\python.exe", "-u", "C:\\\\work\\\\leaky.py", "--size", "9"]`` → ``"leaky.py"``;
    ``["python.exe", "-m", "http.server"]`` → ``"-m http.server"``. Paths and arguments are dropped.
    """
    args = list(cmdline[1:])
    for i, arg in enumerate(args):
        if arg in ("-m", "-jar") and i + 1 < len(args):
            target = args[i + 1]
            label = PureWindowsPath(target).name if arg == "-jar" else f"-m {target}"
            return label[:MAX_LABEL] or None
        if arg.lower() in ("-c", "-command", "/c") or arg.lower().startswith("-encodedcommand"):
            return None  # inline code: there is no file name to show (and the code itself is not kept)
        if arg.lower().endswith(SCRIPT_EXTENSIONS):
            return PureWindowsPath(arg.strip('"')).name[:MAX_LABEL] or None
    return None


def process_label(name: str, detail: str | None) -> str:
    """How a process is named to the user: "python.exe (leaky.py)", or just "chrome.exe"."""
    return f"{name} ({detail})" if detail else name
