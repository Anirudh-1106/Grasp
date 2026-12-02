"""Differential privacy for local training: DP-SGD with an RDP accountant.

Record-level guarantee: each learner's records inside an institution are protected by
per-sample gradient clipping and Gaussian noise (Abadi et al. 2016). The accountant implements
the Renyi-DP bound for the sampled Gaussian mechanism at integer orders (Mironov, Talwar &
Zhang 2019), converted to (epsilon, delta).

Opacus does the same job with more engineering; `grasp.fl.flower_app` uses it when installed.
"""

from __future__ import annotations

import math

import numpy as np
import torch
from scipy.special import gammaln, logsumexp
from torch import nn
from torch.func import functional_call, grad, vmap

ORDERS = list(range(2, 64)) + [80, 96, 128, 256]


def _log_comb(n, k):
    return gammaln(n + 1) - gammaln(k + 1) - gammaln(n - k + 1)


def rdp_sampled_gaussian(q: float, sigma: float, order: int) -> float:
    """RDP of one step of the Poisson-sampled Gaussian mechanism at integer order alpha."""
    if q == 0:
        return 0.0
    if q == 1.0:
        return order / (2 * sigma ** 2)
    k = np.arange(order + 1)
    terms = _log_comb(order, k) + (order - k) * math.log(1 - q) + k * math.log(q) + (k * k - k) / (2 * sigma ** 2)
    return float(logsumexp(terms) / (order - 1))


def epsilon(q: float, sigma: float, steps: int, delta: float) -> float:
    """Smallest epsilon over orders for `steps` compositions at failure probability delta."""
    if sigma <= 0:
        return float("inf")
    best = float("inf")
    for a in ORDERS:
        rdp = steps * rdp_sampled_gaussian(q, sigma, a)
        best = min(best, rdp + math.log(1 / delta) / (a - 1))
    return best


def noise_for_epsilon(target_eps: float, q: float, steps: int, delta: float, lo: float = 0.3, hi: float = 50.0) -> float:
    """Binary-search the noise multiplier that achieves target epsilon."""
    for _ in range(60):
        mid = (lo + hi) / 2
        if epsilon(q, mid, steps, delta) > target_eps:
            lo = mid
        else:
            hi = mid
    return hi


class DPSGD:
    """Per-sample clipping + Gaussian noise, computed with torch.func (no Opacus needed)."""

    def __init__(self, model: nn.Module, lr: float, clip: float, noise_multiplier: float, seed: int = 0):
        self.model, self.lr, self.clip, self.sigma = model, lr, clip, noise_multiplier
        self.gen = torch.Generator().manual_seed(seed)
        self.steps = 0

    def step(self, X: torch.Tensor, y: torch.Tensor, loss_fn, extra_grad=None):
        params = {k: v.detach() for k, v in self.model.named_parameters()}

        def sample_loss(p, x, t):
            out = functional_call(self.model, p, (x.unsqueeze(0),)).squeeze()
            return loss_fn(out, t)

        g = vmap(grad(sample_loss), in_dims=(None, 0, 0))(params, X, y)
        norms = torch.sqrt(sum((v.reshape(len(X), -1) ** 2).sum(1) for v in g.values()))
        scale = torch.clamp(self.clip / (norms + 1e-12), max=1.0)
        with torch.no_grad():
            for name, p in self.model.named_parameters():
                clipped = (g[name] * scale.view(-1, *[1] * (g[name].dim() - 1))).sum(0)
                noise = torch.normal(0.0, self.sigma * self.clip, size=p.shape, generator=self.gen)
                update = (clipped + noise) / len(X)
                if extra_grad is not None:      # e.g. FedProx proximal term (data-independent)
                    update = update + extra_grad(name, p)
                p -= self.lr * update
        self.steps += 1
