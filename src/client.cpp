// SPDX-FileCopyrightText: 2026 Aeolian contributors
// SPDX-License-Identifier: GPL-3.0-or-later
#include "client.h"
#include "ipc.h"
#include <QApplication>
#include <QDBusConnectionInterface>
#include <QDBusReply>
#include <QDeadlineTimer>
#include <QDir>
#include <QFileInfo>
#include <QJsonArray>
#include <QJsonDocument>
#include <QPointer>
#include <QTimer>
#include <QStandardPaths>

// Only trust AppRun's paths when this executable belongs to that mount.
// An installed copy may have inherited another AppImage's environment.
static QString appDir() {
    static const QString root = []() -> QString {
        const QFileInfo dir(qEnvironmentVariable("APPDIR"));
        if (!dir.isAbsolute()) return {};
        const auto path = dir.canonicalFilePath();
        if (path.isEmpty() || path == "/" ||
            path + "/usr/bin/aeolian" != QCoreApplication::applicationFilePath()) return {};
        return path;
    }();
    return root;
}

QString Ipc::launcher() {
    // Detached children and systemd must outlive the current temporary mount.
    static const QString path = [] {
        if (!appDir().isEmpty()) {
            const QFileInfo image(qEnvironmentVariable("AEOLIAN_APPIMAGE"));
            if (image.isAbsolute() && image.isFile() && image.isExecutable())
                return image.canonicalFilePath();
        }
        return QCoreApplication::applicationFilePath();
    }();
    return path;
}

QString Ipc::worker() {
    const auto dir = QCoreApplication::applicationDirPath();
    const auto app = dir + "/worker/bridge.py";
    if (QFileInfo::exists(app)) return app;
    return QDir::cleanPath(dir + "/../share/aeolian/worker/bridge.py");
}

void Ipc::setup(QProcess *proc, bool watch) {
    const QFileInfo python(appDir() + "/usr/bin/python3");
    proc->setProgram(python.isFile() && python.isExecutable() ? python.filePath() : "/usr/bin/python3");
    QStringList args{"-I", "-B", worker()};
    if (watch) args << "watch";
    proc->setArguments(args);
    auto env = QProcessEnvironment::systemEnvironment();
    const auto exe = launcher();
    env.insert("AEOLIAN_EXE", exe);
    if (!appDir().isEmpty() && exe != QCoreApplication::applicationFilePath())
        env.insert("AEOLIAN_APPIMAGE", exe);
    else env.remove("AEOLIAN_APPIMAGE");
    proc->setProcessEnvironment(env);
}

bool Ipc::registered(const QString &name) {
    auto bus = QDBusConnection::sessionBus();
    return bus.isConnected() && bus.interface() && bus.interface()->isServiceRegistered(name).value();
}

Client::Client(QObject *parent) : QObject(parent) {
    if (qApp->property("daemon").toBool()) return;
    auto bus = QDBusConnection::sessionBus();
    bus.connect(Ipc::service, Ipc::path, Ipc::service, "DataChanged", this, SIGNAL(dataChanged()));
    bus.connect(Ipc::service, Ipc::path, Ipc::service, "StatusChanged", this, SIGNAL(statusChanged(QString,QString,bool)));
    bus.connect(Ipc::service, Ipc::path, Ipc::service, "QuitRequested", this, SIGNAL(quitRequested()));
}

Client::~Client() {
    // Let pending local writes commit before a quick close. Never call back into
    // a half-destroyed tray or window, and do not hold shutdown for a network stall.
    shuttingDown_ = true;
    QDeadlineTimer deadline(800);
    while (activeWrite_ && !deadline.hasExpired()) {
        auto *job = activeWrite_;
        job->waitForFinished(int(deadline.remainingTime()));
        if (activeWrite_ == job) break;
    }
    for (auto *job : findChildren<QProcess *>(QString(), Qt::FindDirectChildrenOnly)) {
        job->disconnect();
        if (job->state()!=QProcess::NotRunning && !job->waitForFinished(800)) {
            job->kill();
            job->waitForFinished(500);
        }
    }
}

void Client::wakeFlagSync(const QJsonObject &result) {
    const auto ids = result.value("syncAccounts").toArray();
    if (ids.isEmpty() || result.contains("error") || qApp->property("closingAll").toBool()) return;
    const bool daemon = qApp->property("daemon").toBool();
    if (!daemon) ensureService();
    for (const auto &id : ids) {
        const auto aid = id.toString();
        if (aid.isEmpty()) continue;
        if (!daemon) Ipc::send("FlagsChanged", {aid});
        else if (!shuttingDown_) emit flagsChanged(aid);
    }
}

Client::Cancel Client::request(const QString &op, const QJsonObject &args, QObject *context, Result done,
                               std::function<void(QString)> progress) {
    // The helpers are separate processes. Serialize local mail edits so a
    // slow first write cannot overwrite the user's subsequent toggle.
    const bool edit = op=="update" || op=="markRead" || op=="mergeLegacy";
    QPointer<QObject> guard(context);
    if (edit && activeWrite_) {
        writes_.enqueue([this,op,args,guard,done,progress]{ request(op,args,guard,done,progress); });
        return {};
    }
    auto *job = new QProcess(this);
    if (edit) activeWrite_ = job;
    Ipc::setup(job);
    auto reply = [this, job, guard, done, op, option = args.value("closeToTray")](QJsonObject result) {
        if (job->property("replied").toBool()) return;
        job->setProperty("replied", true);
        job->deleteLater();
        if (op=="settingsSave" && !result.contains("error") && option.isBool()) closeToTray_=option.toBool();
        if (result.contains("settings"))
            closeToTray_ = result["settings"].toObject().value("closeToTray").toBool(true);
        if (job == activeWrite_) {
            activeWrite_ = nullptr;
            // A window may have gone away while SQLite finished committing.
            wakeFlagSync(result);
            if (!writes_.isEmpty()) writes_.dequeue()();
        }
        if (!shuttingDown_ && guard && done) done(result);
    };
    if (progress) {
        connect(job, &QProcess::readyReadStandardError, job, [job, guard, progress, data = QByteArray{}]() mutable {
            data += job->readAllStandardError();
            while (data.contains('\n')) {
                const auto end = data.indexOf('\n');
                const auto line = data.first(end);
                data.remove(0,end+1);
                if (guard && !job->property("cancelled").toBool() && !job->property("replied").toBool()
                    && line.startsWith("AEOLIAN "))
                    progress(QString::fromUtf8(line.mid(8)));
            }
        });
    }
    connect(job, &QProcess::errorOccurred, job, [reply](QProcess::ProcessError err) {
        if (err == QProcess::FailedToStart)
            reply({{"error","无法启动邮件助手，请检查系统 Python 3。"}});
    });
    connect(job, &QProcess::finished, job, [job, reply, op](int code, QProcess::ExitStatus status) {
        if (job->property("cancelled").toBool()) return reply({{"cancelled",true}});
        if (job->property("timedOut").toBool() && op=="accountCheck")
            return reply({{"error","连接测试超时，请检查网络或密钥环状态。"}});
        const auto doc = QJsonDocument::fromJson(job->readAllStandardOutput());
        if (code || status != QProcess::NormalExit || !doc.isObject()) {
            reply({{"error", op=="send" ? "未能确认发信状态，请核对投递结果后再试。" :
                                           "邮件助手没有返回结果，请检查安装文件和本地数据目录。"}});
        } else reply(doc.object());
    });
    const int timeout = op == "accountCheck" ? 60000 : op == "replyFormat" ? 30000 : 240000;
    QTimer::singleShot(timeout, job, [job] {
        if (job->state() != QProcess::NotRunning) {
            job->setProperty("timedOut",true);
            job->kill();
        }
    });
    job->start();
    job->write(QJsonDocument(QJsonObject{{"op",op},{"args",args}}).toJson(QJsonDocument::Compact));
    job->closeWriteChannel();
    // Cancellation is safe for connection tests, never for a pending submission.
    if (op!="accountCheck") return {};
    return [task=QPointer<QProcess>(job)] {
        if (task && !task->property("replied").toBool()) {
            task->setProperty("cancelled",true);
            task->kill();
        }
    };
}

QIcon Client::appIcon() const { return QApplication::windowIcon(); }
bool Client::serviceRunning() const { return Ipc::registered(Ipc::service); }

void Client::ensureService() {
    if (checkingService_ || !QDBusConnection::sessionBus().isConnected() ||
        (checkedStartup_ && serviceRunning())) return;
    const auto link = QStandardPaths::writableLocation(QStandardPaths::GenericConfigLocation)
                    + "/systemd/user/graphical-session.target.wants/aeolian.service";
    auto start = [] {
        if (!qApp->property("closingAll").toBool() && !Ipc::registered(Ipc::service))
            QProcess::startDetached(Ipc::launcher(), {"--service"});
    };
    if (QFileInfo::exists(link)) {
        checkingService_ = true;
        // The enabled service may still run from a different installation.
        // Reconcile the managed unit even when the tray already owns its name.
        request("ensureService", {}, this, [this, start](QJsonObject result){
            checkingService_ = false;
            checkedStartup_ = !result.contains("error");
            start();
        });
    } else {
        checkedStartup_ = true;
        start();
    }
}
void Client::sync(const QString &aid) {
    if (serviceRunning()) Ipc::send("Sync", {aid});
    else {
        ensureService();
        QTimer::singleShot(1500, this, [this,aid] {
            if (!serviceRunning()) emit statusChanged(aid, "后台服务不可用，请检查桌面会话总线。", true);
        });
    }
}
void Client::changed() {
    if (serviceRunning()) Ipc::send("Changed");
    else emit dataChanged();
}
void Client::reconfigure() {
    if (serviceRunning()) Ipc::send("Reload");
    else { ensureService(); emit dataChanged(); }
}
void Client::testNotification() {
    if (serviceRunning()) Ipc::send("TestNotification");
    else { ensureService(); QTimer::singleShot(1000, this, []{ Ipc::send("TestNotification"); }); }
}
void Client::quitAll() { emit quitRequested(); }

bool Client::hideToTray() {
    if (qApp->property("closingAll").toBool()) return true;
    if (!closeToTray_) {
        QTimer::singleShot(0, this, &Client::quitAll);
        return false;
    }
    if (!serviceRunning()) ensureService();
    if (checkingService_) return false;
    QDBusReply<bool> canHide = QDBusConnection::sessionBus().call(Ipc::method("CanHide"), QDBus::Block, 1200);
    return canHide.isValid() && canHide.value();
}
