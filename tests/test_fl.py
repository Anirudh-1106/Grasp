import numpy as np
import pytest
import torch
from torch import nn

from grasp.data import SimConfig, generate
from grasp.fl import DPSGD, FLConfig, SecAggClient, aggregate, benchmark, build_clients, epsilon, noise_for_epsilon, secure_sum
from grasp.fl.dp import rdp_sampled_gaussian


def test_secure_sum_exact_and_masked():
    rng = np.random.default_rng(0)
    vecs = [rng.normal(size=50) for _ in range(4)]
    np.testing.assert_allclose(secure_sum(vecs), np.sum(vecs, axis=0), atol=1e-6)
    clients = [SecAggClient(i) for i in range(3)]
    peers = {c.id: c.public_key for c in clients}
    masked = [c.masked(v, peers, round_id=1) for c, v in zip(clients, vecs[:3])]
    # An individual masked upload reveals nothing like the plain vector.
    plain = (np.round(vecs[0] * 2 ** 24)).astype(np.int64)
    assert np.mean(masked[0].view(np.int64) == plain) < 0.05
    np.testing.assert_allclose(aggregate(masked), np.sum(vecs[:3], axis=0), atol=1e-6)


def test_rdp_matches_gaussian_at_full_sampling():
    assert rdp_sampled_gaussian(1.0, 2.0, 10) == pytest.approx(10 / 8)
    assert rdp_sampled_gaussian(0.01, 1.0, 10) < rdp_sampled_gaussian(1.0, 1.0, 10)


def test_epsilon_reference_value():
    # Abadi et al. setting (q=0.01, sigma=4, 10k steps, delta=1e-5) is ~1.2 under RDP accounting.
    eps = epsilon(0.01, 4.0, 10_000, 1e-5)
    assert 0.9 < eps < 1.6
    assert epsilon(0.01, 1.1, 10_000, 1e-5) > eps


def test_noise_for_epsilon_inverts():
    s = noise_for_epsilon(2.0, 0.05, 500, 1e-5)
    assert epsilon(0.05, s, 500, 1e-5) <= 2.0 + 1e-6


def test_dpsgd_clips_and_learns():
    torch.manual_seed(0)
    X = torch.randn(512, 3)
    y = (X[:, 0] > 0).float()
    model = nn.Sequential(nn.Linear(3, 1))
    opt = DPSGD(model, lr=0.5, clip=1.0, noise_multiplier=0.5)
    lossf = lambda o, t: nn.functional.binary_cross_entropy_with_logits(o, t)  # noqa: E731
    for _ in range(60):
        idx = torch.randint(0, 512, (64,))
        opt.step(X[idx], y[idx], lossf)
    acc = ((model(X).squeeze() > 0).float() == y).float().mean()
    assert acc > 0.85 and opt.steps == 60


@pytest.fixture(scope="module")
def clients():
    d = generate(SimConfig(n_learners=900, n_institutions=3, n_weeks=12, seed=5))
    return build_clients(d.learners, d.weekly, weeks=(3, 4, 5))


def test_fl_benchmark(clients):
    cfg = FLConfig(rounds=20, lr=0.1)
    df = benchmark(clients, cfg).set_index("setting")
    assert df.loc["fedavg", "auc"] > 0.6
    assert df.loc["fedavg", "auc"] >= df.loc["local", "auc"] - 0.02     # collaboration doesn't hurt
    assert abs(df.loc["centralized", "gap_vs_centralized"]) < 1e-9


def test_fl_with_dp_and_secagg(clients):
    cfg = FLConfig(rounds=4, lr=0.1, secure_agg=True)
    df = benchmark(clients, cfg, settings=("fedavg",), epsilons=(None, 2.0))
    no_dp = df[df.target_epsilon.isna()].iloc[0]
    dp = df[df.target_epsilon == 2.0].iloc[0]
    assert dp["epsilon_spent_max"] <= 2.0 + 1e-6
    assert dp["auc"] > 0.5 and no_dp["secure_agg"]
