<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# 第三方组件与源码

Aeolian 的应用代码、测试和打包脚本位于[上游仓库](https://github.com/pbpf/aeolian-mail)。源码树不附带下列依赖的预编译副本。下列说明帮助打包者核对依赖，各组件的上游许可和实际构建版本决定其分发条件。

| 组件 | 用途 | 许可与来源 |
| --- | --- | --- |
| Qt 6、Qt SVG、Qt Wayland | 窗口、D-Bus、图标与桌面集成 | [Qt 开源许可说明](https://www.qt.io/development/open-source-lgpl-obligations)，逐模块核对适用的 LGPL 或 GPL 条款 |
| CPython 3.13 与标准库 | 邮件协议、MIME、SQLite、本地服务 | [Python 许可和第三方声明](https://docs.python.org/3.13/license.html) |
| PyGObject、GObject Introspection、libsecret | 对接桌面 Secret Service | [PyGObject](https://pygobject.gnome.org/)、[GObject Introspection](https://gi.readthedocs.io/)、[libsecret](https://gnome.pages.gitlab.gnome.org/libsecret/)，以各软件包的版权文件为准 |
| AppImage type2-runtime | 在 Linux 上装载或解压 AppImage | [本版运行时源码](https://github.com/AppImage/type2-runtime/tree/fedfad51acc2860b2916a1eef32ba4a500ff31ef)及其构建依赖 |

## 获取对应版本的源码

[0.1.12 发布页](https://github.com/pbpf/aeolian-mail/releases/tag/v0.1.12) 提供客户端源码、构建与打包脚本。该版 AppImage 使用的 Debian 组件和运行时与 0.1.7 一致，对应的源码归档见 [0.1.7 发布页](https://github.com/pbpf/aeolian-mail/releases/tag/v0.1.7)。

[0.1.9 发布页](https://github.com/pbpf/aeolian-mail/releases/tag/v0.1.9) 提供客户端源码、构建与打包脚本。0.1.9 AppImage 使用的 Debian 组件和运行时与 0.1.7 一致，可使用 0.1.7 发布页随附的对应源码归档。

[0.1.7 发布页](https://github.com/pbpf/aeolian-mail/releases/tag/v0.1.7) 和 [0.1.4 发布页](https://github.com/pbpf/aeolian-mail/releases/tag/v0.1.4) 均提供对应版本的客户端源码、构建与打包脚本。每个发布页也附有该版 AppImage 使用的 Debian 源包、运行时源码及构建说明。重新构建客户端可参照 [README](README.md#从源码构建)。

## 分发前检查

1. 保留与二进制一致的 Aeolian 源码、构建脚本和许可证。提供下载时，在二进制文件旁清楚标明取得对应源码的方式，包含适用许可要求的修改及构建材料。
2. DEB 依赖系统组件，可通过 `/usr/share/doc/<包名>/copyright` 核对 Debian 软件包声明。使用 `dpkg-deb --info` 检查当前包的依赖。
3. AppImage 还捆绑了 Qt 插件、Python 解释器及其标准库、密钥环接口和若干共享库。提取后可在 `usr/share/doc/aeolian/SOURCE-PACKAGES.tsv` 查看 Debian 二进制包和对应的源码包版本，在 `usr/share/doc/` 和 `usr/share/common-licenses/` 查看随附声明。运行时的许可声明位于 `usr/share/doc/aeolian/AppImage-licenses/`，校验值见打包脚本。
4. 用 [Debian Sources](https://sources.debian.org/) 或 [Debian Snapshot](https://snapshot.debian.org/) 核对完全匹配的源包，保留可重建的源码、补丁和安装信息。还要单独检查 AppImage 运行时及其静态依赖。发布者需按各许可证履行提供源码、许可声明及允许更换相关库等义务。仅列包名或上游首页不足以履行所有分发义务。

仓库内的许可文本保留原有声明。示例截图由界面测试使用虚构数据生成。
