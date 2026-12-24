"""Print what Home Assistant would install for the parts the tests use, in its own versions."""

import json
from pathlib import Path

import homeassistant

HERE = Path(homeassistant.__file__).parent
wanted = ["conversation", "mobile_app", "recorder", "zeroconf"]
seen: set[str] = set()
needs: set[str] = set()
while wanted:
    if (part := wanted.pop()) in seen:
        continue
    seen.add(part)
    manifest = json.loads((HERE / "components" / part / "manifest.json").read_text())
    needs.update(manifest.get("requirements", []))
    wanted += manifest.get("dependencies", []) + manifest.get("after_dependencies", [])
# the test tools bring this one too new
pins = (HERE / "package_constraints.txt").read_text().splitlines()
needs.update(line for line in pins if line.startswith("habluetooth=="))
print("\n".join(sorted(needs)))
