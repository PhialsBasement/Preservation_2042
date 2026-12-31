"""A launch chooses its player: python3 -m tools.verify_identity.

The client announces the name it is launching as before it reaches
Blaze, so two clients on one machine are two players, and the same
name always comes back to the same persona and career.
"""
import contextlib
import io
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from server import fire2, paths
from server.app import GameServices, ServerConfig, IDENTITY_PORT
from server.blaze import commands
from server.blaze.session import dispatcher
from server.content import arena

ROOT = Path(__file__).resolve().parent.parent
AUTH = int(commands.Component.AUTHENTICATION)


def send(session, component, command, values=None):
    kind = commands.request_type(component, command)
    body = session.encoder.encode(session.build(kind, values or {})) \
        if kind else b''
    return dispatcher.handle(session, fire2.Frame(component, command, 0,
                                                  body=body))


class Identity(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix='bf2042-identity-')
        self.addCleanup(self.temp.cleanup)
        folder = Path(self.temp.name)
        self.config = ServerConfig(
            schema_path=paths.need_schema(), cert_path=ROOT / 'data/server.crt',
            key_path=ROOT / 'data/server.key',
            content_path=ROOT / 'data/content.bfa',
            players_path=folder / 'players.json', careers_path=folder / 'careers',
            game_dir=folder, quiet=True)
        with contextlib.redirect_stdout(io.StringIO()):
            self.app = GameServices(self.config)

    def login(self, name, port, code):
        """A launch that claimed a name, then logged in."""
        host = '192.0.2.5'
        with contextlib.redirect_stdout(io.StringIO()):
            if name:
                self.app.world.claim_name(host, name)
            session = self.app._blaze_session((host, port))
            send(session, AUTH, 0x0A, {'AUTH': code})
        return session

    def quit(self, session):
        with contextlib.redirect_stdout(io.StringIO()):
            self.app.world.sessions.remove(session)
            self.app.world.players.release(session.slot, session)

    def test_two_launches_on_one_machine_are_two_players(self):
        first = self.login('Phiality', 3000, 'code-a')
        second = self.login('Johnny', 3001, 'code-b')
        self.assertEqual(first.state.persona.name, 'Phiality')
        self.assertEqual(second.state.persona.name, 'Johnny')
        self.assertNotEqual(first.state.blaze_id, second.state.blaze_id)

    def test_a_name_keeps_its_persona_and_career(self):
        first = self.login('Phiality', 3000, 'code-a')
        first.state.career.credit('PREMIUM', 25)
        held = first.state.career.balance('PREMIUM')
        with contextlib.redirect_stdout(io.StringIO()):
            self.app.save_career(first.state)
        self.quit(first)
        again = self.login('Phiality', 3002, 'code-c')
        self.assertEqual(again.state.blaze_id, first.state.blaze_id)
        self.assertEqual(again.state.career.balance('PREMIUM'), held)

    def test_a_name_in_use_is_refused(self):
        self.login('Phiality', 3000, 'code-a')
        with self.assertRaises(ConnectionError):
            self.login('Phiality', 3001, 'code-b')

    def test_an_unclaimed_launch_still_logs_in(self):
        session = self.login('', 3000, 'code-a')
        self.assertTrue(session.state.persona.name)
        self.assertTrue(session.state.blaze_id)

    def ask(self, line):
        """One line to the listener's handler, and its answer."""
        near, far = socket.socketpair()
        with near, far, contextlib.redirect_stdout(io.StringIO()):
            near.sendall(line)
            self.app.handle_identity(far, ('192.0.2.9', 1))
            return near.recv(65536)

    def test_a_server_is_given_an_arena_by_name(self):
        want = arena.named('conquest').hex()
        self.assertEqual(self.ask(b'arena conquest\n'),
                         f'arena {want}\n'.encode())
        self.assertEqual(self.ask(b'arena Conquest\n'),
                         f'arena {want}\n'.encode())
        for name in (b'nothere', b'../arena/conquest', b'/etc/passwd', b''):
            self.assertEqual(self.ask(b'arena ' + name + b'\n'), b'none\n')
        self.assertEqual(self.app.world.take_name('192.0.2.9')[0], '')

    def test_a_broken_arena_is_refused_rather_than_sent(self):
        folder = Path(self.temp.name)
        (folder / 'mine.txt').write_text('IsCop = true\n')
        with mock.patch.object(arena, 'ARENAS', folder):
            self.assertEqual(self.ask(b'arena mine\n'), b'broken\n')

    def test_the_port_records_what_a_client_announces(self):
        """The listener the DLL talks to, on a socket."""
        ready = threading.Event()
        errors = []

        def serve():
            listener = socket.socket()
            listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                listener.bind(('127.0.0.1', IDENTITY_PORT))
                listener.listen(1)
                ready.set()
                conn, address = listener.accept()
                with contextlib.redirect_stdout(io.StringIO()):
                    self.app.handle_identity(conn, address)
                conn.close()
            except OSError as error:
                errors.append(error)
                ready.set()
            finally:
                listener.close()

        thread = threading.Thread(target=serve)
        thread.start()
        ready.wait(5)
        if errors:
            self.skipTest(f'identity port busy: {errors[0]}')
        client = socket.create_connection(('127.0.0.1', IDENTITY_PORT), 5)
        client.sendall(b'identity Phiality\n')
        self.assertEqual(client.recv(64).strip(), b'claimed Phiality')
        client.close()
        thread.join(5)
        self.assertEqual(self.app.world.take_name('127.0.0.1')[0], 'Phiality')


if __name__ == '__main__':
    unittest.main()
