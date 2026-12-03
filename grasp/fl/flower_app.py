"""Flower deployment adapter (optional: `pip install grasp[fl]`).

The offline benchmark in `grasp.fl.simulate` needs no extra packages. This module is the path
to a real multi-institution deployment: each institution runs `GraspClient` inside its own
boundary; the coordinator runs a Flower server with FedAvg or FedProx. Record-level DP uses
Opacus when installed, and secure aggregation uses Flower's SecAgg+ workflow.

Run (simulation):  python -m grasp.fl.flower_app --rounds 10

Run (real deployment, one process per institution plus one coordinator):

    grasp fl-server --address 0.0.0.0:8080 --rounds 20 --min-clients 3       # coordinator
    grasp fl-client --server coordinator.example.org:8080 --epsilon 4        # each institution

The client reads its institution's own database (GRASP_DATABASE_URL) through
`grasp.fl.institution.institution_dataset`, which admits only learners with `federated` consent.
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
            self.opt = torch.optim.SGD(self.model.parameters(), lr=cfg.lr)
            self.loader = torch.utils.data.DataLoader(torch.utils.data.TensorDataset(self.X, self.y),
                                                      batch_size=cfg.batch_size, shuffle=True)
            self.train_model, self.engine = self.model, None
            if cfg.target_epsilon is not None:
                # One engine for the whole run, so the budget covers every round this client joins.
                from opacus import PrivacyEngine
                self.engine = PrivacyEngine()
                self.train_model, self.opt, self.loader = self.engine.make_private_with_epsilon(
                    module=self.model, optimizer=self.opt, data_loader=self.loader,
                    target_epsilon=cfg.target_epsilon, target_delta=cfg.delta,
                    epochs=cfg.local_epochs * cfg.rounds, max_grad_norm=cfg.clip)

        def get_parameters(self, config):
            return [_get(self.model)]

        def fit(self, parameters, config):
            _set(self.model, parameters[0])           # the DP wrapper shares these weights
            for _ in range(cfg.local_epochs):
                for xb, yb in self.loader:
                    if len(xb) == 0:                  # Poisson sampling can draw an empty batch
                        continue
                    loss = nn.functional.binary_cross_entropy_with_logits(self.train_model(xb).squeeze(-1), yb)
                    self.opt.zero_grad()
                    loss.backward()
                    self.opt.step()
            metrics = {"epsilon": float(self.engine.get_epsilon(cfg.delta))} if self.engine else {}
            return [_get(self.model)], len(self.X), metrics

        def evaluate(self, parameters, config):
            from sklearn.metrics import roc_auc_score
            _set(self.model, parameters[0])
            with torch.no_grad():
                p = torch.sigmoid(self.model(torch.from_numpy((data.X_test - mu) / sd)).squeeze(-1)).numpy()
            loss = float(nn.functional.binary_cross_entropy(torch.from_numpy(p), torch.from_numpy(data.y_test)))
            auc = float(roc_auc_score(data.y_test, p)) if len(np.unique(data.y_test)) > 1 else float("nan")
            return loss, len(data.X_test), {"auc": auc}

    return GraspClient()


def run_client(server: str, name: str, cfg: FLConfig, database_url: str | None = None,
               include_minors: bool = False, root_certificates: bytes | None = None):  # pragma: no cover - needs flwr
    """Join a federated round as this institution. Refuses to start with no consenting learners."""
    import flwr as fl

    from grasp.config import get_settings
    from grasp.db import session_factory
    from grasp.fl.institution import institution_dataset, local_standardizer

    with session_factory(database_url or get_settings().database_url)() as db:
        data = institution_dataset(db, name, include_minors=include_minors)
    if len(data.X_train) == 0:
        raise SystemExit("no learners with federated consent and a recorded outcome; nothing to train on")
    print(f"{name}: training on {len(data.X_train)} snapshots, evaluating on {len(data.X_test)}")
    client = make_client(data, cfg, local_standardizer(data))
    fl.client.start_client(server_address=server, client=client.to_client(), root_certificates=root_certificates)


def run_server(address: str, rounds: int, min_clients: int, fedprox_mu: float = 0.0,
               certificates: tuple[bytes, bytes, bytes] | None = None):  # pragma: no cover - needs flwr
    """Coordinator: aggregates model updates only; it never sees learner rows."""
    import flwr as fl

    def weighted_auc(metrics):
        n = sum(k for k, _ in metrics)
        return {"auc": sum(k * m["auc"] for k, m in metrics if m["auc"] == m["auc"]) / max(n, 1)}

    def max_epsilon(metrics):
        eps = [m["epsilon"] for _, m in metrics if "epsilon" in m]
        return {"epsilon_max": max(eps)} if eps else {}

    kw = dict(min_fit_clients=min_clients, min_evaluate_clients=min_clients, min_available_clients=min_clients,
              evaluate_metrics_aggregation_fn=weighted_auc, fit_metrics_aggregation_fn=max_epsilon)
    strategy = (fl.server.strategy.FedProx(proximal_mu=fedprox_mu, **kw) if fedprox_mu > 0
                else fl.server.strategy.FedAvg(**kw))
    fl.server.start_server(server_address=address, config=fl.server.ServerConfig(num_rounds=rounds),
                           strategy=strategy, certificates=certificates)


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
