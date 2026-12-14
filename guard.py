"""One ASGI process, bounded in-memory quotas and single-use browser challenges."""

import hashlib
import ipaddress
import re
import secrets
from time import monotonic

from fastapi import HTTPException

KEY = secrets.token_bytes(32)
attempts = {}
challenges = {}


def identity(request):
    # Only the loopback proxy may set the client address. Disable Uvicorn proxy headers.
    try:
        if not request.client or request.client.host != "127.0.0.1":
            raise ValueError
        values = request.headers.getlist("x-real-ip")
        if len(values) != 1 or "%" in values[0]:
            raise ValueError
        addr = ipaddress.ip_address(values[0])
    except ValueError:
        raise HTTPException(403, "Invalid proxy")
    if addr.version == 6:
        addr = (
            addr.ipv4_mapped
            or ipaddress.ip_network((addr, 64), strict=False).network_address
        )
    return hashlib.blake2s(addr.packed, key=KEY).digest()


def prune():
    now = monotonic()
    for key, times in list(attempts.items()):
        while times and times[0] <= now - 3600:
            times.pop(0)
        if not times:
            del attempts[key]
    for nonce, (_, until) in list(challenges.items()):
        if until <= now:
            del challenges[nonce]


def check(key):
    times = attempts.get(key, [])
    if len(times) >= 3:
        raise HTTPException(
            429,
            "Hourly limit reached",
            headers={
                "Retry-After": str(max(1, int(times[0] + 3600 - monotonic()) + 1))
            },
        )
    if not times and len(attempts) >= 4096:
        raise HTTPException(429, "Queue full")


def issue(key):
    prune()
    check(key)
    if len(challenges) >= 1024 or sum(k == key for k, _ in challenges.values()) >= 8:
        raise HTTPException(429, "Try again in two minutes")
    nonce = secrets.token_hex(24)
    challenges[nonce] = (key, monotonic() + 120)
    return {"nonce": nonce}


def verify(key, proof):
    prune()
    check(key)
    nonce = proof.partition(":")[0]
    entry = challenges.get(nonce)
    if (
        not entry
        or entry[0] != key
        or not re.fullmatch(r"[a-f0-9]{48}:[0-9]{1,9}", proof)
    ):
        raise HTTPException(403, "Verification failed")
    del challenges[nonce]
    if not hashlib.sha256(proof.encode()).digest().startswith(b"\0\0"):
        raise HTTPException(403, "Verification failed")


def accept(key):
    # Recheck after streaming, since multiple uploads can overlap.
    check(key)
    attempts.setdefault(key, []).append(monotonic())
