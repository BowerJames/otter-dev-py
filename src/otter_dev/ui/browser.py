"""Opening the page in the person's browser."""

import platform
import shutil
import subprocess
import webbrowser

__all__ = ["open_page"]


def open_page(url: str) -> bool:
    """Open `url` in a browser with a window of its own; False if there is none to be found. A browser
    that runs in the terminal would take it over, so it isn't used."""
    if "microsoft" in platform.release().lower() and (explorer := shutil.which("explorer.exe")):
        # Linux in Windows: the browser is on the Windows side, which reaches localhost here.
        subprocess.Popen([explorer, url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    try:
        browser = webbrowser.get()
    except webbrowser.Error:
        return False
    if type(browser) is webbrowser.GenericBrowser:
        return False
    return browser.open(url)
