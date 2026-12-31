"""The certificate this server answers with, made on first start.

The game's DLL accepts any certificate, so one nobody has signed is
enough. Each install makes its own: a key shared between installs
would let anyone holding it pose as all of them.
"""
import os
import subprocess

SUBJECT = "/O=Preservation/CN=bf2042-private-server"
NAMES = ("DNS:localhost", "IP:127.0.0.1", "DNS:ea.com", "DNS:*.ea.com",
         "DNS:*.data.ea.com", "DNS:*.grpc.ea.com",
         "DNS:*.gameservices.ea.com", "DNS:*.gosredirector.ea.com",
         "DNS:*.social.ea.com", "DNS:*.k.social.ea.com",
         "DNS:*.ops.dice.se")


def ensure(cert, key) -> None:
    """Make the pair when both are missing."""
    if cert.exists() and key.exists():
        return
    if cert.exists() or key.exists():
        raise SystemExit(f"{cert} and {key} belong together and one is "
                         f"missing. move the other away for a new pair")
    cert.parent.mkdir(parents=True, exist_ok=True)
    print(f"making a certificate in {cert.parent}")
    try:
        # the key is never readable by others, not even briefly
        old = os.umask(0o077)
        try:
            subprocess.run([
                "openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes",
                "-days", "3650", "-keyout", str(key), "-out", str(cert),
                "-subj", SUBJECT,
                "-addext", "basicConstraints=critical,CA:FALSE",
                "-addext", f"subjectAltName={','.join(NAMES)}",
            ], check=True, capture_output=True, text=True)
        finally:
            os.umask(old)
    except FileNotFoundError:
        raise SystemExit("openssl is needed to make a certificate. install "
                         "it, or pass --cert and --key") from None
    except subprocess.CalledProcessError as error:
        raise SystemExit(f"openssl failed: {error.stderr}") from None
