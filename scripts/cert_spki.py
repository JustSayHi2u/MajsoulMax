#!/usr/bin/env python3
"""Print the SHA-256 SPKI pin Chrome expects for a local CA certificate."""

import argparse
import base64
import hashlib
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat


def certificate_spki_hash(certificate_bytes: bytes) -> str:
    try:
        certificate = x509.load_pem_x509_certificate(certificate_bytes)
    except ValueError:
        certificate = x509.load_der_x509_certificate(certificate_bytes)
    spki = certificate.public_key().public_bytes(
        Encoding.DER,
        PublicFormat.SubjectPublicKeyInfo,
    )
    return base64.b64encode(hashlib.sha256(spki).digest()).decode("ascii")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("certificate", type=Path)
    args = parser.parse_args()
    print(certificate_spki_hash(args.certificate.read_bytes()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
