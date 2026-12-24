# NEXORA for Windows and Linux

This branch holds what the installers are made from. GitHub builds them here, installs each on a clean computer, tries it, and only then offers it for download.

| File | What it does |
|---|---|
| `payload.tar.gz` | the program, its web interface and its database steps |
| `requirements.lock` | the exact version of every library |
| `windows.ps1`, `windows.iss` | make `NEXORA-Setup.exe` |
| `linux-build.sh`, `linux.sh` | make `NEXORA-Linux.run` |
| `try.py`, `windows-try.ps1`, `linux-try.sh` | install it, use it, update it, remove it |

What the last trials found is in the branches `trial-windows`, `trial-ubuntu-22.04` and `trial-ubuntu-24.04-arm`.
