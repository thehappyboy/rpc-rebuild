# 跨平台桌面工作台与 Windows 专属台架插件隔离

Stage 1 离线工作台同时面向 **macOS（Apple Silicon / Intel）与 Windows（x64）** 工程师电脑与试验室工控机。全栈选用 64 位 Python 3.14（`rpc_native` + FastAPI）与 React / TypeScript / uPlot / Tauri v2，严格禁止在 Stage 1 核心代码中引入 COM、Win32 API、注册表读写或路径硬编码。

项目清单内部一律采用 POSIX `/` 相对路径与 UTF-8 编码；本地单写者锁（`.writer.lock`）采用跨平台原子锁实现，确保整目录在 macOS 与 Windows 间自由搬迁无断链。

未来 Stage 2 的 MTS 793 实时桥接（CCAPI/Coops 或其他 793 客户端接口）受限于厂商软件仅支持 Windows，明确隔离为**仅 Windows 可选插件**。在 macOS 上自动隐藏或禁用实机连接入口，不影响任何离线数据导入、通道核对、辨识、求逆、虚拟闭环、耐久评价与报告功能。

本决定细化 [ADR-0001](0001-offline-control-boundary.md)、[ADR-0002](0002-portable-project.md) 与 [ADR-0010](0010-import-and-linear-accuracy.md)。
