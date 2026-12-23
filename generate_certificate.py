from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

BASE_DIR = Path(__file__).resolve().parent
CERT_DIR = BASE_DIR / "certificates"

CERT_DIR.mkdir(parents=True, exist_ok=True)

KEY_FILE = CERT_DIR / "server.key"
CERT_FILE = CERT_DIR / "server.crt"

# Génération de la clé privée
private_key = rsa.generate_private_key(
    public_exponent=65537,
    key_size=3072,
)

# Identité du certificat
subject = issuer = x509.Name(
    [
        x509.NameAttribute(NameOID.COMMON_NAME, "RAT-LAB"),
    ]
)

# Construction du certificat
certificate = (
    x509.CertificateBuilder()
    .subject_name(subject)
    .issuer_name(issuer)
    .public_key(private_key.public_key())
    .serial_number(x509.random_serial_number())
    .not_valid_before(datetime.now(UTC))
    .not_valid_after(datetime.now(UTC) + timedelta(days=365))
    .add_extension(
        x509.BasicConstraints(ca=False, path_length=None),
        critical=True,
    )
    .add_extension(
        x509.SubjectAlternativeName(
            [
                x509.DNSName("PRAS-LAB"),
                x509.DNSName("localhost"),
                x509.IPAddress(__import__("ipaddress").ip_address("127.0.0.1")),
            ]
        ),
        critical=False,
    )
    .sign(private_key, hashes.SHA256())
)

# Enregistrement de la clé privée
KEY_FILE.write_bytes(
    private_key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.TraditionalOpenSSL,
        encryption_algorithm=serialization.NoEncryption(),
    )
)

# Enregistrement du certificat
CERT_FILE.write_bytes(certificate.public_bytes(serialization.Encoding.PEM))

print("[+] Certificat TLS généré avec succès.")
print(f"[+] Certificat : {CERT_FILE}")
print(f"[+] Clé privée : {KEY_FILE}")
