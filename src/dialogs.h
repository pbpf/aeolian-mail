// SPDX-FileCopyrightText: 2026 Aeolian contributors
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <QJsonObject>
#include <QString>

class Client;
class QWidget;

void openSettings(Client *client, QWidget *parent, bool addAccount = false);
void openComposer(Client *client, QWidget *parent, const QJsonObject &source = {},
                  const QString &mode = QStringLiteral("new"));
