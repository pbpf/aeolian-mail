<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# <img src="assets/aeolian.svg" width="42" height="42" alt=""> 风铃邮件 · Aeolian

轻量的 Linux 桌面邮件客户端。把多个邮箱放进同一个收件箱，关掉窗口后仍可收信，通过系统托盘和桌面通知处理新邮件。

**0.1.4 开发版** · Debian 13 amd64 / KDE Plasma · [从源码构建](#从源码构建) · [参与开发](CONTRIBUTING.md) · [安全报告](SECURITY.md) · [GPL-3.0-or-later](LICENSE)

![收件箱中的虚构示例邮件，左侧切换邮箱文件夹，中间筛选未读，右侧阅读正文和保存附件](docs/inbox.png)

- **收发邮件**　IMAP 支持 IDLE 和已读、星标双向同步。POP3 支持定时收取，SMTP 支持发送正文与附件。
- **批量处理**　可组合搜索、仅看未读和跨页全选，再一次标为已读。
- **后台运行**　Qt 6 窗口与收信服务分离，可选登录自启。关闭窗口后仍能在托盘查看未读数。
- **本地存储**　凭据交给系统密钥环，邮件缓存保存在本地 SQLite 数据库。正文以纯文本显示，不加载远程图片。

Aeolian is a lightweight Qt 6 mail client for Linux with IMAP, POP3, SMTP, a unified inbox, background sync and desktop notifications. The interface is currently in Simplified Chinese.

## 开始使用

**从源码运行**　首次使用请先按[构建说明](#从源码构建)安装依赖，在仓库根目录完成构建。之后运行 `./build/aeolian`。公开仓库提供源码与打包脚本，以下安装示例使用本地构建的文件。

**使用发行包**　Debian 13 推荐使用 DEB。不同版本共享同一份本地数据，切换前请先从托盘选择「退出并停止收信」。若之前曾设置登录自启，切换安装路径前先在旧版里关闭自启，在新版中重新开启。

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
sudo apt install ./aeolian_0.1.4_amd64.deb
```

**AppImage**　在兼容 Debian 13 的 x86_64 桌面上使用。包含 Qt 6、Python 3.13 和密钥环接口，仍需系统提供兼容的 glibc、图形环境、TLS 库、CA 证书、会话 D-Bus 和 Secret Service。首次直接启动时会建立当前用户的菜单和图标，程序副本放在 `~/.local/opt/aeolian/Aeolian.AppImage`。已找到系统级桌面入口时跳过自动集成。只想试用时用 `AEOLIAN_NO_INTEGRATION=1 ./Aeolian-0.1.4-x86_64.AppImage`。

```sh
chmod +x ./Aeolian-0.1.4-x86_64.AppImage
./Aeolian-0.1.4-x86_64.AppImage
```

可用 `--install` 单独安装 AppImage 菜单入口，或用 `--uninstall` 移除受管副本、入口及对应图标。切换到 DEB 前请先移除用户级 AppImage 入口。遇到 FUSE 挂载限制时在文件名后加 `--appimage-extract-and-run`，放在其他参数之前。此模式也可用于安装和卸载。普通目录版需将 `aeolian` 与 `worker/` 文件夹放在一起。

**任务栏**　应用菜单文件名为 `org.aeolian.Mail.desktop`，Wayland 应用标识和图标名均为 `org.aeolian.Mail`，X11 窗口类为 `aeolian`。提供 SVG 和 10 种尺寸的 PNG 图标。安装不会改变任务栏的固定顺序。若曾固定旧便携版的快捷方式，可取消固定后从菜单重新固定。

## 筛选和批量处理

1. 在收件箱或其他收信文件夹点击「仅看未读」。窄窗口中按钮显示「未读」。再次点击即可查看全部邮件。可同时使用搜索框和邮箱下拉框。
2. 点击每封邮件左侧的复选框单独勾选，也可以点「全选」或在列表按 Ctrl+A 选中当前条件下所有分页的结果。勾选不会打开邮件或改变已读状态。全选后可逐封取消，按 Esc 可清空选择。
3. 点击「标为已读」。未读视图会移除已处理的邮件，收件箱和托盘未读数随之更新。IMAP 账户会在后台分批同步到服务器，POP3 账户仅更新本机。全选后新到的邮件、其他搜索结果和移出当前文件夹的邮件都不受影响。

切换邮箱、文件夹或筛选条件会清空勾选。翻页时保留勾选。搜索框与正文获得焦点时，Ctrl+A 仍用于选择文本。

## 日常操作

- 左侧导航切换文件夹，顶部下拉框切换邮箱或合并查看，搜索只查询当前文件夹内已缓存的邮件。列表右上角可切换紧凑模式。窗口变窄后，使用返回按钮在列表与正文之间切换。
- 点击 × 默认释放主窗口，后台继续同步。最小化按钮保留任务栏入口。桌面未提供可用托盘时，点击 × 回退为最小化。可在设置中将关闭行为改成「退出并停止收信」。
- 单击托盘图标打开收件箱，右键可写信、同步、暂停提醒一小时、进入设置或退出。暂停期间仍收信。未读徽标取所有账户的本地收件箱总数，感叹号表示同步异常。
- 桌面通知可打开新邮件或标为已读，连续来信会合并。锁屏或无法判断锁屏状态时仅显示数量。通知按钮、时间和徽标外观受桌面环境影响。
- 写邮件时可按 Ctrl+S 保存草稿。先存草稿再发送，发信失败时保留草稿。若提示投递结果未知或部分成功，请先核对收件情况，避免重复发送。
- 快捷键包括 Ctrl+N 写信、Ctrl+K 搜索、Ctrl+R 回复、Ctrl+Enter 发送、F5 同步、Ctrl+Q 退出并停止收信。

## 同步范围与本地数据

**收件箱**　IMAP 只同步 INBOX，优先用 IDLE 接收变化，也会按设置的间隔检查。测试连接及下载附件使用只读模式。后台仅在有标记要上传时请求写权限。POP3 默认每 5 分钟检查，可选 1 至 60 分钟。依赖服务器提供 UIDL 进行去重，客户端不发送 DELE。POP3 服务器本身的保留期限仍由服务商决定。

**IMAP 已读和星标**　打开未读邮件、切换已读或未读、添加或取消星标、批量和通知里的「标为已读」都会同步到服务器。每次只修改对应标记，保留其他标记。网页版或其他设备的改动会在同步时更新到本机，也可按 F5 立即检查。POP3 的已读和星标仅保存在本机。

**断网与冲突**　客户端先保存操作，后台写入并向服务器核实。断网或服务器拒绝写入时保留待同步项，恢复连接或下次同步时重试。同一标记有尚未确认的操作时，以本机最后一次选择为准。若服务器收件箱重建或原邮件已不在收件箱，对应标记只保留在本机。

**升级到 0.1.3**　旧版本地的已读和星标会先保留。首次同步后，如有尚未与服务器一致的旧标记，可在「设置 → 邮箱账户」选中对应 IMAP 账户，点击「合并旧标记」并确认。合并只会标为已读或添加星标，不会把其他邮件改成未读或清除服务器星标。如果没有待合并的旧标记，按钮会隐藏。升级后的新操作自动同步。

**网易邮箱与 IMAP**　服务器声明支持 ID 扩展时，风铃邮件在登录后、只读打开收件箱前发送客户端名称、版本和项目名称。标识中不含邮箱地址、密码、主机名或设备编号。测试连接、后台同步和下载附件都使用同一流程。若出现「Unsafe Login」，请登录网页版邮箱查看安全提示，确认已开启 IMAP 服务并使用客户端授权码。已有的 POP3 账户可保留，测试 IMAP 时可通过「添加邮箱」单独填写配置，测试本身不会保存账户。

**耗时排查**　遇到收发缓慢时，打开「设置 → 邮箱账户」，编辑对应账户并点「测试连接」。收信和发信会并行测试，分别显示通过状态。结果按秒列出准备凭据、域名解析、TCP 连接、握手与应答、登录等耗时，并单列 IMAP 客户端标识、打开收件箱或 POP3 检查等步骤。可以单独复制耗时信息，其中不含邮箱地址、密码或服务器原始响应。测试在 60 秒后自动结束。

若准备凭据耗时较长，可先查看桌面密钥环是否在等待解锁。若解析或连接较慢，可检查网络和 DNS。主机有多个地址时，首个地址迟迟没有响应会在 250 毫秒后尝试备用地址。每次只通过一条连接登录。若登录或握手慢，可结合服务器状态判断。实际发送仍要等服务器确认，客户端不会在结果未知时自动重发。

**批量收信**　支持 PIPELINING 的 POP3 服务器可一次接收最多 8 条小邮件下载请求，大邮件和未声明支持的服务器仍逐封收取。IMAP 批量获取格式相同的正文，并在支持 IDLE 时复用连接。首次打开旧缓存时会自动创建未读统计索引。

**本地整理**　归档、删除和恢复只改变本地文件夹。草稿和已发送副本保存在本机。不会在服务器上移动或删除邮件。只要原邮件仍在 IMAP 收件箱，本机归档或移到废纸篓后仍可同步其已读和星标。移除账户会清除对应的本地缓存、待同步标记、草稿、已发送副本及密钥环条目。

**正文与附件**　正文以纯文本呈现，HTML 提取文字和链接，不加载远程图片。IMAP 优先按需获取附件，遇到不支持的结构会回退到整封解析。POP3 一般需要下载整封邮件再解析。收到的附件仅缓存名称和大小，点击保存时重新向服务器取回。重要附件请在原邮件离开服务器收件箱之前另存。草稿与已发送附件记录本地源路径，转发默认仅含正文。发信附件合计上限 20 MiB，整封下载及单个 IMAP 附件有 32 MiB 限制，超长正文会截断并显示提示。

**存储**　邮箱凭据存放在系统密钥环。账户配置、正文、搜索摘要与草稿存放在用户私有目录 `$XDG_DATA_HOME/aeolian/mail.sqlite3`，通常为 `~/.local/share/aeolian/mail.sqlite3`。数据库未额外加密。界面偏好保存在 Qt 的用户配置目录。备份前先完全退出，再复制整个邮件数据目录。密钥环凭据需要另行管理。

## 从旧版轻邮升级

先在旧版设置里关闭登录自启，再从托盘选择「退出并停止收信」。安装或运行 Aeolian 后，可在新版设置中重新开启自启。新版软件包和命令均为 `aeolian`，不会自动卸载旧的 `qingyou` 软件包。

首次使用风铃邮件时，若只存在旧版的 `$XDG_DATA_HOME/qingyou/mail.sqlite3`，程序继续原位使用该数据库，保留账号、草稿与邮件状态。两份数据库同时存在时优先使用新版库，不会合并或覆盖旧库。备份时请保留实际使用的整个目录。

新版可以读取旧密钥环中的凭据。主动重新保存账户后，凭据会改由新版密钥环条目管理，旧版可能需要重新授权。窗口布局、列表密度和托盘提示偏好会沿用，已有的新版偏好优先。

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

登录自启默认关闭，启用后以当前用户的图形会话为单位运行。自启服务记录程序的绝对路径。移动便携版或切换到安装版前，请先在旧版本设置中关闭自启，然后用新版本重新开启。手动启动的后台进程在本次会话中可以继续工作，下一次登录由 systemd 接管。

```sh
systemctl --user status aeolian.service
journalctl --user -u aeolian.service -n 40
```

如果测试通知没有出现，请检查桌面通知权限与勿扰模式。如果登录失败，请检查服务商是否开启了对应协议、是否要求客户端授权码、服务器地址与端口是否匹配。若密钥环不可用，风铃邮件会提示错误，不会回退到明文保存密码。

## 从源码构建

依赖 Qt 6 Widgets、D-Bus、SVG 图像插件、C++20 编译器、CMake 和 Python 3.13。运行时需要 Python GI 和 Secret Service。在 Debian 13 上可执行以下命令。

```sh
sudo apt install git build-essential cmake ninja-build qt6-base-dev librsvg2-bin desktop-file-utils qt6-qpa-plugins qt6-wayland libqt6svg6 qt6-translations-l10n python3 python3-gi gir1.2-secret-1 python3-dbus dbus-daemon openssl ca-certificates gnome-keyring
git clone https://github.com/pbpf/aeolian-mail.git
cd aeolian-mail
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Release -DCMAKE_INSTALL_PREFIX=/usr
cmake --build build --parallel
ctest --test-dir build --output-on-failure
./build/aeolian
./packaging/build-deb.sh build aeolian_0.1.4_amd64.deb
```

测试使用临时数据库、离线邮件样本、隔离套接字、临时证书、独立 D-Bus 会话和临时密钥环。系统无 GNOME Keyring 时会跳过可选的密钥环集成测试。请使用 CTest 运行，避免在日常桌面的会话总线上直接执行桌面测试。

### 构建 AppImage

在 Debian 13 amd64 的上述构建环境中另装 `patchelf`、`squashfs-tools`。从 [AppImage 官方 type2-runtime 发行页](https://github.com/AppImage/type2-runtime/releases/tag/continuous) 取得 `runtime-x86_64`。脚本离线打包并校验运行时 SHA-256，本版使用提交 `fedfad51acc2860b2916a1eef32ba4a500ff31ef` 的产物。若滚动发行已更新，请先核实新版来源和摘要再更新脚本中的校验值。

```sh
./packaging/build-appimage.py build /path/to/runtime-x86_64 Aeolian-0.1.4-x86_64.AppImage
./tests/check-appimage.sh ./Aeolian-0.1.4-x86_64.AppImage
```

集成测试在临时用户目录、独立会话总线中验证菜单安装、启动、后台进程与卸载。分发二进制包前请核对[第三方组件与源码说明](THIRD_PARTY.md)。

## 贡献与许可

欢迎[报告问题](https://github.com/pbpf/aeolian-mail/issues)和[参与开发](CONTRIBUTING.md)。请用虚构邮件重现问题，涉及安全漏洞时请按[安全报告指南](SECURITY.md)私下反馈。

Copyright © 2026 Aeolian contributors.

本项目的程序、测试、打包脚本、示例代码和原创图标采用 [GNU GPL 第 3 版或任何后续版本](LICENSE)（`GPL-3.0-or-later`）。项目文档正文和示例截图采用 [知识共享署名—相同方式共享 4.0 国际许可协议](LICENSES/CC-BY-SA-4.0.txt)。第三方组件保留各自许可。详见[版权声明](COPYRIGHT)、[品牌使用指引](BRANDING.md)与[更新记录](CHANGELOG.md)。

Aeolian is free software. You may redistribute and modify it under the GNU General Public License as published by the Free Software Foundation, either version 3 of the License or, at your option, any later version. It is distributed without any warranty, including the implied warranties of merchantability or fitness for a particular purpose.
