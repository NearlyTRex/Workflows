"""Look up the pinned image a C++ build runs in.

Reads cpp-build's inputs from the environment: CONTAINER, DEVKITPRO_PLATFORM, LINUX_IMAGE and
CLASSIC_MAC. A misspelled name would pick no image, and two images hide one another, so each
fails here rather than building in the wrong place. Sets the step output image, from
actions/shared/tool-versions.json.
"""

import json
import os
import sys
from pathlib import Path

PINS = Path(__file__).parents[1] / "shared" / "tool-versions.json"


def image_problems(chosen, pins):
    """Each image input that names no image, and all of them when there are several."""
    found = [f"{name} must be {' or '.join(pins[name])}, not '{chosen[name]}'"
             for name in ("devkitpro", "linux-image") if chosen[name] and chosen[name] not in pins[name]]
    given = [name for name, value in chosen.items() if value]
    if len(given) > 1:
        found.append(f"{' and '.join(given)} each pick the job's image, so only one can be given")
    return found


def main(env=None):
    """Annotate each problem, or set the image output; 1 when there is a problem."""
    env = os.environ if env is None else env
    pins = json.loads(PINS.read_text(encoding="utf-8"))
    chosen = {"container": env.get("CONTAINER", ""), "devkitpro": env.get("DEVKITPRO_PLATFORM", ""),
              "linux-image": env.get("LINUX_IMAGE", ""),
              "classic-mac": "true" if env.get("CLASSIC_MAC") == "true" else ""}
    problems = image_problems(chosen, pins)
    for problem in problems:
        print(f"::error::{problem}")
    if problems:
        return 1
    image = (chosen["container"] or pins["devkitpro"].get(chosen["devkitpro"])
             or pins["linux-image"].get(chosen["linux-image"]) or (pins["classic-mac"] if chosen["classic-mac"] else ""))
    print(f"Building in {image or 'the runner itself'}")
    with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as out:
        out.write(f"image={image}\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
