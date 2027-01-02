#!/usr/bin/env python3
"""Send a large reply to a player who takes it slowly.

    python3 -m tools.verify_slow_link
"""
import os
import socket
import threading
import time
import unittest
from types import SimpleNamespace

from server.app import COMPRESS_FROM, STREAM_POLL, GameServices
from server.grpc.framing import GZIP, decode_messages, encode_message

CATALOGUE = bytes(range(256)) * 16384


class SlowLink(unittest.TestCase):
    def test_a_reply_may_take_longer_than_the_poll(self):
        ours, theirs = socket.socketpair()
        ours.settimeout(STREAM_POLL)
        taken = bytearray()

        def player():
            # nothing is read for a while, and then a little at a time
            time.sleep(STREAM_POLL * 3)
            while piece := theirs.recv(1 << 18):
                taken.extend(piece)

        thread = threading.Thread(target=player)
        thread.start()
        GameServices._send(ours, CATALOGUE)
        self.assertEqual(ours.gettimeout(), STREAM_POLL)
        ours.close()
        thread.join(10)
        theirs.close()
        self.assertEqual(bytes(taken), CATALOGUE)

    def test_large_replies_are_compressed_for_who_takes_it(self):
        payloads = [CATALOGUE, b"small"]
        plain = b"".join(map(encode_message, payloads))
        small = encode_message(b"x" * (COMPRESS_FROM // 2))
        for accepted, body, packed in (("identity, gzip", plain, True),
                                       ("identity", plain, False),
                                       ("gzip", small, False)):
            headers, sent = GameServices._compressed(
                SimpleNamespace(headers={"grpc-accept-encoding": accepted}),
                SimpleNamespace(headers=[], body=body))
            self.assertEqual(("grpc-encoding", GZIP) in headers, packed)
            self.assertEqual(len(sent) < len(body), packed)
            self.assertEqual([payload for _, payload in
                              decode_messages(sent)],
                             [payload for _, payload in
                              decode_messages(body)])

    def test_compression_can_be_turned_off(self):
        os.environ["BF2042_GRPC_GZIP"] = "0"
        self.addCleanup(os.environ.pop, "BF2042_GRPC_GZIP")
        body = encode_message(CATALOGUE)
        reply = SimpleNamespace(headers=[], body=body)
        request = SimpleNamespace(headers={"grpc-accept-encoding": GZIP})
        self.assertEqual(GameServices._compressed(request, reply),
                         ([], body))


if __name__ == "__main__":
    unittest.main()
