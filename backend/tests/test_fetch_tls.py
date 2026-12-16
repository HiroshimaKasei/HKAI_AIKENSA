"""Downloads check the server's certificate: by Windows, then against the public roots, never not at all."""

from __future__ import annotations

import datetime as dt
import ssl
import threading
import urllib.error
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import SimpleNamespace

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

from aikensa.core import fetch as f


@pytest.fixture
def server(tmp_path: Path) -> Iterator[SimpleNamespace]:
    """https://127.0.0.1 with a certificate of its own authority (``ca``)."""

    def name(cn: str) -> x509.Name:
        return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])

    def cert(cn: str, key: ec.EllipticCurvePrivateKey, ca: bool) -> x509.CertificateBuilder:
        now = dt.datetime.now(dt.UTC)
        return (
            x509.CertificateBuilder()
            .subject_name(name(cn))
            .issuer_name(name("AIKENSA test CA"))
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - dt.timedelta(days=1))
            .not_valid_after(now + dt.timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=ca, path_length=None), critical=True)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False
            )
        )

    import ipaddress

    ca_key, key = ec.generate_private_key(ec.SECP256R1()), ec.generate_private_key(ec.SECP256R1())
    ca = cert("AIKENSA test CA", ca_key, True).sign(ca_key, hashes.SHA256())
    ip = x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address("127.0.0.1"))])
    leaf = cert("server", key, False).add_extension(ip, critical=False).sign(ca_key, hashes.SHA256())
    pem = serialization.Encoding.PEM
    (tmp_path / "ca.pem").write_bytes(ca.public_bytes(pem))
    private = key.private_bytes(
        pem, serialization.PrivateFormat.PKCS8, encryption_algorithm=serialization.NoEncryption()
    )
    (tmp_path / "server.pem").write_bytes(leaf.public_bytes(pem) + private)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a: object) -> None: ...

        def do_GET(self) -> None:
            self.send_response(200)
            self.send_header("Content-Length", "2")
            self.end_headers()
            self.wfile.write(b"ok")

    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(tmp_path / "server.pem")
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    f._opener.cache_clear()
    yield SimpleNamespace(port=srv.server_port, ca=tmp_path / "ca.pem")
    srv.shutdown()
    srv.server_close()
    f._opener.cache_clear()


def test_unknown_certificate_is_refused(server: SimpleNamespace) -> None:
    with pytest.raises(urllib.error.URLError) as e:
        f.open_url(f"https://127.0.0.1:{server.port}/")
    assert "not trusted on this PC" in f.why(e.value)


def test_second_list_is_used_when_windows_lacks_the_root(
    server: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(f.certifi, "where", lambda: str(server.ca))
    with f.open_url(f"https://127.0.0.1:{server.port}/") as r:
        assert r.read() == b"ok"
    monkeypatch.delenv(f.NO_NETWORK_ENV, raising=False)  # localhost is this PC too
    with pytest.raises(urllib.error.URLError):  # trusted authority, but another server name
        f.open_url(f"https://localhost:{server.port}/", timeout=5)
