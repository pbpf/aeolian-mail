// SPDX-FileCopyrightText: 2026 Aeolian contributors
// SPDX-License-Identifier: GPL-3.0-or-later
#include "dialogs.h"
#include "mailprint.h"
#include "readertext.h"
#include <QAbstractScrollArea>
#include <QScrollArea>
#include <QScrollBar>
#include <QScreen>
#include <QProgressDialog>
#include "client.h"

#include <QApplication>
#include <QCheckBox>
#include <QComboBox>
#include <QDateTime>
#include <QDialog>
#include <QDoubleSpinBox>
#include <QFileDialog>
#include <QFileInfo>
#include <QFormLayout>
#include <QGridLayout>
#include <QJsonArray>
#include <QLabel>
#include <QLineEdit>
#include <QListWidget>
#include <QMessageBox>
#include <QPainter>
#include <QPlainTextEdit>
#include <QPushButton>
#include <QRegularExpression>
#include <QShortcut>
#include <QSignalBlocker>
#include <QSpinBox>
#include <QTabWidget>
#include <QTimer>
#include <QVBoxLayout>

namespace {

void styleDialog(QDialog *dialog, const QString &title)
{
    dialog->setWindowTitle(title);
    dialog->setWindowFlag(Qt::WindowContextHelpButtonHint, false);
    const bool dark = QApplication::palette().color(QPalette::Window).lightness() < 128;
    dialog->setStyleSheet(QStringLiteral(R"(
        QDialog {background:%1; color:%2;}
        QLabel, QCheckBox {color:%2; background:transparent;}
        QLabel[role=heading] {font-weight:600; font-size:17px;}
        QLabel[role=note] {color:%3; font-size:12px;}
        QLabel[role=error], QPushButton[role=danger] {color:%7;}
        QLabel[role=success] {color:%8;}
        QPushButton {color:%2; background:%1; border:1px solid %4;
                     border-radius:6px; padding:7px 14px; min-height:18px;}
        QPushButton:hover {background:%5;}
        QPushButton[role=preset] {padding:6px 8px;}
        QPushButton[role=preset]:checked {background:%5; color:%6; border-color:%6; font-weight:600;}
        QPushButton[role=step] {padding:5px 0; font-size:16px;}
        QPushButton[role=primary] {background:#265fe2; border-color:#265fe2; color:white;}
        QPushButton[role=primary]:hover {background:#194ed1; border-color:#194ed1;}
        QPushButton:disabled, QPushButton[role=primary]:disabled {background:%5; border-color:%4; color:%3;}
        QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QListWidget, QPlainTextEdit {
            background:%1; color:%2; border:1px solid %4; border-radius:6px;
            padding:6px 8px; selection-background-color:#265fe2; selection-color:white;}
        QComboBox {padding-right:20px;}
        QComboBox::drop-down {border:none; width:21px;}
        QComboBox QAbstractItemView {background:%1; color:%2; selection-background-color:#265fe2;
                                     selection-color:white;}
        QPushButton:focus, QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus,
        QListWidget:focus, QPlainTextEdit:focus {border-color:%6;}
        QPlainTextEdit {padding:8px;}
        QLineEdit:disabled, QComboBox:disabled, QSpinBox:disabled {color:%3; background:%5;}
        QTabWidget::pane {border:0;}
        QTabBar::tab {color:%3; border-bottom:2px solid %4; padding:8px 15px;}
        QTabBar::tab:selected {border-bottom-color:%6; color:%6; font-weight:600;}
        QFrame[role=rule] {background:%4; border:none;}
    )").arg(dark ? "#20232b" : "#ffffff", dark ? "#f2f5fa" : "#192332",
            dark ? "#aebace" : "#5c697a", dark ? "#424957" : "#d9dfe7",
            dark ? "#2a303a" : "#eef1f6", dark ? "#94b9ff" : "#225bdc",
            dark ? "#ff938b" : "#b33932", dark ? "#65d2a4" : "#118157"));
}

QLabel *label(const QString &text, const char *role = "")
{
    auto *item = new QLabel;
    item->setTextFormat(Qt::PlainText);
    item->setProperty("role", role);
    item->setText(text);
    return item;
}

QPushButton *button(const QString &text, const char *role = "")
{
    auto *item = new QPushButton(text);
    item->setAutoDefault(false);
    item->setProperty("role", role);
    return item;
}

QLineEdit *field(const QString &name, const QString &hint = {})
{
    auto *item = new QLineEdit;
    item->setAccessibleName(name);
    item->setPlaceholderText(hint);
    return item;
}

QFrame *rule()
{
    auto *line = new QFrame;
    line->setProperty("role", "rule");
    line->setFixedHeight(1);
    return line;
}

class Dropdown final : public QComboBox {
protected:
    void paintEvent(QPaintEvent *event) override
    {
        QComboBox::paintEvent(event);
        QPainter painter(this);
        painter.setRenderHint(QPainter::Antialiasing);
        painter.setPen(QPen(palette().text(), 1.5, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
        painter.translate(width() - 13, height() / 2);
        painter.drawPolyline(QPolygonF{{-3.5, -1.5}, {0, 2}, {3.5, -1.5}});
    }
};

// Preserve the native checkbox's keyboard and accessibility behavior.
class Switch final : public QCheckBox {
public:
    explicit Switch(const QString &name, bool enabled)
    {
        setAccessibleName(name);
        setFixedSize(42, 28);
        setCursor(Qt::PointingHandCursor);
        setChecked(enabled);
    }

protected:
    bool hitButton(const QPoint &pos) const override { return rect().contains(pos); }

    void paintEvent(QPaintEvent *) override
    {
        QPainter p(this);
        p.setRenderHint(QPainter::Antialiasing);
        p.setOpacity(isEnabled() ? 1.0 : 0.45);
        if (hasFocus()) {
            p.setPen(QPen(palette().highlight(), 1.5));
            p.drawRoundedRect(QRectF(1, 1, 40, 26), 13, 13);
        }
        p.setPen(Qt::NoPen);
        p.setBrush(isChecked() ? QColor("#265fe2") : QColor("#8390a3"));
        p.drawRoundedRect(QRectF(4, 4, 34, 20), 10, 10);
        p.setBrush(Qt::white);
        p.drawEllipse(QRectF(isChecked() ? 21 : 7, 7, 14, 14));
    }
};

void warning(QWidget *parent, const QString &text)
{
    QMessageBox box(QMessageBox::Warning, "风铃邮件", {}, QMessageBox::Ok, parent);
    box.setTextFormat(Qt::PlainText);
    box.setText(text);
    box.button(QMessageBox::Ok)->setText("知道了");
    box.exec();
}

class Editor final : public QDialog {
    Client *client;
    const QJsonObject initial;
    const bool editing;
    bool busy = false;
    QLineEdit *email = field("邮箱地址", "name@example.com");
    QLineEdit *name = field("发件人姓名", "选填");
    QComboBox *protocol = new Dropdown;
    QSpinBox *interval = new QSpinBox;
    QLabel *info = label({}, "note");
    Switch *same = new Switch("使用收信密码", false);
    QWidget *formBody = new QWidget;
    QPushButton *test = button("测试连接");
    QLabel *testStatus = label({}, "note");
    QPushButton *cancel = button("取消");
    QPushButton *save = button("保存", "primary");
    Client::Cancel cancelCheck;

    struct Server {
        QLineEdit *host = field("服务器");
        QSpinBox *port = new QSpinBox;
        QComboBox *security = new Dropdown;
        QLineEdit *user = field("用户名", "默认同邮箱地址");
        QLineEdit *pass = field("密码");
    } incoming, outgoing;

    void addServer(QVBoxLayout *outer, Server &s, bool smtp)
    {
        const QString title = smtp ? "发信" : "收信";
        auto *head = new QHBoxLayout;
        head->addWidget(label(smtp ? "发信服务器 · SMTP" : "收信服务器", "heading"));
        head->addStretch();
        if (smtp) {
            head->addWidget(label("使用收信密码"));
            head->addWidget(same);
        } else {
            head->addWidget(protocol);
        }
        outer->addLayout(head);

        s.host->setAccessibleName(title + "服务器");
        s.port->setAccessibleName(title + "端口");
        s.security->setAccessibleName(title + "加密方式");
        s.pass->setAccessibleName(title + "密码");
        s.user->setAccessibleName(title + "用户名");
        s.host->setText(initial[smtp ? "smtpHost" : "host"].toString());
        s.host->setPlaceholderText(smtp ? "smtp.example.com" : "imap.example.com");
        s.port->setButtonSymbols(QAbstractSpinBox::NoButtons);
        s.port->setRange(1, 65535);
        s.port->setValue(initial[smtp ? "smtpPort" : "port"].toInt(smtp ? 465 : 993));
        s.security->addItem("SSL / TLS", "tls");
        s.security->addItem("STARTTLS", "starttls");
        s.security->setCurrentIndex(initial[smtp ? "smtpSecurity" : "security"] == "starttls" ? 1 : 0);
        s.user->setText(initial[smtp ? "smtpUsername" : "username"].toString());
        s.pass->setEchoMode(QLineEdit::Password);
        s.pass->setPlaceholderText(editing ? "留空保留原密码" : "密码或应用授权码");
        if (!smtp && editing) {
            s.host->setEnabled(false);
            s.user->setEnabled(false);
        }
        auto *form = new QGridLayout;
        form->setColumnStretch(1, 1);
        form->addWidget(label("服务器"), 0, 0);
        form->addWidget(s.host, 0, 1);
        form->addWidget(s.security, 0, 2);
        form->addWidget(label("端口"), 0, 3);
        form->addWidget(s.port, 0, 4);
        form->addWidget(label("用户名"), 1, 0);
        form->addWidget(s.user, 1, 1);
        form->addWidget(s.pass, 1, 2, 1, 3);
        outer->addLayout(form);
        connect(s.security, &QComboBox::currentIndexChanged, this, [this, smtp] {
            if (smtp) outgoing.port->setValue(outgoing.security->currentIndex() ? 587 : 465);
            else updateProtocol(true);
        });
    }

    void updateProtocol(bool updatePort)
    {
        const bool pop = protocol->currentIndex() == 1;
        const bool start = incoming.security->currentIndex() == 1;
        incoming.host->setPlaceholderText(pop ? "pop.example.com" : "imap.example.com");
        if (updatePort)
            incoming.port->setValue(pop ? (start ? 110 : 995) : (start ? 143 : 993));
        info->setText(pop ? "POP3 保留服务器上的邮件，已读和星标仅保存在本机。"
                          : "IMAP 优先实时收信，已读和星标会与服务器同步。");
    }

    void showCheckResult(const QString &error, const QString &timing)
    {
        QDialog result(this);
        styleDialog(&result, "测试连接");
        auto *layout = new QVBoxLayout(&result);
        layout->setContentsMargins(22, 18, 22, 18);
        layout->setSpacing(12);
        auto *summary = error.isEmpty() ? label("收信和发信服务器均已成功连接。", "success")
                                        : label(error, "error");
        summary->setWordWrap(true);
        layout->addWidget(summary);
        if (!timing.isEmpty()) {
            layout->addWidget(rule());
            auto *details = label(timing);
            details->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
            details->setWordWrap(true);
            layout->addWidget(details);
        }
        auto *ok = button("知道了", "primary");
        ok->setDefault(true);
        connect(ok, &QPushButton::clicked, &result, &QDialog::accept);
        layout->addWidget(ok, 0, Qt::AlignRight);
        result.resize(qMin(width(), 560), result.sizeHint().height());
        result.exec();
    }

    void submit(bool check)
    {
        if (busy) return;
        const auto fail = [this](QWidget *widget, const QString &text) {
            warning(this, text);
            widget->setFocus();
        };
        const auto address = email->text().trimmed();
        static const QRegularExpression addressPattern(R"(^[^\s<>,;@]+@[^\s<>,;@]+$)");
        if (!addressPattern.match(address).hasMatch())
            return fail(email, "请填写完整的邮箱地址。");
        for (Server *s : {&incoming, &outgoing}) {
            const auto hostname = s->host->text().trimmed();
            if (hostname.isEmpty() || hostname.contains('/') || hostname.contains('@')
                || hostname.contains(' '))
                return fail(s->host, "请填写服务器主机名，不需要协议或端口。");
        }
        const bool changedHost = editing
            && initial["smtpHost"].toString() != outgoing.host->text().trimmed();
        if (incoming.pass->text().isEmpty() && (!editing || (changedHost && same->isChecked())))
            return fail(incoming.pass, changedHost ? "发信服务器已更改，请重新输入共用密码。"
                                                  : "请填写收信密码或应用授权码。");
        if (!same->isChecked() && outgoing.pass->text().isEmpty()
            && (!editing || changedHost || initial["samePassword"].toBool(true)))
            return fail(outgoing.pass, "请填写独立的发信密码或应用授权码。");

        auto user = [&address](const Server &s) {
            const auto value = s.user->text().trimmed();
            return value.isEmpty() ? address : value;
        };
        QJsonObject account {
            {"id",initial["id"].toString()}, {"email",address}, {"name",name->text().trimmed()},
            {"protocol",protocol->currentData().toString()}, {"interval",interval->value() * 60},
            {"host",incoming.host->text().trimmed()}, {"port",incoming.port->value()},
            {"security",incoming.security->currentData().toString()}, {"username",user(incoming)},
            {"smtpHost",outgoing.host->text().trimmed()}, {"smtpPort",outgoing.port->value()},
            {"smtpSecurity",outgoing.security->currentData().toString()}, {"smtpUsername",user(outgoing)},
            {"samePassword",same->isChecked()}
        };
        if (!incoming.pass->text().isEmpty()) account["password"] = incoming.pass->text();
        if (!same->isChecked() && !outgoing.pass->text().isEmpty())
            account["smtpPassword"] = outgoing.pass->text();

        busy = true;
        formBody->setEnabled(false);
        test->setEnabled(false);
        save->setEnabled(false);
        cancel->setEnabled(check);
        if (check) {
            cancel->setText("取消测试");
            testStatus->setText("正在测试收信和发信…");
        } else save->setText("正在保存…");
        cancelCheck = client->request(check ? "accountCheck" : "accountSave", account, this, [this,check](QJsonObject r) {
            busy = false;
            cancelCheck = {};
            formBody->setEnabled(true);
            test->setEnabled(true);
            save->setEnabled(true);
            cancel->setEnabled(true);
            cancel->setText("取消");
            save->setText("保存");
            testStatus->clear();
            if (r["cancelled"].toBool()) {
                test->setFocus();
                return;
            }
            const auto error = r["error"].toString();
            if (check) {
                showCheckResult(error, r["timing"].toString());
            } else if (!error.isEmpty()) {
                warning(this, error);
            } else {
                client->reconfigure();
                accept();
            }
        }, [this](const QString &text){ testStatus->setText(text); });
    }

public:
    Editor(Client *client, QWidget *parent, const QJsonObject &account = {})
        : QDialog(parent), client(client), initial(account), editing(!account["id"].toString().isEmpty())
    {
        styleDialog(this, editing ? "编辑邮箱" : "添加邮箱");
        auto *layout = new QVBoxLayout(this);
        layout->setContentsMargins(22, 18, 22, 18);
        layout->setSpacing(12);
        layout->addWidget(formBody);
        auto *outer = new QVBoxLayout(formBody);
        outer->setContentsMargins(0, 0, 0, 0);
        outer->setSpacing(12);
        auto *fields = new QFormLayout;
        fields->setFieldGrowthPolicy(QFormLayout::AllNonFixedFieldsGrow);
        email->setText(account["email"].toString());
        email->setEnabled(!editing);
        name->setText(account["name"].toString());
        fields->addRow("邮箱地址", email);
        fields->addRow("发件人姓名", name);
        outer->addLayout(fields);
        if (editing) outer->addWidget(label("若要更换邮箱、收信服务器、协议或收信用户名，请添加新账户。", "note"));
        outer->addWidget(rule());
        protocol->setAccessibleName("收信协议");
        protocol->addItem("IMAP", "imap");
        protocol->addItem("POP3", "pop3");
        protocol->setCurrentIndex(account["protocol"] == "pop3" ? 1 : 0);
        protocol->setEnabled(!editing);
        addServer(outer, incoming, false);
        interval->setAccessibleName("收信检查间隔");
        interval->setButtonSymbols(QAbstractSpinBox::NoButtons);
        interval->setRange(1, 60);
        interval->setSuffix(" 分钟");
        interval->setValue(account["interval"].toInt(300)/60);
        auto *poll = new QHBoxLayout;
        poll->addWidget(label("检查间隔"));
        poll->addWidget(interval);
        info->setWordWrap(true);
        poll->addWidget(info, 1);
        outer->addLayout(poll);
        updateProtocol(false);
        connect(protocol, &QComboBox::currentIndexChanged, this, [this] { updateProtocol(true); });
        outer->addWidget(rule());
        addServer(outer, outgoing, true);
        connect(same, &QCheckBox::toggled, this, [this](bool shared) {
            outgoing.pass->setDisabled(shared);
            outgoing.pass->setPlaceholderText(shared ? "同收信密码"
                : (editing && !initial["samePassword"].toBool(true) ? "留空保留原密码" : "发信密码或授权码"));
        });
        same->setChecked(account["samePassword"].toBool(true));
        outer->addWidget(label("密码保存在系统密钥环中。部分邮箱需先启用收发服务并生成应用授权码。", "note"));
        auto *actions = new QHBoxLayout;
        actions->addWidget(test);
        actions->addWidget(testStatus, 1);
        actions->addWidget(cancel);
        actions->addWidget(save);
        layout->addLayout(actions);
        connect(cancel, &QPushButton::clicked, this, &QDialog::reject);
        connect(test, &QPushButton::clicked, this, [this] { submit(true); });
        connect(save, &QPushButton::clicked, this, [this] { submit(false); });
        resize(610, sizeHint().height());
    }

    void reject() override
    {
        if (!busy) QDialog::reject();
        else if (auto stop = cancelCheck) stop();
    }
};

class Settings final : public QDialog {
    Client *client;
    QJsonObject saved;
    QTabWidget *tabs = new QTabWidget;
    Switch *autostart = new Switch("登录系统时自动启动", false);
    Switch *notify = new Switch("新邮件提醒", true);
    QComboBox *closeAction = new Dropdown;
    QComboBox *privacy = new Dropdown;
    QListWidget *accounts = new QListWidget;
    QPushButton *merge = button("合并旧标记");
    QPushButton *edit = button("编辑");
    QPushButton *remove = button("移除", "danger");
    QPushButton *done = button("完成", "primary");
    QPushButton *test = button("测试通知");
    QLabel *empty = label("还没有邮箱。添加后即可开始收信。", "note");
    QLabel *status = label("", "note");
    bool busy = false;

    void showAccount()
    {
        auto *item = accounts->currentItem();
        edit->setEnabled(item);
        remove->setEnabled(item);
        const auto obj = item ? item->data(Qt::UserRole).toJsonObject() : QJsonObject{};
        merge->setVisible(obj["protocol"] == "imap" && obj["legacyFlags"].toInt() > 0);
        status->setText(obj["status"].toString());
    }

    void load(bool first)
    {
        tabs->setEnabled(false);
        done->setEnabled(false);
        test->setEnabled(false);
        client->request("state", {}, this, [this, first](QJsonObject r) {
            if (const auto error = r["error"].toString(); !error.isEmpty()) {
                warning(this, error);
                reject();
                return;
            }
            tabs->setEnabled(true);
            done->setEnabled(true);
            test->setEnabled(true);
            if (first) {
                saved = r["settings"].toObject();
                autostart->setChecked(saved["autostart"].toBool(true));
                notify->setChecked(saved["notify"].toBool(true));
                closeAction->setCurrentIndex(saved["closeToTray"].toBool(true) ? 0 : 1);
                privacy->setCurrentIndex(saved["private"].toBool() ? 1 : 0);
            }
            const int current = qMax(0, accounts->currentRow());
            accounts->clear();
            const auto list = r["accounts"].toArray();
            for (const auto &v : list) {
                const auto a = v.toObject();
                const auto title = a["email"].toString() + "    ·    " + a["protocol"].toString().toUpper();
                auto *item = new QListWidgetItem(title, accounts);
                item->setSizeHint(QSize(0, 38));
                item->setData(Qt::UserRole, a);
                item->setToolTip(title.toHtmlEscaped());
            }
            empty->setVisible(list.isEmpty());
            accounts->setVisible(!list.isEmpty());
            accounts->setCurrentRow(qMin(current, accounts->count() - 1));
            showAccount();
        });
    }

    void editAccount(bool create)
    {
        if (!create && !accounts->currentItem()) return;
        Editor editor(client, this, create ? QJsonObject{} : accounts->currentItem()->data(Qt::UserRole).toJsonObject());
        if (editor.exec() == QDialog::Accepted) load(false);
    }

    void mergeFlags()
    {
        if (busy || !accounts->currentItem()) return;
        const auto a = accounts->currentItem()->data(Qt::UserRole).toJsonObject();
        const int count = a["legacyFlags"].toInt();
        if (a["protocol"] != "imap" || !count) return;
        QMessageBox confirm(QMessageBox::Question, "合并旧标记", {}, QMessageBox::NoButton, this);
        confirm.setTextFormat(Qt::PlainText);
        confirm.setText(QString("将 %1 的旧版标记同步到 IMAP 服务器？").arg(a["email"].toString()));
        confirm.setInformativeText(QString("本机还有 %1 个旧版标记。只会把相应邮件标为已读或添加星标，"
                                           "不会清除服务器已有的标记。其他设备也会看到这些更改。").arg(count));
        auto *yes = confirm.addButton("合并到服务器", QMessageBox::AcceptRole);
        auto *no = confirm.addButton("取消", QMessageBox::RejectRole);
        confirm.setDefaultButton(no);
        confirm.exec();
        if (confirm.clickedButton() != yes) return;
        busy = true;
        setEnabled(false);
        client->request("mergeLegacy", {{"accountId",a["id"]}}, this, [this](QJsonObject r) {
            busy = false;
            setEnabled(true);
            if (const auto error = r["error"].toString(); !error.isEmpty()) return warning(this, error);
            const auto count = r["changed"].toInt();
            load(false);
            QMessageBox::information(this, "合并旧标记", count ?
                QString("已将 %1 个标记加入后台同步队列。").arg(count) : QStringLiteral("旧标记已与服务器一致。"));
        });
    }

    void removeAccount()
    {
        if (!accounts->currentItem()) return;
        const auto a = accounts->currentItem()->data(Qt::UserRole).toJsonObject();
        QMessageBox confirm(QMessageBox::Warning, "移除邮箱", {}, QMessageBox::NoButton, this);
        confirm.setTextFormat(Qt::PlainText);
        confirm.setText("移除 " + a["email"].toString() + "？");
        confirm.setInformativeText("这会删除本机的邮件缓存、待同步标记、草稿、已发送副本和保存的密码。不会删除服务器上的邮件。请先备份需要保留的本地邮件。");
        auto *yes = confirm.addButton("移除邮箱", QMessageBox::DestructiveRole);
        auto *no = confirm.addButton("取消", QMessageBox::RejectRole);
        confirm.setDefaultButton(no);
        confirm.exec();
        if (confirm.clickedButton() != yes) return;
        busy = true;
        setEnabled(false);
        client->request("accountDelete", {{"id",a["id"]}}, this, [this](QJsonObject r) {
            busy = false;
            setEnabled(true);
            if (const auto error = r["error"].toString(); !error.isEmpty()) warning(this, error);
            client->reconfigure();
            load(false);
        });
    }

    void save()
    {
        if (busy) return;
        // The tray can pause notifications while this window stays open.
        // Leave unrelated settings and the actual systemd state untouched.
        QJsonObject next;
        const auto update = [&](const QString &key, bool value) {
            if (saved[key].toBool() != value) next[key] = value;
        };
        update("autostart", autostart->isChecked());
        update("notify", notify->isChecked());
        update("closeToTray", closeAction->currentIndex() == 0);
        update("private", privacy->currentIndex() == 1);
        if (next.isEmpty()) return accept();
        busy = true;
        setEnabled(false);
        client->request("settingsSave", next, this, [this](QJsonObject r) {
            busy = false;
            setEnabled(true);
            if (const auto error = r["error"].toString(); !error.isEmpty()) return warning(this, error);
            client->changed();
            accept();
        });
    }

public:
    Settings(Client *client, QWidget *parent) : QDialog(parent), client(client)
    {
        styleDialog(this, "风铃邮件设置");
        auto *layout = new QVBoxLayout(this);
        layout->setContentsMargins(21, 14, 21, 20);
        layout->setSpacing(15);
        layout->addWidget(tabs, 1);
        auto *general = new QWidget;
        auto *mailboxes = new QWidget;
        tabs->addTab(general, "后台与提醒");
        tabs->addTab(mailboxes, "邮箱账户");
        auto *form = new QVBoxLayout(general);
        form->setContentsMargins(2, 16, 2, 0);
        form->setSpacing(12);
        auto row = [form](const QString &name, QWidget *control, const QString &description = {}) {
            auto *line = new QHBoxLayout;
            auto *texts = new QVBoxLayout;
            texts->setSpacing(2);
            auto *title = label(name);
            title->setBuddy(control);
            texts->addWidget(title);
            if (!description.isEmpty()) texts->addWidget(label(description, "note"));
            line->addLayout(texts, 1);
            line->addWidget(control);
            form->addLayout(line);
            form->addWidget(rule());
        };
        const bool running = client->serviceRunning();
        row("后台收信服务", running ? label("●  运行中", "success") : label("未启动", "error"));
        row("登录系统时自动启动", autostart, "仅启动后台服务，不打开主窗口");
        closeAction->addItems({"收起到系统托盘", "退出并停止收信"});
        row("关闭窗口时", closeAction);
        row("新邮件提醒", notify, "使用系统通知，短时间多封合并提醒");
        privacy->addItems({"发件人和主题", "仅显示数量"});
        row("通知内容", privacy);
        connect(notify, &QCheckBox::toggled, privacy, &QWidget::setEnabled);
        form->addWidget(label("锁屏时隐藏邮件详情。", "note"));
        form->addStretch();
        auto *accountPage = new QVBoxLayout(mailboxes);
        accountPage->setContentsMargins(2, 16, 2, 0);
        accounts->setAccessibleName("已添加的邮箱");
        accountPage->addWidget(empty, 1, Qt::AlignCenter);
        accountPage->addWidget(accounts, 1);
        status->setWordWrap(true);
        accountPage->addWidget(status);
        auto *accountButtons = new QHBoxLayout;
        auto *add = button("添加邮箱");
        accountButtons->addWidget(add);
        accountButtons->addStretch();
        merge->hide();
        merge->setToolTip("将旧版本保存在本机的已读和星标合并到 IMAP 服务器");
        accountButtons->addWidget(merge);
        accountButtons->addWidget(edit);
        accountButtons->addWidget(remove);
        accountPage->addLayout(accountButtons);
        auto *actions = new QHBoxLayout;
        auto *version = label(QString("版本 %1").arg(QCoreApplication::applicationVersion()), "note");
        version->setObjectName("settingsVersion");
        version->setTextInteractionFlags(Qt::TextSelectableByMouse);
        actions->addWidget(version);
        actions->addStretch();
        actions->addWidget(test);
        actions->addWidget(done);
        layout->addLayout(actions);
        connect(tabs, &QTabWidget::currentChanged, this, [this](int i) { test->setVisible(i == 0); });
        connect(test, &QPushButton::clicked, this, [client] { client->testNotification(); });
        connect(done, &QPushButton::clicked, this, &Settings::save);
        connect(add, &QPushButton::clicked, this, [this] { editAccount(true); });
        connect(edit, &QPushButton::clicked, this, [this] { editAccount(false); });
        connect(merge, &QPushButton::clicked, this, &Settings::mergeFlags);
        connect(remove, &QPushButton::clicked, this, &Settings::removeAccount);
        connect(accounts, &QListWidget::currentRowChanged, this, &Settings::showAccount);
        connect(accounts, &QListWidget::itemDoubleClicked, this, [this] { editAccount(false); });
        resize(500, 482);
        load(true);
    }

    void reject() override { if (!busy) QDialog::reject(); }
};

class Composer final : public QDialog {
    Client *client;
    QComboBox *account = new Dropdown;
    QLineEdit *to = field("收件人", "多个地址用逗号分隔");
    QLineEdit *cc = field("抄送", "选填");
    QLineEdit *subject = field("主题");
    QPlainTextEdit *body = new QPlainTextEdit;
    QListWidget *files = new QListWidget;
    QPushButton *remove = button("移除所选");
    QPushButton *send = button("发送", "primary");
    QPushButton *save = button("存草稿");
    QLabel *status = label({}, "note");
    QLabel *quoteNote = label({}, "note");
    QString draftId, inReplyTo, requestedAccount;
    QJsonObject replyContext;
    bool busy = false;
    bool dirty = false;

    void loadAccounts()
    {
        setEnabled(false);
        client->request("state", {}, this, [this](QJsonObject r) {
            setEnabled(true);
            if (const auto error = r["error"].toString(); !error.isEmpty()) {
                warning(this, error);
                return QDialog::reject();
            }
            const auto list = r["accounts"].toArray();
            if (list.isEmpty()) {
                Editor editor(client, this);
                if (editor.exec() == QDialog::Accepted) return loadAccounts();
                return QDialog::reject();
            }
            for (const auto &v : list) {
                const auto a = v.toObject();
                const auto name = a["name"].toString();
                const auto address = a["email"].toString();
                account->addItem(name.isEmpty() ? address : name + "  <" + address + ">", a["id"].toString());
            }
            const int index = account->findData(requestedAccount);
            if (!requestedAccount.isEmpty() && index < 0) {
                warning(this, "找不到原邮箱，请关闭后重新选择账户。");
                return QDialog::reject();
            }
            account->setCurrentIndex(qMax(index, 0));
            connect(account, &QComboBox::activated, this, &Composer::changed);
            if (to->text().isEmpty()) to->setFocus();
            else body->setFocus();
        });
    }

    void changed()
    {
        dirty = true;
        status->setText("尚未保存");
    }

    static QString quotedBody(const QString &citation, QString text)
    {
        // Match the newline and space normalization of QTextDocument::toPlainText().
        text.replace("\r\n", "\n").replace('\r', '\n').replace(QChar(0x2028), '\n')
            .replace(QChar(0x2029), '\n').replace(QChar(0x00a0), ' ');
        return "\n\n" + QString(citation).replace(QChar(0x00a0), ' ') + "\n> " +
               text.replace("\n", "\n> ");
    }

    void loadReplyFormat()
    {
        const auto id = replyContext["sourceId"].toString();
        if (id.isEmpty() || replyContext["checked"].toBool()) return;
        quoteNote->setText("正在读取原邮件的引用格式，可以继续编辑。");
        client->request("replyFormat", {{"id", id}}, this, [this](const QJsonObject &result){
            if (!result["error"].toString().isEmpty()) {
                quoteNote->setText("原格式暂不可用，将按编辑器中的引用层级发送。");
                return;
            }
            replyContext["checked"] = true;
            replyContext["references"] = result["references"];
            const auto format = result["html"].toString();
            const auto text = result["text"].toString();
            const auto existing = body->toPlainText();
            const auto quoted = replyContext["quotedText"].toString();
            const auto position = existing.size() - quoted.size();
            const auto oldCursor = body->textCursor();
            if (format.isEmpty() || text.trimmed().isEmpty() || quoted.isEmpty() ||
                !existing.endsWith(quoted) || oldCursor.selectionEnd() > position || busy) {
                quoteNote->setText("引用将按编辑器中的文字和层级发送。");
                return;
            }
            const auto updated = quotedBody(replyContext["citation"].toString(), text);
            if (updated != quoted) {
                // Only replace the unedited suffix, leaving the reply, cursor
                // and selection exactly where the writer left them.
                const QSignalBlocker quiet(body);
                const auto anchor = oldCursor.anchor();
                const auto caret = oldCursor.position();
                QTextCursor edit(body->document());
                edit.setPosition(position);
                edit.movePosition(QTextCursor::End, QTextCursor::KeepAnchor);
                edit.insertText(updated);
                edit.setPosition(anchor);
                edit.setPosition(caret, QTextCursor::KeepAnchor);
                body->setTextCursor(edit);
            }
            replyContext["html"] = format;
            replyContext["quotedText"] = updated;
            quoteNote->setText("已保留原邮件的引用格式。编辑引用后将按当前文字发送。");
        });
    }

    void fileRow(const QString &path)
    {
        QFileInfo file(path);
        QString size = file.isFile() ? QLocale().formattedDataSize(file.size()) : QStringLiteral("文件不存在");
        auto *item = new QListWidgetItem(file.fileName() + "     " + size, files);
        item->setData(Qt::UserRole, file.absoluteFilePath());
        item->setToolTip(file.absoluteFilePath().toHtmlEscaped());
        files->setVisible(true);
        remove->setVisible(true);
    }

    void addFiles()
    {
        const auto paths = QFileDialog::getOpenFileNames(this, "添加附件");
        for (const auto &path : paths) {
            bool found = false;
            for (int i=0; i<files->count(); ++i)
                if (files->item(i)->data(Qt::UserRole).toString() == path) found = true;
            if (!found) {
                fileRow(path);
                changed();
            }
        }
    }

    void removeFiles()
    {
        const auto selected = files->selectedItems();
        if (selected.isEmpty()) return;
        qDeleteAll(selected);
        files->setVisible(files->count() > 0);
        remove->setVisible(files->count() > 0);
        changed();
    }

    // Always persist a draft before attempting SMTP. A failed send needs an
    // explicit retry and the draft stays on disk even if the UI closes.
    void persist(bool sending = false, bool closeOnSave = false)
    {
        if (busy || account->currentIndex() < 0) return;
        if (sending && to->text().trimmed().isEmpty()) {
            warning(this, "请填写收件人。");
            to->setFocus();
            return;
        }
        if (sending && subject->text().trimmed().isEmpty()) {
            QMessageBox confirm(QMessageBox::Question, "未填写主题", "是否直接发送无主题邮件？",
                                QMessageBox::NoButton, this);
            auto *yes = confirm.addButton("发送", QMessageBox::AcceptRole);
            confirm.setDefaultButton(confirm.addButton("返回编辑", QMessageBox::RejectRole));
            confirm.exec();
            if (confirm.clickedButton() != yes) return;
        }
        QJsonArray attachments;
        for (int i=0; i<files->count(); ++i) {
            const auto path = files->item(i)->data(Qt::UserRole).toString();
            const QFileInfo info(path);
            if (sending && (!info.isFile() || !info.isReadable()))
                return warning(this, "无法读取附件，请重新选择或移除文件。\n" + path);
            attachments.append(QJsonObject{{"name",info.fileName()}, {"path",path}, {"size",info.size()}});
        }
        const auto addresses = [](QLineEdit *input) {
            return input->text().trimmed().replace(QChar(0xff0c), ',').replace(QChar(0xff1b), ',');
        };
        QJsonObject mail{{"accountId",account->currentData().toString()}, {"id",draftId},
                         {"recipients",addresses(to)}, {"cc",addresses(cc)}, {"subject",subject->text()},
                         {"inReplyTo",inReplyTo}, {"body",body->toPlainText()}, {"attachments",attachments}};
        if (!replyContext.isEmpty()) mail["replyContext"] = replyContext;
        busy = true;
        setEnabled(false);
        status->setText("正在保存草稿…");
        client->request("draft", mail, this, [this,mail,sending,closeOnSave](QJsonObject r) mutable {
            const auto error = r["error"].toString();
            if (!error.isEmpty() || r["id"].toString().isEmpty()) {
                busy = false;
                setEnabled(true);
                status->setText("保存失败");
                return warning(this, "草稿未保存，请保留当前窗口。\n" + error);
            }
            dirty = false;
            draftId = r["id"].toString();
            if (!sending) {
                busy = false;
                setEnabled(true);
                status->setText("已保存至草稿箱");
                client->changed();
                if (closeOnSave) accept();
                return;
            }
            mail["id"] = draftId;
            status->setText("正在准备邮件…");
            client->request("send", mail, this, [this](QJsonObject response) {
                busy = false;
                setEnabled(true);
                client->changed();
                if (const auto error = response["error"].toString(); !error.isEmpty()) {
                    status->setText("草稿已保存");
                    warning(this, error);
                    return;
                }
                accept();
            }, [this](const QString &text){ status->setText(text); });
        });
    }

    void populate(const QJsonObject &src, const QString &mode)
    {
        requestedAccount = src["accountId"].toString();
        if (mode == "draft") {
            draftId = src["id"].toString();
            inReplyTo = src["inReplyTo"].toString();
            replyContext = src["replyContext"].toObject();
            subject->setText(src["subject"].toString());
            to->setText(src["recipients"].toString());
            cc->setText(src["cc"].toString());
            body->setPlainText(src["body"].toString());
            const auto attachments = src["attachments"].toArray();
            for (const auto &a : attachments) {
                const auto path = a.toObject()["path"].toString();
                if (!path.isEmpty()) fileRow(path);
            }
            status->setText("本地草稿");
        } else if (mode == "reply" || mode == "forward") {
            const bool reply = mode == "reply";
            if (reply) {
                to->setText(src["folder"] == "sent" ? src["recipients"].toString() : src["senderEmail"].toString());
                inReplyTo = src["messageId"].toString();
            }
            auto title = src["subject"].toString();
            const QString prefix = reply ? "Re:" : "Fwd:";
            if (!title.startsWith(prefix, Qt::CaseInsensitive)) title.prepend(prefix + " ");
            subject->setText(title);
            const auto date = QDateTime::fromSecsSinceEpoch(src["timestamp"].toInteger()).toString("yyyy-MM-dd HH:mm");
            const auto author = src["sender"].toString() + " <" + src["senderEmail"].toString() + ">";
            const auto text = src["body"].toString();
            if (reply) {
                const auto citation = "在 " + date + "，" + author + " 写道：";
                auto parts = separateReply(text);
                if (!parts.history.isEmpty()) {
                    if (!parts.reply.isEmpty()) parts.reply += "\n\n";
                    auto history = parts.history.split('\n');
                    for (auto &line : history)
                        if (!line.trimmed().isEmpty() && !line.trimmed().startsWith(u'>')) line.prepend("> ");
                    parts.reply += history.join('\n');
                }
                const auto quoted = quotedBody(citation, parts.reply);
                replyContext = {{"sourceId",src["id"]}, {"citation",citation}, {"quotedText",quoted}};
                body->setPlainText(quoted);
            } else {
                body->setPlainText("\n\n---------- 转发邮件 ----------\n发件人　" + author +
                                   "\n时间　" + date + "\n主题　" + src["subject"].toString()
                                   + "\n收件人　" + src["recipients"].toString() + "\n\n" + text);
            }
            body->moveCursor(QTextCursor::Start);
        }
    }

public:
    Composer(Client *client, QWidget *parent, const QJsonObject &src, const QString &mode)
        : QDialog(parent), client(client)
    {
        styleDialog(this, mode == "reply" ? "回复邮件" : mode == "forward" ? "转发邮件"
                            : mode == "draft" ? "编辑草稿" : "写邮件");
        auto *layout = new QVBoxLayout(this);
        layout->setContentsMargins(22, 20, 22, 20);
        layout->setSpacing(12);
        auto *form = new QFormLayout;
        form->setFieldGrowthPolicy(QFormLayout::AllNonFixedFieldsGrow);
        account->setAccessibleName("发件人");
        account->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
        form->addRow("发件人", account);
        form->addRow("收件人", to);
        form->addRow("抄送", cc);
        form->addRow("主题", subject);
        layout->addLayout(form);
        body->setPlaceholderText("撰写邮件正文…");
        body->setAccessibleName("邮件正文");
        layout->addWidget(body, 1);
        quoteNote->setWordWrap(true);
        layout->addWidget(quoteNote);
        files->setAccessibleName("附件列表");
        files->setSelectionMode(QAbstractItemView::ExtendedSelection);
        files->setMaximumHeight(84);
        files->hide();
        remove->hide();
        layout->addWidget(files);
        if (mode == "forward" && !src["attachments"].toArray().isEmpty())
            layout->addWidget(label("仅转发正文。如需原附件，请先保存到本地，再手动添加。", "note"));
        auto *actions = new QHBoxLayout;
        auto *add = button("添加附件");
        add->setToolTip("附件合计上限 20 MiB。草稿仅记录附件路径，发送前请勿移动文件。");
        send->setToolTip("发送邮件 (Ctrl+Enter)");
        save->setToolTip("保存草稿 (Ctrl+S)");
        actions->addWidget(send);
        actions->addWidget(save);
        actions->addWidget(add);
        actions->addWidget(remove);
        actions->addStretch();
        actions->addWidget(status);
        layout->addLayout(actions);
        populate(src, mode);
        quoteNote->setVisible(!replyContext.isEmpty());
        quoteNote->setText(replyContext["html"].toString().isEmpty() ? "引用将按编辑器中的文字和层级发送。" :
                                                  "已保留原邮件的引用格式。编辑引用后将按当前文字发送。");
        for (auto *f : {to, cc, subject}) connect(f, &QLineEdit::textEdited, this, &Composer::changed);
        connect(body, &QPlainTextEdit::textChanged, this, &Composer::changed);
        connect(add, &QPushButton::clicked, this, &Composer::addFiles);
        connect(remove, &QPushButton::clicked, this, &Composer::removeFiles);
        connect(send, &QPushButton::clicked, this, [this] { persist(true); });
        connect(save, &QPushButton::clicked, this, [this] { persist(); });
        new QShortcut(QKeySequence::Save, this, [this] { persist(); });
        new QShortcut(QKeySequence(Qt::CTRL | Qt::Key_Return), this, [this] { persist(true); });
        new QShortcut(QKeySequence(Qt::CTRL | Qt::Key_Enter), this, [this] { persist(true); });
        resize(710, 560);
        QTimer::singleShot(0, this, &Composer::loadAccounts);
        QTimer::singleShot(0, this, &Composer::loadReplyFormat);
    }

    void reject() override
    {
        if (busy) return;
        if (!dirty) return QDialog::reject();
        QMessageBox confirm(QMessageBox::Question, "保存草稿", "关闭前保存本次修改吗？",
                            QMessageBox::NoButton, this);
        auto *yes = confirm.addButton("保存草稿", QMessageBox::AcceptRole);
        auto *discard = confirm.addButton("放弃本次修改", QMessageBox::DestructiveRole);
        confirm.addButton("继续编辑", QMessageBox::RejectRole);
        confirm.setDefaultButton(yes);
        confirm.exec();
        if (confirm.clickedButton() == yes) persist(false, true);
        else if (confirm.clickedButton() == discard) QDialog::reject();
    }
};
} // namespace

void openSettings(Client *client, QWidget *parent, bool addAccount)
{
    if (addAccount) Editor(client, parent).exec();
    else Settings(client, parent).exec();
}

void openComposer(Client *client, QWidget *parent, const QJsonObject &source, const QString &mode)
{
    Composer(client, parent, source, mode).exec();
}

namespace {
// Large click targets alongside an editable value with native keyboard support.
template<typename SpinBox>
QWidget *stepper(SpinBox *box, const QString &title, const QString &name, const QString &suffix)
{
    auto *row = new QWidget;
    auto *steps = new QHBoxLayout(row);
    steps->setContentsMargins(0, 0, 0, 0);
    steps->setSpacing(5);
    auto *less = button("−", "step");
    auto *more = button("+", "step");
    for (auto *b : {less, more}) {
        b->setFixedWidth(32);
        b->setAutoRepeat(true);
    }
    less->setAccessibleName("减小" + title);
    more->setAccessibleName("增大" + title);
    box->setObjectName(name);
    box->setAccessibleName(title);
    box->setSuffix(suffix);
    box->setButtonSymbols(QAbstractSpinBox::NoButtons);
    box->setAlignment(Qt::AlignCenter);
    box->setKeyboardTracking(false);
    steps->addWidget(less);
    steps->addWidget(box, 1);
    steps->addWidget(more);
    QObject::connect(less, &QPushButton::clicked, box, &QAbstractSpinBox::stepDown);
    QObject::connect(more, &QPushButton::clicked, box, &QAbstractSpinBox::stepUp);
    const auto updateButtons = [box, less, more]{
        less->setEnabled(box->value() > box->minimum());
        more->setEnabled(box->value() < box->maximum());
    };
    QObject::connect(box, &SpinBox::valueChanged, row, updateButtons);
    updateButtons();
    return row;
}

class Preview final : public QAbstractScrollArea {
    QImage paper;
    int displayHeight = 0;
    bool wide = false;

    void positionPaper()
    {
        if (paper.isNull()) return;
        const QSize available = viewport()->size() - QSize(36, 36);
        displayHeight = wide ? paper.size().scaled(available.width(), 10000, Qt::KeepAspectRatio).height()
                             : paper.size().scaled(available, Qt::KeepAspectRatio).height();
        verticalScrollBar()->setRange(0, qMax(0, displayHeight - available.height()));
        verticalScrollBar()->setPageStep(viewport()->height());
        viewport()->update();
    }

    void resizeEvent(QResizeEvent *) override { positionPaper(); }
    void mouseDoubleClickEvent(QMouseEvent *) override { zoom->click(); }
    void paintEvent(QPaintEvent *) override
    {
        QPainter p(viewport());
        const bool dark = palette().window().color().lightness() < 128;
        p.fillRect(viewport()->rect(), dark ? QColor("#161a22") : QColor("#e8edf4"));
        if (paper.isNull()) return;
        const int width = qRound(displayHeight * double(paper.width()) / paper.height());
        const QRect page((viewport()->width() - width) / 2,
                         qMax(18, (viewport()->height() - displayHeight) / 2) - verticalScrollBar()->value(),
                         width, displayHeight);
        for (int r = 5; r > 0; --r)
            p.fillRect(page.adjusted(-r, 1, r, r + 2), QColor(25, 43, 78, 7));
        p.setRenderHint(QPainter::SmoothPixmapTransform);
        p.drawImage(page, paper);
    }

public:
    QPushButton *zoom = button("适合宽度");
    Preview()
    {
        setMinimumSize(280, 250);
        setFrameShape(QFrame::NoFrame);
        setAccessibleName("邮件打印预览");
        zoom->setToolTip("双击预览可切换缩放方式");
        connect(zoom, &QPushButton::clicked, this, [this]{
            wide = !wide;
            zoom->setText(wide ? "适合整页" : "适合宽度");
            positionPaper();
        });
    }

    void showPage(const MailPrintDocument &doc, int page)
    {
        paper = QImage();
        if (doc.pageCount()) {
            paper = QImage(doc.size(), QImage::Format_RGB32);
            QPainter p(&paper);
            doc.paintPage(p, page, paper.rect());
        }
        verticalScrollBar()->setValue(0);
        positionPaper();
        viewport()->update();
    }
};
} // namespace

bool printMailPdf(QWidget *parent, const QJsonObject &message)
{
    QDialog dialog(parent);
    dialog.setObjectName("mailPrintDialog");
    styleDialog(&dialog, "打印邮件 — 风铃邮件");
    auto *layout = new QGridLayout(&dialog);
    layout->setContentsMargins(0, 0, 0, 0);
    layout->setSpacing(0);
    auto *preview = new Preview;
    layout->addWidget(preview, 0, 0);
    layout->setColumnStretch(0, 1);
    layout->setRowStretch(0, 1);

    auto *controls = new QHBoxLayout;
    controls->setContentsMargins(12, 10, 12, 10);
    controls->setSpacing(10);
    auto *prev = button("上一页");
    auto *next = button("下一页");
    auto *pageNumber = label({});
    pageNumber->setObjectName("printPageNumber");
    controls->addStretch();
    controls->addWidget(prev);
    controls->addWidget(pageNumber);
    controls->addWidget(next);
    controls->addStretch();
    controls->addWidget(preview->zoom);
    layout->addLayout(controls, 1, 0);

    // Short screens can scroll the settings without losing the save button.
    auto *settings = new QScrollArea;
    settings->setWidgetResizable(true);
    settings->setFrameShape(QFrame::NoFrame);
    settings->viewport()->setAutoFillBackground(false);
    auto *panel = new QWidget;
    settings->setWidget(panel);
    panel->setAutoFillBackground(false);
    layout->addWidget(settings, 0, 1);
    auto *side = new QVBoxLayout(panel);
    side->setContentsMargins(20, 20, 20, 12);
    side->setSpacing(10);
    side->addWidget(label("打印为 PDF", "heading"));
    const auto mode = message["printMode"].toString();
    side->addWidget(label(mode == "file" ? "本地 EML 文件" :
                          mode == "textOnly" ? "纯文本副本 · 不含附件" :
                          mode == "reconstructed" ? "从本地邮件重建的 EML" : "服务器原始 EML", "note"));
    side->addSpacing(5);
    side->addWidget(rule());
    auto *format = new QGridLayout;
    format->setColumnStretch(1, 1);
    format->setHorizontalSpacing(14);
    side->addLayout(format);
    const auto addChoice = [&](int row, const QString &title, const QStringList &values) {
        auto *box = new Dropdown;
        box->setAccessibleName(title);
        box->addItems(values);
        format->addWidget(label(title), row, 0);
        format->addWidget(box, row, 1);
        return box;
    };
    auto *paper = addChoice(0, "纸张", {"A4   210 × 297 mm", "A5   148 × 210 mm", "Letter   8.5 × 11 in"});
    auto *direction = addChoice(1, "方向", {"纵向", "横向"});
    auto *points = addChoice(2, "正文字号", {"小     10 pt", "标准     11 pt", "大     13 pt", "特大     15 pt"});
    points->setCurrentIndex(1);
    side->addSpacing(3);
    side->addWidget(rule());
    auto *density = new QHBoxLayout;
    density->addWidget(label("排版间距"));
    density->addStretch();
    auto *custom = label("自定义", "note");
    density->addWidget(custom);
    side->addLayout(density);
    const MailPrintOptions defaults;
    struct Preset {
        QPushButton *choice;
        qreal line;
        int gap, margin;
        bool compress;
    };
    auto *choices = new QHBoxLayout;
    auto presetButton = [&](const QString &text, const QString &name) {
        auto *choice = button(text, "preset");
        choice->setObjectName(name);
        choice->setCheckable(true);
        choices->addWidget(choice, 1);
        return choice;
    };
    const Preset presets[] = {
        {presetButton("紧凑", "printCompact"), 1.0, 0, 10, true},
        {presetButton("标准", "printStandard"), defaults.lineSpacing, defaults.paragraphSpacing,
                                                defaults.marginMm, defaults.compactBlankLines},
        {presetButton("宽松", "printLoose"), 1.5, 6, 22, false}
    };
    side->addLayout(choices);
    auto *spacing = new QGridLayout;
    spacing->setColumnStretch(1, 1);
    spacing->setHorizontalSpacing(14);
    spacing->setColumnMinimumWidth(0, dialog.fontMetrics().horizontalAdvance("正文字号"));
    auto *lines = new QDoubleSpinBox;
    lines->setRange(1.0, 2.0);
    lines->setSingleStep(0.05);
    auto *paragraphs = new QSpinBox;
    paragraphs->setRange(0, 24);
    paragraphs->setToolTip("手动换行时增加的间距，自动折行只使用行距");
    auto *margins = new QSpinBox;
    margins->setRange(8, 28);
    spacing->addWidget(label("行距"), 0, 0);
    spacing->addWidget(stepper(lines, "行距", "printLineSpacing", " 倍"), 0, 1);
    spacing->addWidget(label("段间距"), 1, 0);
    spacing->addWidget(stepper(paragraphs, "段间距", "printParagraphSpacing", " pt"), 1, 1);
    spacing->addWidget(label("页边距"), 2, 0);
    spacing->addWidget(stepper(margins, "页边距", "printMargin", " mm"), 2, 1);
    side->addLayout(spacing);
    auto *blankRow = new QHBoxLayout;
    auto *blanks = new Switch("压缩空行", false);
    blanks->setObjectName("printCompactBlanks");
    blanks->setToolTip("把正文中的连续空行合并成一个小间隙");
    blankRow->addWidget(label("压缩空行"));
    blankRow->addStretch();
    blankRow->addWidget(blanks);
    side->addLayout(blankRow);
    side->addWidget(rule());
    const auto files = message["attachments"].toArray().size();
    auto *fileRow = new QHBoxLayout;
    auto *fileLabel = label(QString("包含附件清单（%1）").arg(files));
    auto *attachments = new Switch(fileLabel->text(), files > 0);
    fileRow->addWidget(fileLabel);
    fileRow->addStretch();
    fileRow->addWidget(attachments);
    side->addLayout(fileRow);
    fileLabel->setVisible(files > 0);
    attachments->setVisible(files > 0);
    auto *note = label(files ? "正文以纯文本排版。\n附件清单仅显示文件名和大小。" :
                               "正文以纯文本排版，不加载远程图片。", "note");
    note->setWordWrap(true);
    side->addWidget(note);
    side->addStretch();
    auto *save = button("保存为 PDF…", "primary");
    auto *cancel = button("取消");
    save->setDefault(true);
    save->setObjectName("savePdf");
    auto *buttons = new QHBoxLayout;
    buttons->setContentsMargins(20, 0, 20, 18);
    buttons->setSpacing(10);
    buttons->addWidget(cancel);
    buttons->addWidget(save, 1);
    layout->addLayout(buttons, 1, 1);
    layout->setColumnMinimumWidth(1, 300);

    int page = 0;
    std::unique_ptr<MailPrintDocument> doc;
    auto showPage = [&](int index) {
        const int count = doc->pageCount();
        page = qBound(0, index, qMax(0, count - 1));
        pageNumber->setText(count ? QString("%1 / %2").arg(page+1).arg(count) : "超过 2000 页");
        prev->setEnabled(page > 0);
        next->setEnabled(page+1 < count);
        save->setEnabled(count > 0);
        preview->showPage(*doc, page);
    };
    bool applyingPreset = false;
    auto refresh = [&]{
        if (applyingPreset) return;
        constexpr QPageSize::PageSizeId papers[] = {QPageSize::A4, QPageSize::A5, QPageSize::Letter};
        constexpr int sizes[] = {10, 11, 13, 15};
        const MailPrintOptions options{papers[paper->currentIndex()], direction->currentIndex() == 1,
                                       sizes[points->currentIndex()], attachments->isChecked(),
                                       lines->value(), paragraphs->value(), margins->value(), blanks->isChecked()};
        bool match = false;
        for (const auto &preset : presets) {
            const bool selected = options.lineSpacing == preset.line && options.paragraphSpacing == preset.gap &&
                                  options.marginMm == preset.margin && options.compactBlankLines == preset.compress;
            preset.choice->setChecked(selected);
            match |= selected;
        }
        custom->setVisible(!match);
        doc.reset();
        doc = std::make_unique<MailPrintDocument>(message, options);
        showPage(page);
    };
    auto applyPreset = [&](const Preset &preset) {
        applyingPreset = true;
        lines->setValue(preset.line);
        paragraphs->setValue(preset.gap);
        margins->setValue(preset.margin);
        blanks->setChecked(preset.compress);
        applyingPreset = false;
        refresh();
    };
    for (const auto &preset : presets)
        QObject::connect(preset.choice, &QPushButton::clicked, &dialog, [&, preset]{ applyPreset(preset); });
    QObject::connect(lines, &QDoubleSpinBox::valueChanged, &dialog, refresh);
    QObject::connect(paragraphs, &QSpinBox::valueChanged, &dialog, refresh);
    QObject::connect(margins, &QSpinBox::valueChanged, &dialog, refresh);
    QObject::connect(blanks, &QCheckBox::toggled, &dialog, refresh);
    for (auto *box : {paper, direction, points})
        QObject::connect(box, &QComboBox::currentIndexChanged, &dialog, refresh);
    QObject::connect(attachments, &QCheckBox::toggled, &dialog, refresh);
    prev->setShortcut(QKeySequence(Qt::Key_PageUp));
    next->setShortcut(QKeySequence(Qt::Key_PageDown));
    QObject::connect(prev, &QPushButton::clicked, &dialog, [&]{ showPage(page-1); });
    QObject::connect(next, &QPushButton::clicked, &dialog, [&]{ showPage(page+1); });
    QObject::connect(cancel, &QPushButton::clicked, &dialog, &QDialog::reject);
    QObject::connect(save, &QPushButton::clicked, &dialog, [&]{
        const auto path = mailExportPath(&dialog, message, "pdf");
        if (path.isEmpty()) return;
        if (doc->savePdf(path)) dialog.accept();
        else QMessageBox::warning(&dialog, "无法保存 PDF", "请检查目标文件、目录权限和可用磁盘空间。");
    });
    applyPreset(presets[1]);
    dialog.resize(QSize(900, 740).boundedTo(dialog.screen()->availableSize() - QSize(50, 70)));
    return dialog.exec() == QDialog::Accepted;
}

// Independent file printing does not start the account service or the inbox.
int printLocalMail(QApplication &app, const QStringList &files) {
    app.setQuitOnLastWindowClosed(false);
    // Native file dialogs can hold Qt quit locks for background file jobs.
    // This short-lived application exits when the user closes its own flow.
    app.setQuitLockEnabled(false);
    if (files.size() > 1) {
        QMessageBox::warning(nullptr,"打印本地 EML","请一次选择一个 EML 文件。");
        return 1;
    }
    Client client;
    QProgressDialog progress("正在读取本地 EML…", "取消", 0, 0);
    progress.setWindowTitle("打印邮件");
    progress.setMinimumDuration(300);
    QObject::connect(&progress, &QProgressDialog::canceled, &app, &QCoreApplication::quit);
    // Keep the main event loop running throughout the chooser and preview.
    QTimer::singleShot(0, &app, [&]{
        const auto path = files.isEmpty() ? selectMailFile(nullptr) : QFileInfo(files.first()).absoluteFilePath();
        if (path.isEmpty()) {
            app.quit();
            return;
        }
        progress.setValue(0);
        client.request("printMail", {{"path", path}}, &progress, [&](QJsonObject result){
            progress.reset();
            auto message = result["message"].toObject();
            if (message.isEmpty()) {
                QMessageBox::warning(nullptr,"无法打印邮件",result["error"].toString("无法读取 EML 文件。"));
                app.exit(1);
                return;
            }
            message["printMode"] = "file";
            printMailPdf(nullptr, message);
            app.quit();
        });
    });
    return app.exec();
}
