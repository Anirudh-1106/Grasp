"""Secure aggregation by pairwise masking (after Bonawitz et al. 2017).

Every pair of clients agrees on a shared secret with X25519; each expands it (HKDF) into a
pseudo-random mask over Z_{2^64}. Client i adds the masks it shares with higher-numbered
clients and subtracts those it shares with lower-numbered ones, so the masks cancel exactly in
the sum and the server learns only the aggregate. Values are fixed-point encoded so the
cancellation is exact.

Scope: this implementation assumes no client drops out mid-round. Dropout recovery needs
Shamir secret sharing of the mask seeds (SecAgg+); production deployments use Flower's
SecAgg+ workflow for that, while this module is used for simulation and tests.
"""

from __future__ import annotations

import numpy as np
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey, X25519PublicKey
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

SCALE = 2 ** 24          # fixed-point precision
MOD_BITS = 64


def encode(x: np.ndarray) -> np.ndarray:
    return np.round(np.asarray(x, dtype=np.float64) * SCALE).astype(np.int64).view(np.uint64)


def decode(x: np.ndarray) -> np.ndarray:
    return x.view(np.int64).astype(np.float64) / SCALE


class SecAggClient:
    def __init__(self, client_id: int):
        self.id = client_id
        self._sk = X25519PrivateKey.generate()
        self.public_key = self._sk.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)

    def _mask(self, peer_pub: bytes, round_id: int, size: int) -> np.ndarray:
        shared = self._sk.exchange(X25519PublicKey.from_public_bytes(peer_pub))
        seed = HKDF(hashes.SHA256(), 32, salt=round_id.to_bytes(8, "big"), info=b"grasp-secagg").derive(shared)
        rng = np.random.Generator(np.random.PCG64(int.from_bytes(seed, "big")))
        return rng.integers(0, 2 ** MOD_BITS, size=size, dtype=np.uint64, endpoint=False)

    def masked(self, vector: np.ndarray, peers: dict[int, bytes], round_id: int) -> np.ndarray:
        v = encode(vector.ravel())
        with np.errstate(over="ignore"):
            for pid, pub in peers.items():
                if pid == self.id:
                    continue
                m = self._mask(pub, round_id, v.size)
                v = v + m if self.id < pid else v - m      # uint64 arithmetic wraps mod 2^64
        return v


def aggregate(masked_vectors: list[np.ndarray]) -> np.ndarray:
    with np.errstate(over="ignore"):
        total = np.zeros_like(masked_vectors[0])
        for v in masked_vectors:
            total = total + v
    return decode(total)


def secure_sum(vectors: list[np.ndarray], round_id: int = 0) -> np.ndarray:
    """Convenience: run a full masking round over in-process clients and return the sum."""
    clients = [SecAggClient(i) for i in range(len(vectors))]
    peers = {c.id: c.public_key for c in clients}
    masked = [c.masked(v, peers, round_id) for c, v in zip(clients, vectors)]
    return aggregate(masked).reshape(np.asarray(vectors[0]).shape)
