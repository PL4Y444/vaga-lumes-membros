"""Ed25519 (RFC 8032) em Python puro: assina com a chave do dispositivo e confere as assinaturas do backend/pacote."""
import hashlib

_p = 2 ** 255 - 19
_q = 2 ** 252 + 27742317777372353535851937790883648493
_d = -121665 * pow(121666, _p - 2, _p) % _p
_I = pow(2, (_p - 1) // 4, _p)


def _soma(P, Q):
    A = (P[1] - P[0]) * (Q[1] - Q[0]) % _p
    B = (P[1] + P[0]) * (Q[1] + Q[0]) % _p
    C = 2 * P[3] * Q[3] * _d % _p
    D = 2 * P[2] * Q[2] % _p
    E, F, G, H = B - A, D - C, D + C, B + A
    return (E * F % _p, G * H % _p, F * G % _p, E * H % _p)


def _mul(s, P):
    Q = (0, 1, 1, 0)
    while s > 0:
        if s & 1:
            Q = _soma(Q, P)
        P = _soma(P, P)
        s >>= 1
    return Q


def _igual(P, Q):
    return (P[0] * Q[2] - Q[0] * P[2]) % _p == 0 and (P[1] * Q[2] - Q[1] * P[2]) % _p == 0


def _x(y, sinal):
    if y >= _p:
        return None
    x2 = (y * y - 1) * pow(_d * y * y + 1, _p - 2, _p) % _p
    if x2 == 0:
        return None if sinal else 0
    x = pow(x2, (_p + 3) // 8, _p)
    if (x * x - x2) % _p:
        x = x * _I % _p
    if (x * x - x2) % _p:
        return None
    return _p - x if (x & 1) != sinal else x


_gy = 4 * pow(5, _p - 2, _p) % _p
_G = (_x(_gy, 0), _gy, 1, _x(_gy, 0) * _gy % _p)


def _comprime(P):
    zi = pow(P[2], _p - 2, _p)
    x, y = P[0] * zi % _p, P[1] * zi % _p
    return int.to_bytes(y | ((x & 1) << 255), 32, "little")


def _descomprime(s):
    if len(s) != 32:
        return None
    y = int.from_bytes(s, "little")
    sinal = y >> 255
    y &= (1 << 255) - 1
    x = _x(y, sinal)
    return None if x is None else (x, y, 1, x * y % _p)


def _h(m):
    return int.from_bytes(hashlib.sha512(m).digest(), "little")


def _expande(seed):
    h = hashlib.sha512(seed).digest()
    a = int.from_bytes(h[:32], "little")
    a &= (1 << 254) - 8
    a |= 1 << 254
    return a, h[32:]


def publica(seed: bytes) -> bytes:
    return _comprime(_mul(_expande(seed)[0], _G))


def assina(seed: bytes, msg: bytes) -> bytes:
    a, prefixo = _expande(seed)
    A = _comprime(_mul(a, _G))
    r = _h(prefixo + msg) % _q
    R = _comprime(_mul(r, _G))
    s = (r + _h(R + A + msg) * a) % _q
    return R + int.to_bytes(s, 32, "little")


def verifica(pub: bytes, msg: bytes, sig: bytes) -> bool:
    try:
        if len(pub) != 32 or len(sig) != 64:
            return False
        A, R = _descomprime(pub), _descomprime(sig[:32])
        s = int.from_bytes(sig[32:], "little")
        if A is None or R is None or s >= _q:
            return False
        h = _h(sig[:32] + pub + msg) % _q
        return _igual(_mul(s, _G), _soma(R, _mul(h, A)))
    except Exception:
        return False
