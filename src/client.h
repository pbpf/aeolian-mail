// SPDX-FileCopyrightText: 2026 Aeolian contributors
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <QObject>
#include <QIcon>
#include <QJsonObject>
#include <QQueue>
#include <functional>

class QProcess;

class Client final : public QObject {
    Q_OBJECT
public:
    explicit Client(QObject *parent = nullptr);
    ~Client() override;
    using Result = std::function<void(QJsonObject)>;
    using Cancel = std::function<void()>;
    Cancel request(const QString &op, const QJsonObject &args, QObject *context, Result done,
                   std::function<void(QString)> progress = {});
    void sync(const QString &accountId = {});
    void changed();
    void reconfigure();
    void quitAll();
    bool hideToTray();
    bool serviceRunning() const;
    void testNotification();
    QIcon appIcon() const;
    void ensureService();
signals:
    void dataChanged();
    void flagsChanged(QString accountId);
    void statusChanged(QString accountId, QString text, bool error);
    void quitRequested();
private:
    void wakeFlagSync(const QJsonObject &result);
    QProcess *activeWrite_ = nullptr;
    QQueue<std::function<void()>> writes_;
    bool shuttingDown_ = false;
    bool closeToTray_ = true;
    bool checkingService_ = false;
    bool checkedStartup_ = false;
};
