"""Public proxy, single-use proofs, concurrent quota and expiry."""

import asyncio
import hashlib
from unittest.mock import patch

from fastapi.testclient import TestClient

import app
import guard


async def hold(job):
    await asyncio.sleep(60)


def solve(nonce):
    for i in range(2_000_000):
        proof = f"{nonce}:{i}"
        if hashlib.sha256(proof.encode()).digest().startswith(b"\0\0"):
            return proof
    raise AssertionError("No proof found")


headers = {"x-score": "1", "content-type": "application/pdf"}
with (
    patch.object(app, "PUBLIC", True),
    patch.object(app, "convert", hold),
    TestClient(
        app.app,
        base_url="http://localhost",
        client=("127.0.0.1", 10000),
        headers=headers,
    ) as client,
):

    def issue():
        return client.get("/api/challenge")

    def send(proof, data=b"%PDF-test"):
        return client.post("/api/jobs", headers={"x-proof": proof}, content=data)

    assert issue().status_code == 403
    client.headers["x-real-ip"] = "invalid"
    assert issue().status_code == 403
    client.headers["x-real-ip"] = "192.0.2.1"
    assert send("").status_code == 403
    nonce = issue().json()["nonce"]
    proof = solve(nonce)
    client.headers["x-real-ip"] = "192.0.2.2"
    assert send(proof).status_code == 403
    client.headers["x-real-ip"] = "192.0.2.1"
    assert send(proof, b"invalid").status_code == 400
    assert send(proof).status_code == 403
    for i in range(3):
        proof = solve(issue().json()["nonce"])
        response = send(proof)
        assert response.status_code == 202
        assert (
            client.delete(
                "/api/job", headers={"x-job": response.json()["token"]}
            ).status_code
            == 204
        )
        client.headers["x-forwarded-for"] = f"192.0.2.{i + 10}"
    assert issue().status_code == send(proof).status_code == 429
    assert int(issue().headers["retry-after"]) > 0
    key = next(iter(guard.attempts))
    with patch.object(guard, "monotonic", return_value=guard.monotonic() + 3601):
        assert issue().status_code == 200
        assert key not in guard.attempts
    client.headers["x-real-ip"] = "2001:db8::1"
    nonce = issue().json()["nonce"]
    client.headers["x-real-ip"] = "2001:db8::2"
    assert send(solve(nonce)).status_code == 202
    nonce = issue().json()["nonce"]
    with patch.object(guard, "monotonic", return_value=guard.monotonic() + 121):
        assert send(solve(nonce)).status_code == 403
print("Public upload guard OK")
