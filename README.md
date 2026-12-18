无需在目标机器安装任何 Java、Scala、sbt、Mill 或 Python，拷贝单个文件即可离线编译 SpinalHDL 代码：
| 平台  | 产物路径 | 大小 | 说明|
| --- | --- | --- | --- |
| Windowsx64 | dist/spinalc-windows-x64.cmd | 81 MB | 单文件Batch自解压脚本，首次运行自动解压到 `%LOCALAPPDATA%\spinalc\`, 后续跳过powershell直接运行内嵌JRE |
| Linux x64 | dist/spinalc-linux-x64.sh | 84MB | 单文件 POSIX sh 自解压脚本，首次运行自动解压到 `~/.cache/spinalc/`, 后续秒级复用。|

# 使用

`-- version` 查看工具链版本：

```bash
> .\dist\spinalc-windows-x64.cmd --version
spinalc (offline SpinalHDL compiler)
  SpinalHDL : 1.15.1
  Scala     : 2.13.12
  JDK       : jdk-21.0.13.1+2
  Target    : windows-x64
  Build ID  : b991bcb387e390c6

```
正常编译：
---
 Windows（CMD / PowerShell / Git Bash）：
  :: 单文件直接生成 Verilog（自动探测入口 App/main）
  dist\spinalc-windows-x64.cmd examples\SingleCounter.scala --out rtl

  :: 向用户代码透传参数（如指定 16-bit 位宽；源码未变自动命中缓存跳过 scalac）
  dist\spinalc-windows-x64.cmd examples\SingleCounter.scala --out rtl16 -- 16

  :: 多文件目录（支持 spinal.lib._）指定入口生成 Verilog / VHDL
  dist\spinalc-windows-x64.cmd examples\multi_fifo --main demo.FifoVerilog --out rtl_v
  dist\spinalc-windows-x64.cmd examples\multi_fifo --main demo.FifoVhdl --out rtl_vhd

  :: 常用辅助参数
  dist\spinalc-windows-x64.cmd --version
  dist\spinalc-windows-x64.cmd examples\SingleCounter.scala --compile-only
  dist\spinalc-windows-x64.cmd examples\SingleCounter.scala --no-cache --verbose
  dist\spinalc-windows-x64.cmd --clean-cache

  Linux：
  chmod +x dist/spinalc-linux-x64.sh
  ./dist/spinalc-linux-x64.sh examples/SingleCounter.scala --out rtl
  ./dist/spinalc-linux-x64.sh examples/multi_fifo --main demo.FifoVerilog --out rtl_v
  

## 打包/升级版本：
```bash
  # 打包器本身仅依赖 Python 3 标准库（无需本机预装 JDK / Scala / Go / C 编译器）：

  # 同时打包 Linux x64 + Windows x64 最新版 SpinalHDL
  python build.py --target all

  # 指定特定 SpinalHDL 版本或仅打单平台
  python build.py --target linux --spinal-version 1.15.1
  python build.py --target windows --spinal-version latest

  # 如有特殊需要，也可以同时指定 Scala 版本或 JDK 大版本
  python build.py --target all --spinal-version 1.15.1 --scala-version 2.13.12 --jdk-major 21
```
