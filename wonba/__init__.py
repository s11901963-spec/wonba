"""WONBA - local AI engine that executes real work on the computer, with human approval."""
__version__ = "1.6.0"


def _name_web_requests():
    """Every plain urllib request from WONBA carries a real program name: some servers (Cloudflare) refuse
    Python's default 'Python-urllib' signature outright."""
    import urllib.request
    opener = urllib.request.build_opener()
    opener.addheaders = [("User-Agent", f"WONBA/{__version__} (desktop app; +https://s11901963-spec.github.io/wonba/)")]
    urllib.request.install_opener(opener)


_name_web_requests()
