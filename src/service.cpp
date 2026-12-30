// SPDX-FileCopyrightText: 2026 Aeolian contributors
// SPDX-License-Identifier: GPL-3.0-or-later
#include "service.h"
#include "ipc.h"
#include <QApplication>
#include <QDateTime>
#include <QDBusReply>
#include <QDBusPendingReply>
#include <QDBusServiceWatcher>
#include <QJsonArray>
#include <QJsonDocument>
#include <QPainter>
#include <QSettings>
#include <utility>

namespace {
const QString notifier = "org.freedesktop.Notifications";
const QString notificationPath = "/org/freedesktop/Notifications";
qint64 epoch() { return QDateTime::currentSecsSinceEpoch(); }
}

Service::Service(QObject *parent) : QObject(parent) {
    tray.setIcon(client.appIcon());
    tray.setToolTip("风铃邮件");
    headline = menu.addAction("风铃邮件");
    headline->setEnabled(false);
    menu.addSeparator();
    menu.addAction("打开收件箱", this, [this]{ open(); });
    menu.addAction("写邮件", this, [this]{ open("compose"); });
    menu.addAction("立即同步", this, [this]{ Sync({}); });
    pause = menu.addAction("暂停提醒 1 小时", this, [this] {
        bool muted = !settings.value("notify").toBool(true) || settings["pauseUntil"].toInteger()>epoch();
        client.request("settingsSave", {{"notify",true},{"pauseUntil",muted ? 0 : epoch()+3600}}, this,
            [this](QJsonObject r){
                if (r.contains("error")) notify("提醒设置失败", r["error"].toString());
                else Changed();
            });
    });
    menu.addAction("设置", this, [this]{ open("settings"); });
    menu.addSeparator();
    menu.addAction("退出并停止收信", this, [this]{
        if (Ipc::registered(Ipc::ui)) emit QuitRequested();
        else Stop();
    });
    tray.setContextMenu(&menu);
    connect(&tray, &QSystemTrayIcon::activated, this, [this](auto r) {
        if (r==QSystemTrayIcon::Trigger || r==QSystemTrayIcon::DoubleClick) open();
    });
    connect(&tray, &QSystemTrayIcon::messageClicked, this, [this]{ open(fallback); });
    tray.show();
    auto bus = QDBusConnection::sessionBus();
    // If a pre-rename portable build is reopened, suspend duplicate receiving.
    auto *legacy = new QDBusServiceWatcher("org.qingyou.Mail",bus,
        QDBusServiceWatcher::WatchForOwnerChange,this);
    connect(legacy,&QDBusServiceWatcher::serviceOwnerChanged,this,
            [this](const QString &,const QString &,const QString &owner) {
        legacyActive = !owner.isEmpty();
        if (legacyActive) {
            batch.stop();
            recent={};
            newCount=0;
            runMonitor();
            emit StatusChanged({},"检测到旧版收信服务。退出旧版后将恢复收信。",true);
            Changed();
        } else Reload();
    });
    legacyActive = Ipc::registered("org.qingyou.Mail");
    bus.connect(notifier,notificationPath,notifier,"ActionInvoked",this,SLOT(action(uint,QString)));
    bus.connect(notifier,notificationPath,notifier,"NotificationClosed",this,SLOT(notificationClosed(uint,uint)));
    for (auto t : {&batch,&debounce,&resume}) t->setSingleShot(true);
    connect(&batch,&QTimer::timeout,this,&Service::flush);
    connect(&debounce,&QTimer::timeout,this,&Service::refresh);
    connect(&client,&Client::flagsChanged,this,&Service::FlagsChanged);
    connect(&resume,&QTimer::timeout,this,&Service::updateTray);
    Ipc::setup(&watcher,true);
    connect(&watcher, &QProcess::readyReadStandardOutput, this, &Service::processEvents);
    connect(&watcher, &QProcess::finished, this, [this](int, QProcess::ExitStatus) {
        if (restarting) return;
        problem = "邮件助手意外停止，稍后重启";
        updateTray();
        emit StatusChanged({}, problem, true);
        QTimer::singleShot(15000, this, [this] {
            if (watcher.state()==QProcess::NotRunning && accounts) runMonitor();
        });
    });
    Reload();
}

Service::~Service() {
    tray.hide();
    restarting = true;
    if (watcher.state()!=QProcess::NotRunning) {
        watcher.closeWriteChannel();
        if (!watcher.waitForFinished(700)) { watcher.kill(); watcher.waitForFinished(1000); }
    }
}

void Service::runMonitor() {
    restarting = true;
    if (watcher.state()!=QProcess::NotRunning) {
        watcher.terminate();
        if (!watcher.waitForFinished(700)) { watcher.kill(); watcher.waitForFinished(1000); }
    }
    restarting = false;
    if (accounts>0 && !legacyActive) watcher.start();
}
void Service::Sync(QString aid) {
    manualSyncAccounts.insert(aid);
    if (openingKeyring) return;
    openingKeyring = true;
    // The background monitor never prompts at login. A manual sync can ask
    // Secret Service to unlock once for all the matching accounts.
    client.request("unlockForSync", {{"accountId",aid}}, this, [this,aid](QJsonObject result){
        openingKeyring = false;
        auto pending = std::exchange(manualSyncAccounts, {});
        if (pending.contains(QString())) pending = {QString()};
        if (const auto error = result["error"].toString(); !error.isEmpty())
            emit StatusChanged(aid, error, true);
        if (watcher.state() != QProcess::Running) {
            Reload();
            return;
        }
        for (const auto &id : std::as_const(pending))
            watcher.write(QJsonDocument(QJsonObject{{"account",id}}).toJson(QJsonDocument::Compact)+'\n');
    }, [this,aid](const QString &text) { emit StatusChanged(aid, text, false); });
}
void Service::FlagsChanged(QString aid) {
    if (aid.isEmpty()) return;
    flagAccounts.insert(aid);
    Changed();
}
void Service::Changed() {
    if (!debounce.isActive()) debounce.start(130);
}
void Service::Reload() {
    accounts = -1;
    refresh();
}
void Service::refresh() {
    // Reuse the tray refresh timer to coalesce short bursts per mailbox.
    // A restarted worker will pick up persisted edits on its first sync.
    if (!flagAccounts.isEmpty()) {
        if (watcher.state()==QProcess::Running) {
            for (const auto &aid : std::as_const(flagAccounts))
                watcher.write(QJsonDocument(QJsonObject{{"account",aid},{"flags",true}})
                              .toJson(QJsonDocument::Compact)+'\n');
        } else if (watcher.state()==QProcess::NotRunning && !legacyActive) accounts=-1;
        flagAccounts.clear();
    }
    const auto serial = ++refreshId;
    client.request("state",{},this,[this,serial](QJsonObject r) {
        if (serial!=refreshId) return;
        problem=r.value("error").toString();
        if (!problem.isEmpty()) {
            updateTray();
            emit StatusChanged({},problem,true);
            QTimer::singleShot(20000,this,&Service::refresh);
            return;
        }
        unread=r["unread"].toInt();
        settings=r["settings"].toObject();
        auto list=r["accounts"].toArray();
        bool restart = accounts!=list.size();
        accounts=list.size();
        for (auto value:list) {
            auto a=value.toObject();
            if (a["statusError"].toBool()) { problem=a["status"].toString(); break; }
        }
        if (legacyActive) problem="请先退出旧版收信服务";
        if (restart) runMonitor();
        updateTray();
        emit DataChanged();
    });
}

void Service::updateTray() {
    auto left = settings["pauseUntil"].toInteger()-epoch();
    bool muted = left>0 || !settings.value("notify").toBool(true);
    if (left>0) resume.start(int(qMin<qint64>(left+1,86400)*1000));
    pause->setText(muted ? "恢复新邮件提醒" : "暂停提醒 1 小时");
    QString state = QString("风铃邮件　%1 封未读").arg(unread);
    if (!problem.isEmpty()) state+="　·　同步异常";
    else if (!accounts) state="风铃邮件　尚未添加账户";
    else if (muted) state+="　·　已静音";
    headline->setText(state);
    tray.setToolTip(state+(problem.isEmpty()?QString():"\n"+problem));
    if (unread==0 && problem.isEmpty()) { tray.setIcon(client.appIcon()); return; }
    QPixmap pix(64,64);
    pix.fill(Qt::transparent);
    QPainter p(&pix);
    p.setRenderHint(QPainter::Antialiasing);
    client.appIcon().paint(&p, QRect(1,9,54,54));
    p.setBrush(problem.isEmpty()?QColor("#da4145"):QColor("#b4540a"));
    p.setPen(Qt::NoPen);
    p.drawRoundedRect(25,0,39,35,16,16);
    auto f = p.font();
    f.setPixelSize(unread>9 && problem.isEmpty()?20:25);
    f.setBold(true);
    p.setFont(f);
    p.setPen(Qt::white);
    p.drawText(QRect(25,0,39,34),Qt::AlignCenter,problem.isEmpty()?
               (unread>99?"99+":QString::number(unread)):"!");
    p.end();
    tray.setIcon(QIcon(pix));
}

void Service::processEvents() {
    while (watcher.canReadLine()) {
        auto data=QJsonDocument::fromJson(watcher.readLine()).object();
        auto type=data["event"].toString();
        if (type=="status" || type=="progress")
            emit StatusChanged(data["account"].toString(),data["text"].toString(),data["error"].toBool());
        if (type=="progress") continue;
        if (type=="mail" && settings.value("notify").toBool(true) && settings["pauseUntil"].toInteger()<=epoch()) {
            if (!newCount++) { recent=data; batch.start(3000); }
        }
        Changed();
    }
}

bool Service::CanHide() {
    if (!tray.isVisible() || !QSystemTrayIcon::isSystemTrayAvailable()) return false;
    if (!hint && !QSettings().value("trayHintShown",false).toBool()) {
        hint=true;
        QSettings().setValue("trayHintShown",true);
        notify("风铃邮件已收起到系统托盘","仍会接收新邮件。单击托盘图标可重新打开。");
    }
    return true;
}

void Service::Stop() { QTimer::singleShot(0,qApp,&QCoreApplication::quit); }

void Service::open(const QString &id) {
    if (Ipc::registered(Ipc::ui)) {
        auto call=QDBusMessage::createMethodCall(Ipc::ui,"/Window",Ipc::ui,"Open");
        call << id;
        QDBusConnection::sessionBus().send(call);
    } else {
        QStringList args;
        if (!id.isEmpty()) args << "--open" << id;
        QProcess::startDetached(Ipc::launcher(),args);
    }
}

bool Service::locked() const {
    // Treat unknown screen state as private too.
    for (auto path: {"/ScreenSaver","/org/freedesktop/ScreenSaver"}) {
        auto query=QDBusMessage::createMethodCall("org.freedesktop.ScreenSaver",path,
                                                  "org.freedesktop.ScreenSaver","GetActive");
        QDBusReply<bool> result=QDBusConnection::sessionBus().call(query,QDBus::Block,400);
        if (result.isValid()) return result.value();
    }
    return true;
}
void Service::flush() {
    auto n = std::exchange(newCount,0);
    if (!n || !settings.value("notify").toBool(true) || settings["pauseUntil"].toInteger()>epoch()) return;
    auto id = n==1?recent["id"].toString():QString();
    if (n>1 || settings["private"].toBool() || locked())
        notify("风铃邮件",QString("收到 %1 封新邮件").arg(n),id);
    else
        notify(recent["sender"].toString().simplified(),recent["subject"].toString().simplified(),id);
    recent={};
}
void Service::TestNotification() { notify("风铃邮件 · 测试通知","收到通知后，点击这里可打开收件箱。"); }

void Service::notify(const QString &title,const QString &body,const QString &id) {
    auto call=QDBusMessage::createMethodCall(notifier,notificationPath,notifier,"Notify");
    QStringList actions{"default","打开邮件"};
    if (!id.isEmpty()) actions << "read" << "标为已读";
    QVariantMap hints{{"desktop-entry","org.aeolian.Mail"},{"category","email.arrived"}};
    call << QString("风铃邮件") << uint(0) << QString("mail-unread") << title << body.toHtmlEscaped()
         << actions << hints << 9000;
    auto *pending = new QDBusPendingCallWatcher(QDBusConnection::sessionBus().asyncCall(call,2500),this);
    connect(pending,&QDBusPendingCallWatcher::finished,this,[this,title,body,id](QDBusPendingCallWatcher *w){
        QDBusPendingReply<uint> r=*w;
        w->deleteLater();
        if (r.isError()) {
            fallback = id;
            tray.showMessage(title,body,client.appIcon(),9000);
        } else {
            if (notices.size()>128) notices.erase(notices.begin());
            notices[r.value()]=id;
        }
    });
}

void Service::action(uint token, const QString &key) {
    if (!notices.contains(token)) return;
    auto id=notices.take(token);
    if (key=="read" && !id.isEmpty()) {
        client.request("update",{{"id",id},{"unread",false}},this,[this](QJsonObject){ Changed(); });
    } else open(id);
}
void Service::notificationClosed(uint token, uint) { notices.remove(token); }
