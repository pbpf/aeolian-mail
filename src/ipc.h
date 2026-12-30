// SPDX-FileCopyrightText: 2026 Aeolian contributors
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <QDBusConnection>
#include <QDBusMessage>
#include <QProcess>
namespace Ipc {
inline const QString service = "org.aeolian.Mail", ui = "org.aeolian.Window", path = "/Mail";
inline QDBusMessage method(const QString &name, const QVariantList &args = {}) {
    auto msg = QDBusMessage::createMethodCall(service, path, service, name);
    msg.setArguments(args);
    return msg;
}
inline void send(const QString &name, const QVariantList &args = {}) {
    QDBusConnection::sessionBus().send(method(name, args));
}
QString launcher();
QString worker();
void setup(QProcess *proc, bool watch = false);
bool registered(const QString &name);
}
