"""Small supervised CPU GRU; contrasts with tree/graph ablations."""
from io import BytesIO
import numpy as np
import torch
from torch import nn


class Encoder(nn.Module):
    def __init__(self, width):
        super().__init__()
        self.width = width
        self.rnn = nn.GRU(3, 12, batch_first=True)
        self.logit = nn.Sequential(nn.Linear(width + 12, 16), nn.ReLU(), nn.Linear(16, 1))

    def forward(self, x):
        account, sequence = x[:, :self.width], x[:, self.width:].reshape(-1, 8, 3)
        _, hidden = self.rnn(sequence)
        return self.logit(torch.cat((account, hidden[0]), dim=1)).flatten()


def fit_encoder(x, y, seed, width):
    torch.set_num_threads(1)
    torch.manual_seed(seed)
    torch.use_deterministic_algorithms(True)
    model = Encoder(width).cpu()
    mean = x[:, :width].mean(axis=0)
    sigma = x[:, :width].std(axis=0).clip(1e-6)
    def transformed(matrix):
        raw = matrix.copy()
        raw[:, :width] = (raw[:, :width] - mean) / sigma
        return torch.from_numpy(raw)
    inputs = transformed(x)
    labels = torch.from_numpy(y.astype(np.float32))
    loss_fn = nn.BCEWithLogitsLoss(pos_weight=torch.tensor(8.0))
    optimizer = torch.optim.Adam(model.parameters(), lr=.004)
    model.train()
    for _ in range(5):
        for idx in torch.randperm(len(labels)).split(512):
            loss = loss_fn(model(inputs[idx]), labels[idx])
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            optimizer.step()
    model.eval()
    buffer = BytesIO()
    torch.save({"model": model.state_dict(), "mean": torch.from_numpy(mean),
                "sigma": torch.from_numpy(sigma), "width": width}, buffer)
    def predict(matrix):
        with torch.inference_mode():
            return torch.sigmoid(model(transformed(matrix))).numpy()
    return predict, buffer.getbuffer().nbytes
