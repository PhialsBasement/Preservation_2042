"""Verify the Skyfall launch-check call site in the supported RAM image."""
import argparse
from pathlib import Path
import struct

IMAGE_BASE = 0x140000000
CALL_RVA = 0x30D4362
EXPECTED_CHECK_VA = 0x1430D4600
ORIGINAL_CALL = bytes.fromhex("e8 99 02 00 00")
NEXT_CALL = bytes.fromhex("e8 24 03 a0 fd")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--image",
        type=Path,
        default=Path(__file__).resolve().parents[2] /
                "artifacts" / "bf2042_live_image_26933356.bin",
    )
    args = parser.parse_args()
    with args.image.open("rb") as image:
        image.seek(CALL_RVA)
        code = image.read(len(ORIGINAL_CALL) + len(NEXT_CALL))

    actual_call = code[:len(ORIGINAL_CALL)]
    assert actual_call == ORIGINAL_CALL, (
        f"launch-call bytes at RVA {CALL_RVA:#x}: expected {ORIGINAL_CALL.hex()}, "
        f"got {actual_call.hex()}"
    )
    displacement = struct.unpack("<i", ORIGINAL_CALL[1:])[0]
    check_va = IMAGE_BASE + CALL_RVA + len(ORIGINAL_CALL) + displacement
    assert check_va == EXPECTED_CHECK_VA, (
        f"expected launch check {EXPECTED_CHECK_VA:#x}, got {check_va:#x}"
    )
    actual_next = code[len(ORIGINAL_CALL):]
    assert actual_next == NEXT_CALL, (
        f"expected the next call to overwrite RAX, got {actual_next.hex()}"
    )
    print(f"PASS: {args.image} calls the launch check at {EXPECTED_CHECK_VA:#x}; "
          "its return value is unused")


if __name__ == "__main__":
    main()
