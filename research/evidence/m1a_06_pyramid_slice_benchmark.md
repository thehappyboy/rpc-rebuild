# M1a-06 性能基线实测：28 通道极值金字塔冷建与热窗口二进制切片

- **实测日期**：2026-12-23
- **对应工单**：`.scratch/m1a-data-kernel-and-slice-api/issues/06-pyramids-and-loopback-slice-api.md`
- **证据等级**：已证实（本机真实样本 + 真实 FastAPI `TestClient` 端到端实测）

## 1. 测试环境与样本摘要

- **操作系统**：`Windows-11-10.0.26200-SP0`
- **Python / 工具链**：64 位 CPython `3.14.10`（`uv` 托管 `.venv`），`numpy 2.5.5`、`pydantic 2.14.4`、`fastapi 0.168.4`、`uvicorn 0.58.0`、`httpx 0.29.0`
- **实测样本**：`reference/RPC Technology/1_Tools/8_Case Signals/case5/simult_rsp.tim`（只读外链模式导入临时便携项目，零改动原文件）
  - 文件大小：`36,268,544` bytes（34.59 MiB）
  - SHA-256：`11cfbb46972f0fd2dce9a6034e1d5c0189b5fb4bcb58849c95873ff2d8a1707b`
  - 通道数：`28`
  - 有效样本数：`647,168`（`tail_pad_samples = 0`）
- **金字塔配置**：`algo_version = "minmax-v1"`，`base_bucket_size = 64`，`level_factor = 4`，每桶 32 字节（`<f8, <f8, <u8, <u8`）
  - 磁盘缓存文件数：`196`（28 通道 × 7 层级：`64 / 256 / 1024 / 4096 / 16384 / 65536 / 262144`）
  - 磁盘缓存总占用：`12,088,608` bytes（11.53 MiB，约占原文件 33.3%，可随时删除 `cache/pyramids/` 确定性重建）

## 2. 端到端实测指标（FastAPI `TestClient` + Bearer Token + 二进制帧编码）

| 场景 | 采样轮次 | P50 耗时 (ms) | P95 耗时 (ms) | Max 耗时 (ms) | 峰值内存 (`tracemalloc`, MB) | 平均响应帧 (KB) |
|---|---:|---:|---:|---:|---:|---:|
| 28 通道金字塔冷建（清空 `cache/pyramids/` 后首次全窗请求 `bins=1024`） | 3 | 986.35 | 999.03 | 1000.44 | 311.42 | 896.70 |
| 28 通道热窗口金字塔切片（多缩放/非对齐窗口，`bins=1024`，`mode=pyramid`） | 30 | 51.41 | 97.74 | 397.80 | 23.32 | 896.70 |
| 28 通道高缩放原始点直出（512 点窗口，`bins=1024`，`mode=raw`） | 30 | 15.68 | 17.45 | 17.78 | 7.51 | 224.71 |

## 3. 边界与说明

- 所有实测均在临时便携项目目录完成，未改动 `reference/` 下任何只读文件，未写入任何凭据或 Token 到磁盘。
- `cold_peak_tracemalloc_mb`（311.42 MB）反映冷建时单次全量解码 28 × 647,168 `float64` 矩阵及逐层归约的瞬时 Python/NumPy 峰值内存；后续热切片与高缩放切片峰值内存分别稳定在 23.32 MB 与 7.51 MB。
- 热切片 P50 = 51.41 ms（28 通道全量、896.70 KB 二进制帧）与高缩放 P50 = 15.68 ms 满足 M1b 多窗口实时缩放交互需求。
