"""Where the things outside git live.

Three artifacts cannot be committed here: the game install, the TDF
schema dumped out of the client, and the capture files, which run to
twenty megabytes each. Every one of them used to be spelled out as
an absolute path inside whichever file happened to need it, which
made the tree run on exactly one machine.

Each is named by an environment variable, and every module asks here
instead of spelling a path out. Captures and the image default to
artifacts/ inside this tree, which git ignores. The game install has
no default: only whoever installed it knows where it is. Addresses
are a different matter: with ASLR off the client's image base and
every RVA are the same on any machine running this build, so those
stay where they are.

    BF2042_ARTIFACTS   captures and the decrypted image
    BF2042_SCHEMA      the Blaze TDF schema, dumped from the client
    BF2042_CAPTURE     the capture the verifiers read by default
    BF2042_IMAGE       the decrypted game image
    BF2042_GAME_DIR    the game install the server copy shares
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

# captures and the image, kept here but out of git
DEFAULT_ARTIFACTS = ROOT / "artifacts"

# a schema copied in here makes the tree self contained
SCHEMA_IN_REPO = DATA / "blaze_tdf_schema.txt"
SCHEMA_ARTIFACT = "2042_blaze_tdf_schema.txt"
IMAGE_ARTIFACT = "bf2042_live_image.bin"
CAPTURE_ARTIFACT = "2042_deploy_0034.bin"


def artifacts() -> Path:
    """The folder holding captures and the decrypted image."""
    return Path(os.environ.get("BF2042_ARTIFACTS") or DEFAULT_ARTIFACTS)


def artifact(name: str) -> Path:
    """One named capture or dump."""
    return artifacts() / name


def schema() -> Path:
    """The Blaze TDF schema, repo copy first."""
    named = os.environ.get("BF2042_SCHEMA")
    if named:
        return Path(named)
    if SCHEMA_IN_REPO.exists():
        return SCHEMA_IN_REPO
    return artifact(SCHEMA_ARTIFACT)


def capture() -> Path:
    """The capture the verifiers read when none is named."""
    named = os.environ.get("BF2042_CAPTURE")
    return Path(named) if named else artifact(CAPTURE_ARTIFACT)


def image() -> Path:
    """The decrypted game image, read out of /proc by dump_image."""
    named = os.environ.get("BF2042_IMAGE")
    return Path(named) if named else artifact(IMAGE_ARTIFACT)


def default_game_dir():
    """Where the game is installed, or None when nobody said."""
    named = os.environ.get("BF2042_GAME_DIR")
    return Path(named) if named else None


def require(path, what: str, variable: str = "") -> Path:
    """The path, or a stop that says how to name the right one."""
    found = Path(path)
    if found.exists():
        return found
    lines = [f"{what} is not at {found}"]
    if variable:
        lines.append(f"  set {variable}, or pass the flag")
    if found.name == SCHEMA_ARTIFACT or found == SCHEMA_IN_REPO:
        lines.append(f"  dump it with: python3 -m tools.tdfdump "
                     f"{image()} --out {SCHEMA_IN_REPO}")
    raise SystemExit("\n".join(lines))


def need_schema() -> Path:
    """The schema, checked, since nothing decodes without it."""
    return require(schema(), "the Blaze TDF schema", "BF2042_SCHEMA")


def need_capture(path=None) -> Path:
    """A capture, checked, named or the default one."""
    return require(path or capture(), "the capture", "BF2042_CAPTURE")
