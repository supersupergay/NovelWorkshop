"""Assemble the development assets into the same single page shipped in the EXE."""
from pathlib import Path
import sys


def render(directory=None):
    root = directory or Path(__file__).parent
    html = (root / "interface.html").read_text(encoding="utf-8")
    if "<!-- workshop:scripts -->" in html:
        scripts = ["core.js", "chat.js", "quotes.js", "profiles.js", "app.js"]
        script = "\n".join((root / name).read_text(encoding="utf-8") for name in scripts)
        css = (root / "style.css").read_text(encoding="utf-8")
        html = html.replace("<!-- workshop:style -->", "<style>\n" + css + "\n</style>")
        html = html.replace("<!-- workshop:scripts -->", "<script>\n" + script + "\n</script>")
    return html.encode("utf-8")


if __name__ == "__main__":
    sys.stdout.buffer.write(render())
