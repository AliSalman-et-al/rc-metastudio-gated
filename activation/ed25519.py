"""Verify-only Ed25519 following RFC 8032 §§5.1.3–5.1.7."""

from hashlib import sha512

P = 2**255 - 19
L = 2**252 + 27742317777372353535851937790883648493
D = -121665 * pow(121666, -1, P) % P
SQRT_MINUS_ONE = pow(2, (P - 1) // 4, P)
type Point = tuple[int, int, int, int]
IDENTITY: Point = (0, 1, 1, 0)


def decode(encoded: bytes) -> Point:
    value = int.from_bytes(encoded, "little")
    parity, y = value >> 255, value & (2**255 - 1)
    if y >= P:
        raise ValueError("Non-canonical y coordinate.")
    y_squared = y * y % P
    x_squared = (y_squared - 1) * pow(D * y_squared + 1, -1, P) % P
    x = pow(x_squared, (P + 3) // 8, P)
    if (x * x - x_squared) % P:
        x = x * SQRT_MINUS_ONE % P
    if (x * x - x_squared) % P or (x == 0 and parity):
        raise ValueError("Invalid point.")
    if x % 2 != parity:
        x = P - x
    return x, y, 1, x * y % P


BASE = decode(bytes.fromhex("58" + "66" * 31))


def add(left: Point, right: Point) -> Point:
    x1, y1, z1, t1 = left
    x2, y2, z2, t2 = right
    a = (y1 - x1) * (y2 - x2) % P
    b = (y1 + x1) * (y2 + x2) % P
    c = 2 * D * t1 * t2 % P
    d = 2 * z1 * z2 % P
    e, f, g, h = b - a, d - c, d + c, b + a
    return e * f % P, g * h % P, f * g % P, e * h % P


def multiply(point: Point, scalar: int) -> Point:
    result = IDENTITY
    while scalar:
        if scalar & 1:
            result = add(result, point)
        point = add(point, point)
        scalar >>= 1
    return result


def equal(left: Point, right: Point) -> bool:
    return (
        (left[0] * right[2] - right[0] * left[2]) % P == 0
        and (left[1] * right[2] - right[1] * left[2]) % P == 0
    )


def verify(public_key: bytes, message: bytes, signature: bytes) -> bool:
    if len(public_key) != 32 or len(signature) != 64:
        return False
    encoded_r, encoded_s = signature[:32], signature[32:]
    s = int.from_bytes(encoded_s, "little")
    if s >= L:
        return False
    try:
        public, r = decode(public_key), decode(encoded_r)
    except ValueError:
        return False
    if any(equal(multiply(point, 8), IDENTITY) for point in (public, r)):
        return False
    challenge = int.from_bytes(sha512(encoded_r + public_key + message).digest(), "little") % L
    return equal(multiply(BASE, s), add(r, multiply(public, challenge)))
