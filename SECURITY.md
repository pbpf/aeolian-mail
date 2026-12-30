<!-- SPDX-License-Identifier: CC-BY-SA-4.0 -->
# 安全报告

如果问题可能导致邮件、凭据或附件泄露，或影响其他用户的系统安全，请通过仓库 **Security → Report a vulnerability** [私下报告](https://github.com/pbpf/aeolian-mail/security/advisories/new)。如果该选项不可用，请在普通 Issue 中仅请求建立私下联系渠道，等渠道确认后再提供细节。

建议包含以下信息。

- 软件版本或提交号、安装方式、发行版和桌面环境。
- 影响范围、触发条件、预期结果和实际结果。
- 可用虚构邮箱和模拟数据重现问题的最简步骤。

请勿提供真实密码、授权码、令牌、完整邮件、附件、密钥环内容、数据库或原始网络日志。截图需先遮盖账户和个人信息。若凭据已公开，请先在邮箱服务商处撤销并重新生成。

当前项目处于开发阶段。请注明问题是否仍出现在 `main`，无需为报告问题而在真实邮箱中重复触发。普通功能问题请使用[问题模板](https://github.com/pbpf/aeolian-mail/issues/new/choose)。

## 本地隐私

凭据由桌面 Secret Service 保存。SQLite 邮件缓存未单独加密，分享配置或备份前请核对目录内容。通知可设置为仅显示邮件数量。详见[本地存储和同步范围](README.md#同步范围与本地数据)。
