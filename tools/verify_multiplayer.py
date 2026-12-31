"""Offline multiplayer regression checks: python3 -m tools.verify_multiplayer."""
import json
import socket
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from hpack import Encoder as HpackEncoder, Decoder as HpackDecoder

from server import fire2, paths
from server.app import GameServices, ServerConfig
from server.blaze import commands
from server.blaze.session import dispatcher
from server.blaze.gamemanager import leave_all_games, membership, PLAYER_REMOVED
from server.grpc.framing import encode_message, decode_messages
from server.grpc.routing import RpcError
from server.grpc.schema import account, inventory
from server.http2.connection import Request, PREFACE
from server.http2.frames import Frame, FrameType, Flags, serialize, parse_frames, header_block, data_payload
from server.model import Session
from server.model.game import GameState
from server.model.identity import PlayerDirectory
from server.tdf.decoder import GenericValue
from server.tdf.types import TdfType
from tools.verify_dedicated import first_mix

ROOT = Path(__file__).resolve().parent.parent
AUTH = int(commands.Component.AUTHENTICATION)
GM = int(commands.Component.GAME_MANAGER)
AUTH_PATH = '/client.authentication.ClientAuthentication/viaAuthCode'


def send(session, component, command, values=None):
    kind = commands.request_type(component, command)
    body = session.encoder.encode(session.build(kind, values or {})) if kind else b''
    return dispatcher.handle(session, fire2.Frame(component, command, 0, body=body))


class Multiplayer(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='bf2042-multiplayer-')
        self.addCleanup(self.temp.cleanup)
        folder = Path(self.temp.name)
        self.config = ServerConfig(
            schema_path=paths.need_schema(), cert_path=ROOT / 'data/server.crt',
            key_path=ROOT / 'data/server.key', content_path=ROOT / 'data/content.bfa',
            players_path=folder / 'players.json', careers_path=folder / 'careers',
            game_dir=folder, quiet=True)
        self.app = GameServices(self.config)

    def player(self, name, port=30000):
        session = self.app._blaze_session(('192.0.2.20', port))
        send(session, AUTH, 0x0A, {'AUTH': f'bf2042-player:{name}:code-{name}'})
        return session

    def disconnect(self, player):
        with self.app.world.lock:
            leave_all_games(player)
            self.app.save_career(player.state)
            self.app.world.sessions.remove(player)
            self.app.world.players.release(player.slot, player)

    def auth(self, player, key='shared-platform-account'):
        body = account.ViaAuthCodeRequest.build(
            auth_code=player.auth_code, platform_account_id=key,
            platform=account.PlatformInfo.build(platform='STEAM')).to_bytes()
        request = Request(1, {':path': AUTH_PATH}, encode_message(body))
        with self.app.world.lock:
            state = self.app._bind_identity(request, Session(), player.peer[0])
            reply = self.app.gateway.call(request.path, request.body, state)
        self.assertEqual(dict(reply.trailers)['grpc-status'], '0')
        return state

    def pool(self):
        host = self.app._blaze_session(('192.0.2.1', 30100))
        send(host, AUTH, 0x0B, {'TOKN': 'server-token', 'ID': 'dedicated', 'CTYP': 2})
        send(host, GM, 0x01, {'GMCD': {'GNAM': 'Pool', 'NTOP': 1, 'PRES': 1}})
        game = next(g for g in self.app.world.games.values() if g.dedicated)
        send(host, GM, 0x03, {'GID': game.game_id, 'GSTA': int(GameState.RESETABLE)})
        host.drain()
        return host, game

    def search(self, player, mix):
        return send(player, GM, 0x10, {'SCNM': 'kingston-default',
                    'SCNA': {'DESIRED_MIXES': GenericValue(1, TdfType.STRING, mix),
                             'MM_CONTEXT': GenericValue(1, TdfType.STRING, 'menu')}})

    def ready(self, host, game):
        send(host, GM, 0x03, {'GID': game.game_id, 'GSTA': int(GameState.PRE_GAME)})

    def join(self, player, host, game):
        send(player, GM, 0x09, {'GID': game.game_id})
        send(player, GM, 0x41, {'GID': game.game_id, 'FLGS': 4,
             'TCG': (30722, 2, host.connection_group)})
        self.assertIn(membership(game), player.memberships)

    def test_identity_careers_survive_reordered_logins(self):
        alice, bob = self.player('Alice'), self.player('Bob')
        self.assertNotEqual(alice.state.blaze_id, bob.state.blaze_id)
        self.assertEqual(alice.state.display_name, 'Alice')
        self.assertIs(self.auth(bob), bob.state)
        self.assertIs(self.auth(alice), alice.state)
        alice.state.career.credit('PREMIUM', 17)
        bob.state.career.credit('PREMIUM', 93)
        ids = alice.state.blaze_id, bob.state.blaze_id
        self.disconnect(alice)
        self.disconnect(bob)
        self.app = GameServices(self.config)
        bob, alice = self.player('Bob'), self.player('alice')
        self.assertEqual((alice.state.blaze_id, bob.state.blaze_id), ids)
        self.assertEqual(alice.state.career.balance('PREMIUM'), 50017)
        self.assertEqual(bob.state.career.balance('PREMIUM'), 50093)
        self.assertNotEqual(alice.state.session_key, bob.state.session_key)

    def test_duplicate_username_cannot_take_live_career(self):
        alice = self.player('Alice')
        with self.assertRaises(ConnectionError):
            self.player('ALICE')
        self.assertTrue(alice.state.connected)

    def test_same_address_routing_and_expired_sessions(self):
        alice, bob = self.player('Alice'), self.player('Bob')
        self.auth(alice)
        self.auth(bob)
        path = '/client.inventory.ClientInventory/getInventory'
        request = Request(3, {':path': path, 'x-gateway-session-id': bob.state.session_id})
        self.assertIs(self.app._bind_identity(request, alice.state, bob.peer[0]), bob.state)
        with self.assertRaises(RpcError):
            self.app._bind_identity(Request(5, {':path': path}), Session(), bob.peer[0])
        self.disconnect(bob)
        with self.assertRaises(RpcError):
            self.app._bind_identity(request, alice.state, alice.peer[0])
        replacement = self.player('Carol')
        self.assertIsNot(replacement.state, bob.state)
        self.assertNotEqual(replacement.state.session_key, bob.state.session_key)

    def test_server_and_reused_seat_are_independent(self):
        host, game = self.pool()
        player = self.player('Alice')
        self.assertIsNot(host.state, player.state)
        self.assertTrue(host.state.is_server)
        self.assertFalse(player.state.is_server)
        self.assertNotEqual(host.state.blaze_id, player.state.blaze_id)
        self.assertEqual(game.topology_host.player_id, host.state.blaze_id)

    def test_different_auth_codes_require_one_unbound_candidate(self):
        alice, bob = self.player('Alice'), self.player('Bob')
        self.assertIsNone(self.app.world.session_for_auth('different-code', alice.peer[0]))
        self.auth(alice)
        self.assertIs(self.app.world.session_for_auth('different-code', bob.peer[0]), bob)

    def test_concurrent_searches_share_reset_and_unique_slots(self):
        host, game = self.pool()
        alice, bob = self.player('Alice'), self.player('Bob')
        mix = first_mix(self.app.content)
        with ThreadPoolExecutor(2) as executor:
            list(executor.map(lambda p: self.search(p, mix), (alice, bob)))
        self.assertEqual(len(game.pending_seats), 2)
        self.assertEqual(sum(f.command == 0x70 for f in host.drain()), 1)
        self.ready(host, game)
        self.assertEqual(len(game.players), 2)
        self.assertEqual({p.team for p in game.players}, {0, 1})
        self.join(alice, host, game)
        self.join(bob, host, game)
        self.assertEqual({p.connection_slot for p in game.players}, {1, 2})
        # Late joins reuse the live match and never reset its level/state.
        send(host, GM, 0x03, {'GID': game.game_id, 'GSTA': int(GameState.IN_GAME)})
        host.drain()
        carol = self.player('Carol')
        self.search(carol, mix)
        self.assertEqual(game.state, GameState.IN_GAME)
        self.assertFalse(any(f.command == 0x70 for f in host.drain()))
        self.join(carol, host, game)
        alice_slot = next(p.slot for p in game.players if p.blaze_id == alice.state.blaze_id)
        bob.drain()
        self.disconnect(alice)
        self.assertTrue(any(f.command == PLAYER_REMOVED for f in bob.drain()))
        self.assertEqual(game.state, GameState.IN_GAME)
        dave = self.player('Dave')
        self.search(dave, mix)
        self.join(dave, host, game)
        self.assertEqual(next(p.slot for p in game.players if p.blaze_id == dave.state.blaze_id), alice_slot)
        self.assertEqual(len({p.connection_slot for p in game.players}), 3)
        self.search(dave, mix)
        self.assertEqual(len(game.players), 3)
        for p in (bob, carol, dave):
            self.disconnect(p)
        self.assertEqual(game.state, GameState.RESETABLE)

    def test_the_servers_report_links_a_player_whatever_its_flags(self):
        for flags in (0, 4):
            with self.subTest(flags=flags):
                self.setUp()
                host, game = self.pool()
                alice = self.player('Alice')
                self.search(alice, first_mix(self.app.content))
                self.ready(host, game)
                self.join(alice, host, game)
                links = Path(self.temp.name) / 'bf2042_link.txt'
                self.assertEqual(links.read_text(), '')
                player = game.players[0]
                report = {'GID': game.game_id, 'FLGS': flags,
                          'TCG': (30722, 2, player.connection_group)}
                line = f'{game.game_id} {player.blaze_id} 1\n'
                send(host, GM, 0x41, report)
                send(host, GM, 0x41, report)
                self.assertEqual(links.read_text(), line)
                # a player never links itself in
                send(host, GM, 0x43, report)
                send(alice, GM, 0x41, report)
                self.assertEqual(links.read_text(), line)
                send(host, GM, 0x41, report)
                self.assertEqual(links.read_text(), line * 2)

    def test_full_match_and_incompatible_playlist_do_not_reset_host(self):
        host, game = self.pool()
        alice, bob = self.player('Alice'), self.player('Bob')
        mix = first_mix(self.app.content)
        self.search(alice, mix)
        game.capacity = [1, 0, 0, 0]
        self.search(bob, mix)
        self.assertIsNone(bob.matchmaking)
        self.assertEqual(len(game.pending_seats), 1)
        self.ready(host, game)
        game.capacity = [8, 0, 0, 0]
        other_mix = next(r.identifier for r in self.app.content.list('mixes') if r.identifier != mix)
        self.search(bob, other_mix)
        self.assertIsNone(bob.matchmaking)
        self.assertEqual(len(game.players), 1)

    def test_disconnected_pending_player_is_not_seated(self):
        host, game = self.pool()
        alice, bob = self.player('Alice'), self.player('Bob')
        mix = first_mix(self.app.content)
        self.search(alice, mix)
        self.search(bob, mix)
        self.disconnect(alice)
        self.ready(host, game)
        self.assertEqual([p.blaze_id for p in game.players], [bob.state.blaze_id])

    def test_cancel_releases_only_callers_reservation(self):
        host, game = self.pool()
        alice, bob = self.player('Alice'), self.player('Bob')
        mix = first_mix(self.app.content)
        self.search(alice, mix)
        self.search(bob, mix)
        send(alice, GM, 0x11, {'MSID': alice.matchmaking[0]})
        self.assertIn(game.game_id, self.app.world.games)
        self.assertEqual([seat[0] for seat in game.pending_seats], [bob])
        self.ready(host, game)
        self.join(bob, host, game)
        self.assertEqual([p.blaze_id for p in game.players], [bob.state.blaze_id])

    def test_bootstrap_config_does_not_need_a_player(self):
        alice, bob = self.player('Alice'), self.player('Bob')
        scratch = Session()
        request = Request(1, {':path': '/client.config.ClientConfig/getConfig'})
        self.assertIs(self.app._bind_identity(request, scratch, alice.peer[0]), scratch)

    def test_parallel_account_registration_has_unique_durable_ids(self):
        directory = PlayerDirectory(path=Path(self.temp.name) / 'parallel.json')
        with ThreadPoolExecutor(8) as executor:
            entries = list(executor.map(lambda n: directory.bind(str(n), 'STEAM', 0), range(24)))
        self.assertEqual(len({e['persona_id'] for e in entries}), 24)
        self.assertEqual(len(json.loads(directory.path.read_text())['accounts']), 24)

    def test_http2_session_metadata_routes_separate_socket(self):
        alice, bob = self.player('Alice'), self.player('Bob')
        self.auth(alice)
        self.auth(bob)
        bob.state.career.credit('PREMIUM', 99)
        server, client = socket.socketpair()
        client.settimeout(3)
        errors = []
        def serve():
            try:
                self.app._serve_http2(server, Session(), bob.peer[0])
            except Exception as error:
                errors.append(error)
            finally:
                server.close()
        thread = threading.Thread(target=serve)
        thread.start()
        try:
            path = '/client.inventory.ClientInventory/getPlayerWallets'
            encoder = HpackEncoder()
            headers = encoder.encode([(':method', 'POST'), (':scheme', 'https'),
                (':path', path), (':authority', 'localhost'),
                ('content-type', 'application/grpc'),
                ('x-gateway-session-id', bob.state.session_id)])
            client.sendall(PREFACE + serialize(Frame(FrameType.HEADERS, Flags.END_HEADERS, 1, headers))
                           + serialize(Frame(FrameType.DATA, Flags.END_STREAM, 1, encode_message(b''))))
            raw = bytearray()
            decoder = HpackDecoder()
            body = bytearray()
            done = False
            while not done:
                raw.extend(client.recv(65536))
                consumed = 0
                for frame, end in parse_frames(raw):
                    consumed = end
                    if frame.type == FrameType.HEADERS:
                        decoded = dict(decoder.decode(header_block(frame)))
                        done = 'grpc-status' in decoded
                        if done:
                            self.assertEqual(decoded['grpc-status'], '0')
                    elif frame.type == FrameType.DATA:
                        body.extend(data_payload(frame))
                if consumed:
                    del raw[:consumed]
            payload = next(decode_messages(bytes(body)))[1]
            wallets = inventory.GetPlayerWalletsResponse.read(payload)
            balances = {entry.currency: entry.amount for entry in
                        (inventory.WalletEntry.read(raw) for raw in wallets.wallets)}
            self.assertEqual(balances['PREMIUM'], 50099)
            self.assertEqual(alice.state.career.balance('PREMIUM'), 50000)
        finally:
            client.close()
            thread.join(3)
        self.assertFalse(thread.is_alive())
        self.assertEqual(errors, [])


if __name__ == '__main__':
    unittest.main()
