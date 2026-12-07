"""Platform-aware discovery of external toolchain executables.

Every Thor script used to carry its own copy of the macOS-only KiCad candidate
list. This shared module centralises discovery so the same script works on
macOS, Linux and Windows:

  * explicit path -> ``KICAD_CLI_PATH`` -> ``PATH`` -> platform install dirs

Windows installers put KiCad under ``%ProgramFiles%\\KiCad\\<version>\\bin``;
Linux distributions use ``/usr/bin`` or ``/snap/bin``; macOS uses the app
bundle. No network access is involved.
"""

import glob
import os
import shutil
import sys

_WINDOWS_VERSION_DIRS = ("10.0", "9.0", "8.0", "7.0")


def _unique(items):
    seen = set()
    unique = []
    for item in items:
        if not item:
            continue
        key = os.path.normcase(os.path.normpath(item))
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def kicad_cli_candidates():
    """Return deterministic platform-specific kicad-cli candidates."""
    candidates = [
        "/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli",
        "/Applications/KiCad/KiCad.app/Contents/Helpers/kicad-cli",
        "/usr/local/bin/kicad-cli",
        "/opt/homebrew/bin/kicad-cli",
        "/usr/bin/kicad-cli",
        "/snap/bin/kicad-cli",
        "/flatpak/exports/bin/org.kicad.KiCad",
    ]
    if sys.platform == "win32":
        roots = [
            os.environ.get("ProgramFiles"),
            os.environ.get("ProgramFiles(x86)"),
            os.path.join(os.environ["LOCALAPPDATA"], "Programs")
            if os.environ.get("LOCALAPPDATA")
            else None,
        ]
        for root in roots:
            if not root:
                continue
            candidates.append(os.path.join(root, "KiCad", "bin", "kicad-cli.exe"))
            for version in _WINDOWS_VERSION_DIRS:
                candidates.append(
                    os.path.join(root, "KiCad", version, "bin", "kicad-cli.exe")
                )
            candidates.extend(
                sorted(
                    glob.glob(
                        os.path.join(root, "KiCad", "*", "bin", "kicad-cli.exe")
                    ),
                    reverse=True,
                )
            )
    return tuple(_unique(candidates))


def locate_kicad_cli(explicit=None):
    """Find kicad-cli from an explicit path, env, PATH, then install dirs."""
    for candidate in (explicit, os.environ.get("KICAD_CLI_PATH")):
        if not isinstance(candidate, str) or not candidate.strip():
            continue
        resolved = shutil.which(candidate)
        if resolved:
            return resolved
        if os.path.isfile(candidate):
            return candidate
    found = shutil.which("kicad-cli")
    if found:
        return found
    for candidate in kicad_cli_candidates():
        if os.path.isfile(candidate):
            return candidate
    return None


if __name__ == "__main__":
    # Diagnostics: `python -I scripts/toolchain.py` prints the resolved list.
    print("\n".join(kicad_cli_candidates()))
