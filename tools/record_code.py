"""Record every version of the game's code while it runs.

Part of the exe rewrites its own code: a function can be scrambled
at one moment and readable at the next, and a single dump holds one
of the two. This keeps watching. The kernel marks each page that is
written to, so a round reads the marked pages alone and saves any
content it has yet to see at that address.

    sudo python3 -m tools.record_code record --server --seconds 60
        --save-in /a/roomy/drive
    python3 -m tools.record_code summary FOLDER
    python3 -m tools.record_code versions FOLDER 146c63000
    python3 -m tools.record_code image FOLDER --at 30 --out FILE

--wait starts before the game does and catches it from launch.
A page written and put back within one round is counted as a
flicker: its other content was missed, but where to look is known.
Reading another program's memory needs root on most systems.

A recording is pages.bin, the 4096 byte pages one after another,
and index.tsv: milliseconds, address, page number in pages.bin.
"""
import argparse
import bisect
import contextlib
import os
import queue
import threading
import time
from collections import Counter, defaultdict
from pathlib import Path

import numpy

from server.paths import artifacts

PAGE = 4096
SOFT_DIRTY = 1 << 55
PRESENT_OR_SWAPPED = 3 << 62
EXE = b"BF2042_noea"
IMAGE_BASE = 0x140000000
# read in one go when marked pages sit next to each other
RUN_PAGES = 1024


def game_pids() -> list:
    """The game's processes, oldest first. The server copy is
    started by the player's game, so it is the last."""
    found = []
    for folder in Path("/proc").iterdir():
        if folder.name.isdecimal() is False:
            continue
        try:
            command = (folder / "cmdline").read_bytes()
            stat = (folder / "stat").read_text()
        except OSError:
            continue
        if command.startswith(b"S:") and EXE in command:
            started = int(stat.rpartition(")")[2].split()[19])
            found.append((started, int(folder.name)))
    return [pid for _, pid in sorted(found)]


def code_regions(pid: int) -> list:
    """Every readable, executable range without a file of its own,
    and all of those that belong to the exe."""
    found = []
    for line in Path(f"/proc/{pid}/maps").read_text().splitlines():
        parts = line.split(None, 5)
        name = parts[5] if len(parts) > 5 else ""
        start, end = (int(part, 16) for part in parts[0].split("-"))
        if parts[1][0] != "r" or parts[1][2] != "x":
            continue
        if name == "" or EXE.decode() in name:
            found.append((start, end))
    return found


class Backlog:
    """Holds what is waiting for the disk in RAM, so a slow drive
    never delays the next look at the game."""

    def __init__(self, folder: Path):
        self.files = {"pages": open(folder / "pages.bin", "wb"),
                      "index": open(folder / "index.tsv", "wb")}
        self.waiting = queue.SimpleQueue()
        self.error = None
        self.thread = threading.Thread(target=self._write)
        self.thread.start()

    def _write(self):
        while True:
            item = self.waiting.get()
            if item is None:
                return
            name, data = item
            if self.error is None:
                try:
                    self.files[name].write(data)
                except OSError as error:
                    self.error = error

    def add(self, name: str, data: bytes) -> None:
        if self.error is not None:
            raise self.error
        self.waiting.put((name, data))

    def close(self) -> None:
        self.waiting.put(None)
        self.thread.join()
        for handle in self.files.values():
            handle.close()


class Recorder:
    def __init__(self, pid: int, folder: Path, max_bytes: int,
                 most_versions: int):
        self.pid = pid
        self.folder = folder
        self.max_bytes = max_bytes
        self.most_versions = most_versions
        self.seen = defaultdict(dict)
        self.last = {}
        self.flickers = Counter()
        self.capped = Counter()
        self.saved = 0
        self.known = set()

    def __enter__(self):
        folder = Path(f"/proc/{self.pid}")
        self.memory = open(folder / "mem", "rb", 0)
        self.pagemap = open(folder / "pagemap", "rb", 0)
        self.clear = open(folder / "clear_refs", "wb", 0)
        self.folder.mkdir(parents=True)
        self.backlog = Backlog(self.folder)
        return self

    def __exit__(self, *_):
        for handle in (self.memory, self.pagemap, self.clear):
            handle.close()
        self.backlog.close()
        with open(self.folder / "flickers.tsv", "w") as out:
            for address, count in self.flickers.most_common():
                out.write(f"{address:x}\t{count}\t{self.capped[address]}\n")

    def marked(self, start: int, end: int) -> list:
        """The pages of a range written since the last round. A range
        that is new, or has new bounds, adds those never read."""
        self.pagemap.seek(start // PAGE * 8)
        raw = self.pagemap.read((end - start) // PAGE * 8)
        entries = numpy.frombuffer(raw, dtype=numpy.uint64)
        there = (entries & numpy.uint64(PRESENT_OR_SWAPPED)) != 0
        dirty = there & ((entries & numpy.uint64(SOFT_DIRTY)) != 0)
        written = (numpy.flatnonzero(dirty) * PAGE + start).tolist()
        if (start, end) in self.known:
            return written
        self.known.add((start, end))
        # an untouched page of the exe still belongs in the image
        if start >= IMAGE_BASE and end <= IMAGE_BASE + (1 << 30):
            there[:] = True
        every = (numpy.flatnonzero(there) * PAGE + start).tolist()
        unread = {page for page in every if page not in self.last}
        return sorted(unread.union(written))

    def round(self, when: int) -> int:
        """Save what changed. How many new pages there were."""
        work = []
        for start, end in code_regions(self.pid):
            work += self.marked(start, end)
        # clearing takes a while, so what is there now is read first.
        # the read after it covers writes made in between
        self.early = set()
        fresh = self.read(work, when, True)
        self.clear.write(b"4\n")
        return fresh + self.read(work, when, False)

    def read(self, work: list, when: int, early: bool) -> int:
        fresh = at = 0
        while at < len(work):
            stop = at + 1
            while stop < len(work) and stop - at < RUN_PAGES and \
                    work[stop] == work[stop - 1] + PAGE:
                stop += 1
            fresh += self.keep(work[at], stop - at, when, early)
            at = stop
        return fresh

    def keep(self, address: int, count: int, when: int,
             early: bool) -> int:
        try:
            self.memory.seek(address)
            data = self.memory.read(count * PAGE)
        except OSError:
            return 0
        fresh = 0
        for offset in range(0, len(data) - PAGE + 1, PAGE):
            fresh += self.keep_page(address + offset,
                                    data[offset:offset + PAGE], when,
                                    early)
        return fresh

    def keep_page(self, address: int, page: bytes, when: int,
                  early: bool) -> int:
        versions = self.seen[address]
        digest = hash(page)
        if self.last.get(address) == digest:
            # seen changing by neither read: put back, or rewritten
            if early is False and address not in self.early:
                self.flickers[address] += 1
            return 0
        self.last[address] = digest
        if early:
            self.early.add(address)
        number = versions.get(digest)
        fresh = number is None
        if fresh:
            if len(versions) >= self.most_versions or \
                    (self.saved + 1) * PAGE > self.max_bytes:
                self.capped[address] += 1
                return 0
            number = self.saved
            self.backlog.add("pages", page)
            versions[digest] = number
            self.saved += 1
        self.backlog.add("index",
                         f"{when}\t{address:x}\t{number}\n".encode())
        return int(fresh)


def record(pid: int, folder: Path, seconds: float, interval: float,
           max_bytes: int, most_versions: int, say=print) -> Recorder:
    began = time.monotonic()
    rounds = longest = 0
    with Recorder(pid, folder, max_bytes, most_versions) as recorder:
        (folder / "started.txt").write_text(
            f"pid {pid} at {time.strftime('%Y-%m-%d %H:%M:%S')}\n")
        reported = 0.0
        with contextlib.suppress(KeyboardInterrupt, ProcessLookupError,
                                 FileNotFoundError):
            while True:
                now = time.monotonic() - began
                if seconds and now >= seconds:
                    break
                recorder.round(int(now * 1000))
                rounds += 1
                took = time.monotonic() - began - now
                longest = max(longest, took if rounds > 1 else 0)
                if now - reported >= 5:
                    reported = now
                    say(f"{now:6.0f}s  {recorder.saved} pages saved, "
                        f"{len(recorder.flickers)} that flicker")
                time.sleep(max(0.0, interval - took))
    say(f"done: {rounds} rounds, the slowest {longest * 1000:.0f} ms, "
        f"{recorder.saved * PAGE / 1e6:.0f} MB in {folder}")
    if rounds:
        say(f"a look every {(time.monotonic() - began) / rounds * 1000:.1f} "
            f"ms on average")
    if recorder.capped:
        say(f"limits left out {sum(recorder.capped.values())} versions "
            f"on {len(recorder.capped)} pages")
    return recorder


def hand_back(folder: Path) -> None:
    """Under sudo, give the recording to whoever ran it."""
    if "SUDO_UID" not in os.environ:
        return
    owner = int(os.environ["SUDO_UID"]), int(os.environ["SUDO_GID"])
    for path in [folder, *folder.iterdir()]:
        os.chown(path, *owner)


def read_index(folder: Path) -> dict:
    """Each address, with its (milliseconds, page number) history."""
    history = defaultdict(list)
    for line in (folder / "index.tsv").read_text().splitlines():
        when, address, number = line.split("\t")
        history[int(address, 16)].append((int(when), int(number)))
    return history


def summary(folder: Path) -> None:
    history = read_index(folder)
    changed = {address: moments for address, moments in history.items()
               if len({number for _, number in moments}) > 1}
    print(f"{len(history)} pages seen, {len(changed)} with more than "
          f"one version")
    for address, moments in sorted(changed.items()):
        versions = len({number for _, number in moments})
        print(f"  {address:x}  {versions} versions, "
              f"{len(moments) - 1} changes, last at "
              f"{moments[-1][0] / 1000:.1f}s")
    lines = (folder / "flickers.tsv").read_text().splitlines()
    print(f"{len(lines)} pages written with the same content or put "
          f"back within a round")
    for line in lines:
        address, count, capped = line.split("\t")
        print(f"  {address}  {count} times"
              + (f", {capped} versions left out" if capped != "0" else ""))


def versions(folder: Path, address: int) -> None:
    """One page's versions, and the ranges in which they differ."""
    page = address // PAGE * PAGE
    moments = read_index(folder).get(page, [])
    pages = numpy.memmap(folder / "pages.bin", dtype=numpy.uint8, mode="r")
    first = None
    for when, number in moments:
        data = pages[number * PAGE:(number + 1) * PAGE]
        if first is None:
            first = data
            print(f"{when / 1000:8.1f}s  page {number}, the first seen")
            continue
        spots = numpy.flatnonzero(data != first)
        ends = numpy.flatnonzero(numpy.diff(spots) > 16)
        starts = [0, *(ends + 1).tolist()]
        stops = [*ends.tolist(), len(spots) - 1]
        ranges = ", ".join(f"{page + int(spots[a]):x} to "
                           f"{page + int(spots[b]):x}"
                           for a, b in zip(starts, stops)) \
            if len(spots) else "nothing"
        print(f"{when / 1000:8.1f}s  page {number}, differs at {ranges}")


def image(folder: Path, moment: float, out: Path) -> None:
    """The exe's code as it stood at one moment, at its own base."""
    limit = int(moment * 1000)
    pages = numpy.memmap(folder / "pages.bin", dtype=numpy.uint8, mode="r")
    count = 0
    with open(out, "xb") as sink:
        for address, moments in sorted(read_index(folder).items()):
            at = bisect.bisect_right([when for when, _ in moments], limit)
            if at == 0 or address < IMAGE_BASE or \
                    address >= IMAGE_BASE + (1 << 30):
                continue
            number = moments[at - 1][1]
            sink.seek(address - IMAGE_BASE)
            sink.write(pages[number * PAGE:(number + 1) * PAGE].tobytes())
            count += 1
    print(f"{count} pages as of {moment:g}s in {out}")


def find_game(server: bool, wait: bool) -> int:
    """The game's process, once its exe is in place."""
    while True:
        pids = game_pids()
        if len(pids) > int(server):
            pid = pids[-1] if server else pids[0]
            with contextlib.suppress(OSError):
                if any(start <= IMAGE_BASE + (64 << 20) and
                       end > IMAGE_BASE for start, end in code_regions(pid)):
                    return pid
        if wait is False:
            raise SystemExit("the server copy is closed" if server else
                             "the game is closed")
        time.sleep(0.02)


def main():
    parser = argparse.ArgumentParser(
        description="Record every version of the game's code")
    commands = parser.add_subparsers(dest="command", required=True)
    part = commands.add_parser("record")
    which = part.add_mutually_exclusive_group(required=True)
    which.add_argument("--server", action="store_true",
                       help="the server copy")
    which.add_argument("--client", action="store_true",
                       help="the player's game")
    which.add_argument("--pid", type=int)
    part.add_argument("--wait", action="store_true",
                      help="start now and catch it from launch")
    part.add_argument("--seconds", type=float, default=0,
                      help="how long. 0 runs until Ctrl+C")
    part.add_argument("--interval", type=float, default=0.001,
                      help="seconds between looks")
    part.add_argument("--max-gb", type=float, default=8)
    part.add_argument("--most-versions", type=int, default=256,
                      help="of any one page")
    part.add_argument("--save-in", type=Path, default=artifacts(),
                      help="the folder that gets this recording's own")
    part = commands.add_parser("summary")
    part.add_argument("folder", type=Path)
    part = commands.add_parser("versions")
    part.add_argument("folder", type=Path)
    part.add_argument("address", type=lambda text: int(text, 16))
    part = commands.add_parser("image")
    part.add_argument("folder", type=Path)
    part.add_argument("--at", type=float, required=True,
                      help="seconds into the recording")
    part.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "summary":
        summary(args.folder)
    elif args.command == "versions":
        versions(args.folder, args.address)
    elif args.command == "image":
        image(args.folder, args.at, args.out)
    else:
        if args.wait:
            print("waiting for the "
                  f"{'server copy' if args.server else 'game'} to start",
                  flush=True)
        pid = args.pid or find_game(args.server, args.wait)
        folder = args.save_in / time.strftime("code-%Y%m%d-%H%M%S")
        print(f"recording pid {pid}, Ctrl+C stops it", flush=True)
        try:
            record(pid, folder, args.seconds, args.interval,
                   int(args.max_gb * 1e9), args.most_versions)
        except PermissionError:
            raise SystemExit("reading the game's memory was refused, "
                             "run it with sudo") from None
        hand_back(folder)


if __name__ == "__main__":
    main()
