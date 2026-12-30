<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# 参与风铃邮件开发

欢迎报告问题、改进文档、补充测试或提交代码。怀疑存在安全漏洞时，请按[安全报告指南](SECURITY.md)私下联系维护者，避免在公开 Issue 或合并请求中披露细节。

## 报告问题

先在 [Issues](https://github.com/pbpf/aeolian-mail/issues) 搜索相似报告。新报告尽量说明应用版本、安装方式、Linux 发行版、桌面环境、收发信协议、复现步骤和预期结果。

请用 `user@example.test` 等虚构地址和示例邮件复现。排查连接速度时，可以提供「测试连接」中的分段耗时。请勿公开密码、授权码、令牌、真实邮箱地址、邮件内容、附件、数据库或原始协议日志。截图和提交记录也可能包含个人信息。

## 构建与测试

按 [README 的构建说明](README.md#从源码构建) 安装依赖，在仓库根目录运行以下命令。

```sh
cmake -S . -B build -G Ninja -DCMAKE_BUILD_TYPE=Debug -DCMAKE_INSTALL_PREFIX=/usr
cmake --build build --parallel
ctest --test-dir build --output-on-failure
```

- `src/` 是 Qt 6 和 C++20 实现的窗口、托盘和后台服务。界面交互测试见 `tests/ui_smoke.cpp`。
- `worker/` 用 Python 3.13 实现邮件协议、本地缓存和凭据访问。修改后重新构建，让构建目录中的副本同步更新。协议测试可参考 `tests/test_flag_wire.py` 中的模拟服务器。
- `packaging/` 包含 DEB 和 AppImage 的打包脚本与桌面入口。
- `tests/test_eml.py` 检查原件获取与离线解析，`tests/print_mail.cpp` 检查预览、保存和独立启动。装有 `poppler-utils` 时还会检查 PDF 的页数和正文。

现有测试使用临时数据和模拟邮箱，无需真实账号。请通过 CTest 运行桌面测试，它会为 `tests/desktop.py` 建立独立的 D-Bus 会话。系统缺少 GNOME Keyring 时，密钥环测试可能跳过。

## 提交改动

尽量让一个合并请求解决一个问题。修复缺陷时可附上能复现原问题的回归测试。提交前用 `git diff --cached` 检查改动，确认没有夹带本机配置或私人数据。在合并请求中写明改动目的、验证结果和未验证的场景。

代码、代码示例、图标和 GitHub 模板采用 `GPL-3.0-or-later`，项目文档正文采用 `CC-BY-SA-4.0`。请确保有权按对应许可证贡献内容，引入第三方材料时说明来源和许可。
