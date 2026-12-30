<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# <img src="assets/aeolian.svg" width="42" height="42" alt=""> 风铃邮件 · Aeolian

轻量的 Linux 桌面邮件客户端。把多个邮箱放进同一个收件箱，关掉窗口后仍可收信，通过系统托盘和桌面通知处理新邮件。

**[下载最新版本 0.1.12](https://github.com/pbpf/aeolian-mail/releases/tag/v0.1.12)** · Debian 13 amd64 / KDE Plasma · [从源码构建](#从源码构建) · [参与开发](CONTRIBUTING.md) · [安全报告](SECURITY.md) · [GPL-3.0-or-later](LICENSE)

![收件箱中的虚构示例邮件，左侧切换邮箱文件夹，中间筛选未读，右侧阅读正文和保存附件](docs/inbox.png)

- **高效同步**　IMAP 批量获取新邮件，并在服务器支持 IDLE 时复用连接、及时收信。POP3 支持定时收取，服务器支持 PIPELINING 时可批量请求小邮件，减少网络往返。
- **收发邮件**　IMAP 双向同步已读和星标，SMTP 支持发送正文与附件。阅读窗可分隔历史引用，回复会保留 HTML 引用层级。
- **批量处理**　可组合搜索、仅看未读和跨页全选，再一次标为已读。
- **导出与打印**　支持 [EML 导出和 PDF 打印](#导出-eml-与打印-pdf)，也可以独立打印本地 EML 文件。
- **后台运行**　Qt 6 窗口与收信服务分离，可选登录自启。关闭窗口后仍能在托盘查看未读数。
- **本地存储**　凭据交给系统密钥环，邮件缓存保存在本地 SQLite 数据库。正文以纯文本显示，不加载远程图片。

Aeolian is a lightweight Qt 6 mail client for Linux with IMAP, POP3, SMTP, a unified inbox, background sync and desktop notifications. Batched IMAP fetches and POP3 pipelining on compatible servers reduce network round trips. The interface is currently in Simplified Chinese.

## 开始使用

从 [GitHub Releases](https://github.com/pbpf/aeolian-mail/releases/tag/v0.1.12) 下载预编译包，选择一种方式[安装并启动](#安装和桌面集成)。也可[从源码构建](#从源码构建)，然后运行 `./build/aeolian`。

| 适用环境 | 下载 0.1.12 |
| --- | --- |
| Debian 13 amd64（推荐） | [DEB 安装包](https://github.com/pbpf/aeolian-mail/releases/download/v0.1.12/aeolian_0.1.12_amd64.deb) |
| 兼容 Debian 13 的 x86_64 Linux 桌面 | [AppImage](https://github.com/pbpf/aeolian-mail/releases/download/v0.1.12/Aeolian-0.1.12-x86_64.AppImage) |

[SHA-256 校验文件](https://github.com/pbpf/aeolian-mail/releases/download/v0.1.12/SHA256SUMS) · [更新记录](CHANGELOG.md)

DEB 和 AppImage 共享本地数据。切换安装方式前，请先从托盘选择「退出并停止收信」。

1. 选择「添加邮箱」，填写地址与发件人姓名，选择 IMAP 或 POP3。填写服务商提供的收发信服务器、端口、加密方式与用户名。
2. 填入密码或应用专用授权码。如果收发信使用不同凭据，关闭「使用收信密码」。点「测试连接」并行检查收发信登录，测试不会发送邮件。按 Esc 或点「取消测试」可以中止测试并保留已填内容。
3. 保存后开始导入收件箱。首次导入由新到旧分批进行，历史邮件默认不提醒。可用「设置 → 邮箱账户」增加其他账户。
4. 进入「设置 → 后台与提醒」测试系统通知。需要自动收信时，打开「登录系统时自动启动」并点「完成」。此选项会写入当前用户的 systemd 服务配置。

| 连接 | 直接 TLS 常用端口 | STARTTLS 常用端口 |
| --- | ---: | ---: |
| IMAP 收信 | 993 | 143 |
| POP3 收信 | 995 | 110 |
| SMTP 发信 | 465 | 587 |

具体端口以服务商提供的配置为准。只支持加密连接和密码或应用专用授权码。尚未提供 OAuth 浏览器授权。只允许 OAuth 登录的账户目前无法接入。需要可用且已解锁的 Secret Service 密钥环，例如开启此功能的 KWallet 或 GNOME Keyring。

## 安装和桌面集成

**DEB**　在桌面软件安装程序里打开安装包，或在包所在目录执行以下命令。安装后可从应用菜单搜索「风铃邮件」或 Aeolian 启动。卸载程序可运行 `sudo apt remove aeolian`，用户邮件和配置会保留。

```sh
sudo apt install ./aeolian_0.1.12_amd64.deb
```

**AppImage**　在兼容 Debian 13 的 x86_64 桌面上使用。包含 Qt 6、Python 3.13 和密钥环接口，仍需系统提供兼容的 glibc、图形环境、TLS 库、CA 证书、会话 D-Bus 和 Secret Service。首次直接启动时会建立当前用户的菜单和图标，程序副本放在 `~/.local/opt/aeolian/Aeolian.AppImage`。已找到系统级桌面入口时跳过自动集成。只想试用时用 `AEOLIAN_NO_INTEGRATION=1 ./Aeolian-0.1.12-x86_64.AppImage`。

```sh
chmod +x ./Aeolian-0.1.12-x86_64.AppImage
./Aeolian-0.1.12-x86_64.AppImage
```

可用 `--install` 单独安装 AppImage 菜单入口，或用 `--uninstall` 移除受管副本、入口及对应图标。切换到 DEB 前请先移除用户级 AppImage 入口。遇到 FUSE 挂载限制时在文件名后加 `--appimage-extract-and-run`，放在其他参数之前。此模式也可用于安装和卸载。普通目录版需将 `aeolian` 与 `worker/` 文件夹放在一起。

**任务栏**　应用菜单文件名为 `org.aeolian.Mail.desktop`，Wayland 应用标识和图标名均为 `org.aeolian.Mail`，X11 窗口类为 `aeolian`。提供 SVG 和 10 种尺寸的 PNG 图标。安装不会改变任务栏的固定顺序。

## 筛选和批量处理

1. 在收件箱或其他收信文件夹点击「仅看未读」。窄窗口中按钮显示「未读」。再次点击即可查看全部邮件。可同时使用搜索框和邮箱下拉框。
2. 点击每封邮件左侧的复选框单独勾选，也可以点「全选」或在列表按 Ctrl+A 选中当前条件下所有分页的结果。勾选不会打开邮件或改变已读状态。全选后可逐封取消，按 Esc 可清空选择。
3. 点击「标为已读」。未读视图会移除已处理的邮件，收件箱和托盘未读数随之更新。IMAP 账户会在后台分批同步到服务器，POP3 账户仅更新本机。全选后新到的邮件、其他搜索结果和移出当前文件夹的邮件都不受影响。

切换邮箱、文件夹或筛选条件会清空勾选。翻页时保留勾选。搜索框与正文获得焦点时，Ctrl+A 仍用于选择文本。

## 导出 EML 与打印 PDF

| 操作 | 快捷键 | 使用方法 |
| --- | --- | --- |
| 导出 EML | Ctrl+Shift+S | 打开邮件，点「导出 EML」，选择保存位置。 |
| 打印当前邮件 | Ctrl+P | 点「打印」。程序在内存中自动取得 EML，解析后打开预览，无需先保存文件。 |
| 打印本地 EML | Ctrl+O | 点窗口顶部的「打印本地 EML…」，选择已有的 `.eml` 文件。无需配置邮箱。 |

还可以在支持快捷操作的桌面菜单中右击风铃邮件，选择「打印本地 EML 为 PDF」。命令行执行 `aeolian --print-eml` 可直接打开文件选择框，也可以用 `aeolian --print-eml "会议安排.eml"` 指定文件。独立打印不会启动收信服务、打开邮件库或将文件导入收件箱。

![使用虚构邮件演示 PDF 预览和排版间距设置](docs/print.png)

预览中可调整纸张、方向和正文字号，双击预览切换整页和适合宽度，用 Page Up 和 Page Down 翻页。点「保存为 PDF…」后选择位置。正文优先使用纯文本，HTML 邮件提取文字和链接，不加载远程图片。附件清单可关闭，仅列出文件名和大小。EML 上限为 32 MiB，打印正文最多 2,097,152 个字符、2,000 页。

**邮件来源**　收件箱中的邮件通过 IMAP 或 POP3 重新取得原件，保留原始邮件头和附件。草稿与已发送邮件从本机内容重建，需要原附件仍可用。旧版记录缺少附件内容摘要，只能核对大小与修改时间，请确认附件内容。无法取得原件或重建附件时，若有可用的缓存正文，可以确认改用纯文本副本。副本不含原始邮件头和附件，超长正文可能已截断。

在「排版间距」可以选择紧凑、标准或宽松预设，也可手动调整行距、段间距和页边距。标准和宽松保留邮件中的连续空行。开启「压缩空行」会把连续空行合为一个小间隙，适合节省纸张。

EML 和 PDF 可能含个人信息。分享前请核对收发件人、引用内容和附件。

## 日常操作

- 从 0.1.8 起，阅读窗会分隔本次回复和可识别的历史引用。连续引用可用「收起历史引用」折叠，夹在引用之间的回复仍会显示。已缓存邮件在打开时自动应用排版。
- 左侧导航切换文件夹，顶部下拉框切换邮箱或合并查看，搜索只查询当前文件夹内已缓存的邮件。列表右上角可切换紧凑模式。窗口变窄后，使用返回按钮在列表与正文之间切换。
- 点击 × 默认释放主窗口，后台继续同步。最小化按钮保留任务栏入口。桌面未提供可用托盘时，点击 × 回退为最小化。可在设置中将关闭行为改成「退出并停止收信」。
- 单击托盘图标打开收件箱，右键可写信、同步、暂停提醒一小时、进入设置或退出。暂停期间仍收信。未读徽标取所有账户的本地收件箱总数，感叹号表示同步异常。
- 桌面通知可打开新邮件或标为已读，连续来信会合并。锁屏或无法判断锁屏状态时仅显示数量。通知按钮、时间和徽标外观受桌面环境影响。
- 写邮件时可按 Ctrl+S 保存草稿。先存草稿再发送，发信失败时保留草稿。若提示投递结果未知或部分成功，请先核对收件情况，避免重复发送。
- 从 0.1.9 起，回复同时发送纯文本和 HTML。原格式可用时保留引用层级、表格、列表和常见样式。原格式未取回或编辑了引用时，按编辑器里的引用层级生成 HTML。引用不携带脚本、图片或原附件。网页邮箱可以使用 HTML 版本渲染，具体外观取决于网页邮箱。
- 快捷键包括 Ctrl+N 写信、Ctrl+K 搜索、Ctrl+R 回复、Ctrl+Enter 发送、F5 同步、Ctrl+Q 退出并停止收信。

## 同步范围与本地数据

**收件箱**　IMAP 只同步 INBOX，优先用 IDLE 接收变化，也会按设置的间隔检查。测试连接及下载附件使用只读模式。后台仅在有标记要上传时请求写权限。POP3 默认每 5 分钟检查，可选 1 至 60 分钟。依赖服务器提供 UIDL 进行去重，客户端不发送 DELE。POP3 服务器本身的保留期限仍由服务商决定。

**IMAP 已读和星标**　打开未读邮件、切换已读或未读、添加或取消星标、批量和通知里的「标为已读」都会同步到服务器。每次只修改对应标记，保留其他标记。网页版或其他设备的改动会在同步时更新到本机，也可按 F5 立即检查。POP3 的已读和星标仅保存在本机。

**断网与冲突**　客户端先保存操作，后台写入并向服务器核实。断网或服务器拒绝写入时保留待同步项，恢复连接或下次同步时重试。同一标记有尚未确认的操作时，以本机最后一次选择为准。若服务器收件箱重建或原邮件已不在收件箱，对应标记只保留在本机。

**网易邮箱与 IMAP**　服务器声明支持 ID 扩展时，风铃邮件在登录后、只读打开收件箱前发送客户端名称、版本和项目名称。标识中不含邮箱地址、密码、主机名或设备编号。测试连接、后台同步和下载附件都使用同一流程。若出现「Unsafe Login」，请登录网页版邮箱查看安全提示，确认已开启 IMAP 服务并使用客户端授权码。已有的 POP3 账户可保留，测试 IMAP 时可通过「添加邮箱」单独填写配置，测试本身不会保存账户。

**耗时排查**　遇到收发缓慢时，打开「设置 → 邮箱账户」，编辑对应账户并点「测试连接」。收信和发信会并行测试，分别显示通过状态。结果按秒列出准备凭据、域名解析、TCP 连接、握手与应答、登录等耗时，并单列 IMAP 客户端标识、打开收件箱或 POP3 检查等步骤。可以单独复制耗时信息，其中不含邮箱地址、密码或服务器原始响应。测试在 60 秒后自动结束。

若准备凭据耗时较长，可先查看桌面密钥环是否在等待解锁。若解析或连接较慢，可检查网络和 DNS。主机有多个地址时，首个地址迟迟没有响应会在 250 毫秒后尝试备用地址。每次只通过一条连接登录。若登录或握手慢，可结合服务器状态判断。实际发送仍要等服务器确认，客户端不会在结果未知时自动重发。

**批量收信**　支持 PIPELINING 的 POP3 服务器可一次接收最多 8 条小邮件下载请求，大邮件和未声明支持的服务器仍逐封收取。IMAP 批量获取格式相同的正文，并在支持 IDLE 时复用连接。

**本地整理**　归档、删除和恢复只改变本地文件夹。草稿和已发送副本保存在本机。不会在服务器上移动或删除邮件。只要原邮件仍在 IMAP 收件箱，本机归档或移到废纸篓后仍可同步其已读和星标。移除账户会清除对应的本地缓存、待同步标记、草稿、已发送副本及密钥环条目。

**正文与附件**　正文以纯文本呈现，HTML 提取文字和链接，不加载远程图片。IMAP 优先按需获取附件，遇到不支持的结构会回退到整封解析。POP3 一般需要下载整封邮件再解析。收到的附件仅缓存名称和大小，点击保存时重新向服务器取回。重要附件请在原邮件离开服务器收件箱之前另存。草稿与已发送附件记录本地源路径，转发默认仅含正文。发信附件合计上限 20 MiB，整封下载及单个 IMAP 附件有 32 MiB 限制，超长正文会截断并显示提示。

**存储**　邮箱凭据存放在系统密钥环。账户配置、正文、搜索摘要与草稿存放在用户私有目录 `$XDG_DATA_HOME/aeolian/mail.sqlite3`，通常为 `~/.local/share/aeolian/mail.sqlite3`。数据库未额外加密。界面偏好保存在 Qt 的用户配置目录。备份前先完全退出，再复制整个邮件数据目录。密钥环凭据需要另行管理。

登录后自动收信需要系统密钥环已解锁。从 0.1.12 起，若已有对应的凭据放在系统登录密钥环，风铃邮件会优先读取并在该位置更新它。若凭据所在密钥环仍锁定，点击「立即同步」可打开系统解锁提示，解锁后继续同步。

## 后台运行

前台和后台是同一可执行文件的两个独立进程，通过会话 D-Bus 协作。未配置邮箱时不启动常驻协议助手。已配置邮箱时，一个助手为各账户独立执行同步和断线重试。重试从 30 秒开始，最长间隔 15 分钟。主窗口关闭后可以重新打开，不会重复启动收信实例。

在构建目录或便携版目录可使用下列命令。系统安装版可将 `./aeolian` 换成 `aeolian`。

```sh
./aeolian
./aeolian --service
./aeolian --open settings
./aeolian --open compose
./aeolian --quit
```

登录自启默认关闭，启用后以当前用户的图形会话为单位运行。从 0.1.10 起，切换 DEB 与 AppImage 后，启动主窗口会更新由风铃邮件管理的自启路径。自定义 systemd 用户服务可继续通过 `systemctl --user` 管理。手动启动的后台进程在本次会话中可以继续工作，下一次登录由 systemd 接管。

```sh
systemctl --user status aeolian.service
journalctl --user -u aeolian.service -n 40
```

如果测试通知没有出现，请检查桌面通知权限与勿扰模式。如果登录失败，请检查服务商是否开启了对应协议、是否要求客户端授权码、服务器地址与端口是否匹配。若密钥环不可用，风铃邮件会提示错误，不会回退到明文保存密码。

## 从源码构建

依赖 Qt 6 Widgets、D-Bus、SVG 图像插件、C++20 编译器、CMake 和 Python 3.13。运行时需要 Python GI 和 Secret Service。在 Debian 13 上可执行以下命令。

```sh
sudo apt install git build-essential cmake ninja-build qt6-base-dev librsvg2-bin desktop-file-utils qt6-qpa-plugins qt6-wayland libqt6svg6 qt6-translations-l10n python3 python3-gi gir1.2-secret-1 python3-dbus dbus-daemon openssl ca-certificates gnome-keyring fonts-wqy-microhei poppler-utils
git clone https://github.com/pbpf/aeolian-mail.git
cd aeolian-mail
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr
cmake --build build --parallel
ctest --test-dir build --output-on-failure
./build/aeolian
./packaging/build-deb.sh build aeolian_0.1.12_amd64.deb
```

测试使用临时数据库、离线邮件样本、隔离套接字、临时证书、独立 D-Bus 会话和临时密钥环。系统无 GNOME Keyring 时会跳过可选的密钥环集成测试。请使用 CTest 运行，避免在日常桌面的会话总线上直接执行桌面测试。

### 构建 AppImage

在 Debian 13 amd64 的上述构建环境中另装 `patchelf`、`squashfs-tools`。从 [AppImage 官方 type2-runtime 发行页](https://github.com/AppImage/type2-runtime/releases/tag/continuous) 取得 `runtime-x86_64`。脚本离线打包并校验运行时 SHA-256，本版使用提交 `fedfad51acc2860b2916a1eef32ba4a500ff31ef` 的产物。若滚动发行已更新，请先核实新版来源和摘要再更新脚本中的校验值。

```sh
./packaging/build-appimage.py build /path/to/runtime-x86_64 Aeolian-0.1.12-x86_64.AppImage
./tests/check-appimage.sh ./Aeolian-0.1.12-x86_64.AppImage
```

集成测试在临时用户目录、独立会话总线中验证菜单安装、启动、后台进程与卸载。分发二进制包前请核对[第三方组件与源码说明](THIRD_PARTY.md)。

## 贡献与许可

欢迎[报告问题](https://github.com/pbpf/aeolian-mail/issues)和[参与开发](CONTRIBUTING.md)。请用虚构邮件重现问题，涉及安全漏洞时请按[安全报告指南](SECURITY.md)私下反馈。

Copyright © 2026 Aeolian contributors.

本项目的程序、测试、打包脚本、示例代码和原创图标采用 [GNU GPL 第 3 版或任何后续版本](LICENSE)（`GPL-3.0-or-later`）。项目文档正文和示例截图采用 [知识共享署名—相同方式共享 4.0 国际许可协议](LICENSES/CC-BY-SA-4.0.txt)。第三方组件保留各自许可。详见[版权声明](COPYRIGHT)、[品牌使用指引](BRANDING.md)与[更新记录](CHANGELOG.md)。

Aeolian is free software. You may redistribute and modify it under the GNU General Public License as published by the Free Software Foundation, either version 3 of the License or, at your option, any later version. It is distributed without any warranty, including the implied warranties of merchantability or fitness for a particular purpose.
