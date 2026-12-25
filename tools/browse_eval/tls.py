"""The certificate of the sites with forms: a form goes out over https only, for made-up sites too.

    python3 -m tools.browse_eval certificate        writes .local/browse-eval/tls/ (never in the repository)

  site.pem      the certificate of all the sites with forms, and its key: mounted into browse-sites
  ca.crt        who signed it: SSL_CERT_FILE of browser-session, for the pod's own fetch of robots.txt. It takes the place of all public roots
  compose.env   BROWSE_EVAL_TRUST_SPKI, the hash of the one public key that Chromium then takes (IDP_BROWSER_TEST_TRUST_SPKI)

The key of the test CA is gone as soon as it has signed, so that nothing else can be signed with it. site.pem can be read by everybody, because
the container's user is another one; the folder it is in cannot be entered by anybody else. Needs openssl. No key is ever printed.
"""
import base64
import hashlib
import shutil
import subprocess
import tempfile
from pathlib import Path

DAYS = 30


def openssl(*args, data: bytes = None) -> bytes:
    r = subprocess.run(["openssl", *map(str, args)], input=data, capture_output=True, timeout=60)
    if r.returncode:
        raise RuntimeError(f"openssl {args[0]} failed: {r.stderr.decode(errors='replace').strip()[-300:]}")
    return r.stdout


def spki(certificate: Path) -> str:
    """The base64 SHA-256 of the certificate's public key, as Chromium's --ignore-certificate-errors-spki-list wants it."""
    public = openssl("x509", "-in", certificate, "-noout", "-pubkey")
    return base64.b64encode(hashlib.sha256(openssl("pkey", "-pubin", "-outform", "DER", data=public)).digest()).decode()


def make(folder: Path, names: list, days: int = DAYS) -> str:
    """Writes the three files anew and returns the hash. All of them are replaced together: a certificate of one CA beside another CA is of no use."""
    folder.mkdir(parents=True, exist_ok=True)
    folder.chmod(0o700)
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        t = Path(tmp)
        (t / "site.ext").write_text("basicConstraints=critical,CA:FALSE\nextendedKeyUsage=serverAuth\nsubjectAltName=" + ",".join("DNS:" + n for n in names) + "\n")
        openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-sha256", "-days", days, "-subj", "/CN=browse_eval test CA", "-addext", "keyUsage=critical,keyCertSign", "-keyout", t / "ca.key", "-out", t / "ca.crt")
        openssl("req", "-newkey", "rsa:2048", "-nodes", "-subj", "/CN=browse_eval sites", "-keyout", t / "site.key", "-out", t / "site.csr")
        openssl("x509", "-req", "-sha256", "-in", t / "site.csr", "-CA", t / "ca.crt", "-CAkey", t / "ca.key", "-CAcreateserial", "-days", days, "-extfile", t / "site.ext", "-out", t / "site.crt")
        (t / "site.pem").write_bytes((t / "site.crt").read_bytes() + (t / "site.key").read_bytes())
        key = spki(t / "site.crt")
        (t / "compose.env").write_text(f"BROWSE_EVAL_TRUST_SPKI={key}\n")
        for name in ("site.pem", "ca.crt", "compose.env"):
            (t / name).chmod(0o644)
            shutil.move(t / name, folder / name)
    return key
