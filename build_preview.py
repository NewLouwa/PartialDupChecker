"""Build the optional restricted review plugin from a trusted release ZIP."""
from pathlib import Path
import sys
import zipfile


def build(archive, target):
    target = Path(target)
    target.mkdir(exist_ok=False)
    with zipfile.ZipFile(archive) as z:
        z.extractall(target)
    yaml = target / "partial_dup_checker.yml"
    text = yaml.read_text(encoding="utf-8").split("# Shown on Stash")[0]
    if "tasks:" in text or "settings:" in text:
        raise ValueError("Unexpected plugin manifest")
    (target / "pdc_preview_016.yml").write_bytes(text.replace(
        "name: Partial Duplicate Checker", "name: DupChecker Test").encode())
    yaml.unlink()
    for name in ("partialdup.py", "partialdup.js"):
        path = target / name
        text = path.read_text(encoding="utf-8")
        marker = 'PLUGIN_ID = "partial_dup_checker"'
        if text.count(marker) != 1:
            raise ValueError("Unexpected plugin ID")
        path.write_bytes(text.replace(marker, 'PLUGIN_ID = "pdc_preview_016"').encode())


if __name__ == "__main__":
    build(*sys.argv[1:])
