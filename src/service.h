// SPDX-FileCopyrightText: 2026 Aeolian contributors
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include "client.h"
#include <QProcess>
#include <QMenu>
#include <QTimer>
#include <QSystemTrayIcon>
#include <QHash>
#include <QSet>
class Service final : public QObject {
    Q_OBJECT
    Q_CLASSINFO("D-Bus Interface", "org.aeolian.Mail")
public:
    explicit Service(QObject *parent = nullptr);
    ~Service() override;
public slots:
    void Sync(QString accountId);
    void FlagsChanged(QString accountId);
    void Reload();
    void Changed();
    void Stop();
    void RequestQuit() { emit QuitRequested(); }
    bool CanHide();
    void TestNotification();
signals:
    void DataChanged();
    void StatusChanged(QString accountId, QString text, bool error);
    void QuitRequested();
private slots:
    void action(uint id, const QString &action);
    void notificationClosed(uint id, uint reason);
    void processEvents();
    void flush();
private:
    void refresh();
    void runMonitor();
    void updateTray();
    void open(const QString &id = {});
    void notify(const QString &title,const QString &body,const QString &id = {});
    bool locked() const;
    Client client;
    QMenu menu;
    QSystemTrayIcon tray;
    QAction *headline, *pause;
    QProcess watcher;
    QTimer debounce, batch, resume;
    QSet<QString> flagAccounts;
    QSet<QString> manualSyncAccounts;
    QJsonObject settings, recent;
    QHash<uint,QString> notices;
    QString fallback, problem;
    int unread = 0, newCount = 0, accounts = 0;
    bool restarting = false, hint = false, legacyActive = false;
    bool openingKeyring = false;
    unsigned refreshId = 0;
};
