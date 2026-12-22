"""Feasibility spike: closed-loop evidence + H1 FRF estimate from shipped case data.
Run: uv run --no-project --with numpy python prototype/spike_analysis.py
"""
import os, sys, time
import numpy as np
sys.path.insert(0, os.path.dirname(__file__))
from rpc_io import read_tim, read_mtx
base = os.path.join(os.path.dirname(__file__), "..", "reference", "RPC Technology", "1_Tools", "8_Case Signals")

def welch_cross(x, y, nfft=2048, overlap=0.5):
    """x: (C, N) float, y: (D, N) float. Returns Sxx (F,C,C), Sxy (F,D,C), Sdx (F,C,C)."""
    step = int(nfft * (1 - overlap)); n = x.shape[1]
    starts = range(0, n - nfft + 1, step)
    win = np.hanning(nfft)
    C, D = x.shape[0], y.shape[0]
    Sxx = np.zeros((nfft // 2 + 1, C, C), complex); Sxy = np.zeros((nfft // 2 + 1, D, C), complex)
    Sdx = np.zeros((nfft // 2 + 1, C, C), complex); k = 0
    for s in starts:
        X = np.fft.rfft(x[:, s:s + nfft] * win, axis=1)   # (C,F)
        Y = np.fft.rfft(y[:, s:s + nfft] * win, axis=1)   # (D,F)
        Sxx += np.einsum('cf,df->fcd', X, X.conj())
        Sdx += np.einsum('cf,df->fcd', X.conj(), X)
        Sxy += np.einsum('df,cf->fdc', Y, X.conj())
        k += 1
    return Sxx / k, Sxy / k, Sdx / k, k

# 1) loopback check: RSP should track DRV channel by channel
d = read_tim(os.path.join(base, "case5", "simult_loopback_DRV.tim"))
r = read_tim(os.path.join(base, "case5", "simult_loopback_RSP.tim"))
print("[loopback] drv ch:", d.channel_names, "| rsp ch:", r.channel_names)
for i in range(d.data.shape[0]):
    a, b = d.data[i], r.data[i]
    cc = np.corrcoef(a, b)[0, 1]; gain = np.std(b) / np.std(a)
    print(f"  ch{i+1}: corr={cc:.4f} rms_gain={gain:.4f} rms_drv={np.std(a):.4g} rms_rsp={np.std(b):.4g}")

# 2) H1 FRF on simult drv(21) -> rsp(28)
t0 = time.time()
drv = read_tim(os.path.join(base, "case5", "simult_drv.tim")); rsp = read_tim(os.path.join(base, "case5", "simult_rsp.tim"))
nfft = 2048
# per-channel RMS normalisation (RPC Inverse "scaling correction" for non-square FRF)
dsig = drv.data.std(axis=1, keepdims=True); rsig = rsp.data.std(axis=1, keepdims=True)
Sxx, Sxy, Sdx, k = welch_cross(drv.data / dsig, rsp.data / rsig, nfft=nfft)
print(f"[FRF] segments={k} lines={Sxx.shape[0]} dt={drv.dt} df={drv.fs/nfft:.3f}Hz  ({time.time()-t0:.1f}s)")
f = np.fft.rfftfreq(nfft, drv.dt)
# H1 = Sxy @ inv(Sxx); condition/rank diagnostics per line
H = np.zeros_like(Sxy); cond = np.zeros(len(f))
for i in range(len(f)):
    A = Sxx[i] + 1e-12 * np.trace(Sxx[i]).real / Sxx.shape[1] * np.eye(Sxx.shape[1])
    cond[i] = np.linalg.cond(A)
    H[i] = (Sxy[i] @ np.linalg.inv(A)) * (rsig / dsig.T)
# multiple coherence from residual: Syy_res = Syy - H Sxy^H ; we only have cross terms via Sxy & Sxx.
# gamma^2_M coherence = 1 - Syy_res/Syy needs Syy; recompute cheaply for a few channel pairs.
Syy = None
step = int(nfft * 0.5); win = np.hanning(nfft)
yy = np.zeros((nfft // 2 + 1, rsp.data.shape[0]), complex)
for s in range(0, rsp.data.shape[1] - nfft + 1, step):
    Y = np.fft.rfft(rsp.data[:, s:s + nfft] * win, axis=1); yy += (np.abs(Y) ** 2).T
Syy = (yy / k)
resid = np.zeros_like(Syy)
for i in range(len(f)):
    resid[i] = np.real(Syy[i] - np.einsum('dc,ec->de', H[i], Sxy[i].conj()).diagonal()) if False else 0
# direct per-line residual using stored segments is overkill; report magnitude + cond stats
label = drv.channel_names; rlab = rsp.channel_names
    # (rescaling applied above: H in original engineering units)
print("  cond(Sxx) median=%.3g p95=%.3g max=%.3g" % (np.median(cond), np.percentile(cond, 95), cond.max()))
# diagonal-like check: for each response channel find drive channel with max mean |H| in 1-30 Hz
band = (f >= 1) & (f <= 30)
for j in range(rsp.data.shape[0]):
    m = np.abs(H[band, j, :]).mean(axis=0); i = int(m.argmax())
    print(f"  rsp[{j+1:2d}] {rlab[j][:18]:18s} <- drv[{i+1:2d}] {label[i][:16]:16s} mean|H|={m[i]:.4g}")
np.save(os.path.join(os.path.dirname(__file__), "case5_H1.npy"), H.astype(np.complex64))
print("saved case5_H1.npy", H.shape, f"[{f[0]:.2f}..{f[-1]:.2f}] Hz")
