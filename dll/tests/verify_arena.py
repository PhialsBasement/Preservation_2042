"""Run the server side Arena against a synthetic registry; no game."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

DLL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(DLL.parent))
from server.content import arena  # noqa: E402


def main():
    with tempfile.TemporaryDirectory(prefix="bf2042-arena-test-") as folder:
        work = Path(folder)
        executable = work / "arena.exe"
        captured = work / "breakthrough.hex"
        captured.write_text(arena.named("breakthrough").hex() + "\n")
        # InitialDeploy_Duration_V1 stands for one the DLL finds to be
        # of another type, Conquest_Preround_Enabled for one that is gone
        (work / "more.hex").write_text(arena.encode(
            arena.decode(arena.named("breakthrough")) +
            "PreroundVersion = 1\n"
            "InitialDeploy_UseLongIntro_V1 = false\n"
            "Insertion_OnFoot_Duration_V1 = 2.5\n"
            "InitialDeploy_Duration_V1 = 1\n"
            "Conquest_Preround_Enabled = true\n").hex() + "\n")
        subprocess.run([
            os.environ.get("CC", "x86_64-w64-mingw32-gcc"),
            "-O2", "-Wall", "-Wextra", "-Werror",
            str(DLL / "tests/arena_unit.c"), "-o", str(executable),
        ], check=True)
        env = {k: v for k, v in os.environ.items()
               if not k.startswith("BF2042_")}
        env.update(WINEPREFIX=str(work / "wine"), WINEDEBUG="-all")
        try:
            subprocess.run(["wine", str(executable), f"Z:{captured}"],
                           cwd=work, env=env, check=True, timeout=90)
        finally:
            subprocess.run(["wineserver", "-k"], env=env, check=False)


if __name__ == "__main__":
    main()
