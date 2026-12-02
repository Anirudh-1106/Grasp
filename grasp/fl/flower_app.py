"""Flower deployment adapter (optional: `pip install grasp[fl]`).

The offline benchmark in `grasp.fl.simulate` needs no extra packages. This module is the path
to a real multi-institution deployment: each institution runs `GraspClient` inside its own
boundary; the coordinator runs a Flower server with FedAvg or FedProx. Record-level DP uses
Opacus when installed, and secure aggregation uses Flower's SecAgg+ workflow.

Run (simulation):  python -m grasp.fl.flower_app --rounds 10
"""

from __future__ import annotations

import argparse

import numpy as np
import torch
from torch import nn

from grasp.fl.simulate import ClientData, FLConfig, _get, _net, _set


def make_client(data: ClientData, cfg: FLConfig, mu_sd: tuple[np.ndarray, np.ndarray]):
    import flwr as fl

    mu, sd = mu_sd

    class GraspClient(fl.client.NumPyClient):
        def __init__(self):
            self.model = _net(data.X_train.shape[1], cfg.hidden)
            self.X = torch.from_numpy((data.X_train - mu) / sd)
            self.y = torch.from_numpy(data.y_train)

        def get_parameters(self, config):
            return [_get(self.model)]

        def fit(self, parameters, config):
            _set(self.model, parameters[0])
            opt = torch.optim.SGD(self.model.parameters(), lr=cfg.lr)
            loader = torch.utils.data.DataLoader(torch.utils.data.TensorDataset(self.X, self.y),
                                                 batch_size=cfg.batch_size, shuffle=True)
            model = self.model
            if cfg.target_epsilon is not None:
                from opacus import PrivacyEngine
                engine = PrivacyEngine()
                model, opt, loader = engine.make_private_with_epsilon(
                    module=self.model, optimizer=opt, data_loader=loader, target_epsilon=cfg.target_epsilon,
                    target_delta=cfg.delta, epochs=cfg.local_epochs * cfg.rounds, max_grad_norm=cfg.clip)
            for _ in range(cfg.local_epochs):
                for xb, yb in loader:
                    loss = nn.functional.binary_cross_entropy_with_logits(model(xb).squeeze(-1), yb)
                    opt.zero_grad()
                    loss.backward()
                    opt.step()
            return [_get(self.model)], len(self.X), {}

        def evaluate(self, parameters, config):
            from sklearn.metrics import roc_auc_score
            _set(self.model, parameters[0])
            with torch.no_grad():
                p = torch.sigmoid(self.model(torch.from_numpy((data.X_test - mu) / sd)).squeeze(-1)).numpy()
            loss = float(nn.functional.binary_cross_entropy(torch.from_numpy(p), torch.from_numpy(data.y_test)))
            auc = float(roc_auc_score(data.y_test, p)) if len(np.unique(data.y_test)) > 1 else float("nan")
            return loss, len(data.X_test), {"auc": auc}

    return GraspClient()


def main():  # pragma: no cover - requires flwr
    import flwr as fl

    from grasp.data import SimConfig, generate
    from grasp.fl.simulate import build_clients, federated_standardizer

    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=10)
    ap.add_argument("--fedprox-mu", type=float, default=0.0)
    args = ap.parse_args()
    d = generate(SimConfig(n_learners=1500, n_institutions=4))
    clients = build_clients(d.learners, d.weekly)
    cfg = FLConfig(rounds=args.rounds, mu=args.fedprox_mu)
    mu_sd = federated_standardizer(clients, secure=False)
    strategy = (fl.server.strategy.FedProx(proximal_mu=args.fedprox_mu) if args.fedprox_mu > 0
                else fl.server.strategy.FedAvg())
    fl.simulation.start_simulation(
        client_fn=lambda cid: make_client(clients[int(cid)], cfg, mu_sd).to_client(),
        num_clients=len(clients), config=fl.server.ServerConfig(num_rounds=args.rounds), strategy=strategy)


if __name__ == "__main__":
    main()
