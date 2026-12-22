import sys, glob, os
sys.path.insert(0, os.path.dirname(__file__))
from rpc_io import read_tim
base = os.path.join(os.path.dirname(__file__), "..", "reference", "RPC Technology", "1_Tools", "8_Case Signals")
for p in sorted(glob.glob(os.path.join(base, "**", "*.tim"), recursive=True)):
    th = read_tim(p)
    h = th.header
    peak = float(abs(th.data).max())
    print(f"{os.path.relpath(p, base):45s} {h['TIME_TYPE']:9s} ch={len(th.channel_names):2d} fs={th.fs:7.2f}Hz T={th.data.shape[1]*th.dt:8.2f}s dtype={h['DATA_TYPE']:13s} frames={h['FRAMES']:>4s} peak={peak:.4g}")
