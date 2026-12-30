// SPDX-FileCopyrightText: 2026 Aeolian contributors
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <QMainWindow>
#include <memory>

class Client;

class MainWindow final : public QMainWindow
{
    Q_OBJECT
public:
    explicit MainWindow(Client *client);
    ~MainWindow() override;

    void openMessage(const QString &id);
    void showSettings();
    void composeMail();

protected:
    void closeEvent(QCloseEvent *event) override;
    void resizeEvent(QResizeEvent *event) override;
    void changeEvent(QEvent *event) override;

private:
    struct Ui;
    std::unique_ptr<Ui> ui;
};
