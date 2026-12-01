"""RFC 8032 §7.1 interoperability and rejection cases."""

import unittest

from activation.ed25519 import L, verify

VECTORS = (
    (
        "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a",
        "",
        "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
        "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b",
    ),
    (
        "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c",
        "72",
        "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
        "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00",
    ),
)


class Ed25519Tests(unittest.TestCase):
    def test_rfc_vectors_and_invalid_encodings(self) -> None:
        for key_hex, message_hex, signature_hex in VECTORS:
            key, message, signature = map(bytes.fromhex, (key_hex, message_hex, signature_hex))
            with self.subTest(message=message_hex):
                self.assertTrue(verify(key, message, signature))
                self.assertFalse(verify(key, message + b"x", signature))
                self.assertFalse(verify(key, message, signature[:-1]))
                self.assertFalse(verify(key, message, signature[:32] + L.to_bytes(32, "little")))
                self.assertFalse(verify(key, message, bytes(32) + signature[32:]))
                self.assertFalse(verify(bytes(32), message, signature))
                self.assertFalse(verify(key, message, ((1 << 255) - 19).to_bytes(32, "little") + signature[32:]))
