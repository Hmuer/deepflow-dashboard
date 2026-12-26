"""Start the DeepFlow Dashboard tray helper without a console window.

The startup shortcut launches this file with the bundled pythonw.exe (GUI
subsystem), so no console exists. The PowerShell WinForms tray script is
started with CREATE_NO_WINDOW; this is required on Windows 11, where a
PowerShell launched directly by a shortcut gets a visible Windows Terminal
tab even when the shortcut asks for a hidden/minimized window.
"""

import os
import subprocess
import sys


CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _powershell_exe():
    system_root = os.environ.get("SystemRoot") or r"C:\Windows"
    candidate = os.path.join(
        system_root, "System32", "WindowsPowerShell", "v1.0", "powershell.exe"
    )
    if os.path.isfile(candidate):
        return candidate
    return "powershell.exe"


def build_command(script_path):
    return [
        _powershell_exe(),
        "-STA",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        script_path,
    ]


def main():
    script_path = os.path.join(
        os.path.dirname(os.path.abspath(__file__)), "tray.ps1"
    )
    if not os.path.isfile(script_path):
        return 1
    try:
        subprocess.Popen(
            build_command(script_path),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
            close_fds=True,
        )
    except OSError:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
