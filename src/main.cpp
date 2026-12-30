// SPDX-FileCopyrightText: 2026 Aeolian contributors
// SPDX-License-Identifier: GPL-3.0-or-later
#include "client.h"
#include "ipc.h"
#include "mailprint.h"
#include "mainwindow.h"
#include "service.h"
#include <QApplication>
#include <QCommandLineParser>
#include <QFileInfo>
#include <QLibraryInfo>
#include <QTranslator>
#include <QMessageBox>
#include <QPointer>
#include <QSettings>
#include <QTimer>
#include <sys/stat.h>

class Window : public QObject {
    Q_OBJECT
    Q_CLASSINFO("D-Bus Interface","org.aeolian.Window")
    Client client;
    QPointer<MainWindow> main;
public:
    Window() {
        connect(&client,&Client::quitRequested,this,&Window::quit);
        client.ensureService();
        main = new MainWindow(&client);
    }
public slots:
    void Open(QString id) {
        if (!main) return;
        if (main->isMinimized()) main->showNormal();
        else main->show();
        main->raise();
        main->activateWindow();
        if (auto *modal = QApplication::activeModalWidget()) {
            modal->raise();
            modal->activateWindow();
            return;
        }
        if (id=="settings") QTimer::singleShot(0,main,&MainWindow::showSettings);
        else if (id=="compose") QTimer::singleShot(0,main,&MainWindow::composeMail);
        else main->openMessage(id);
    }
private:
    void quit() {
        if (auto *modal=QApplication::activeModalWidget()) {
            modal->raise();
            modal->activateWindow();
            // Do not bypass a draft confirmation or an in-flight SMTP request.
            if (!modal->close() || QApplication::activeModalWidget()) return;
        }
        qApp->setProperty("closingAll",true);
        if (client.serviceRunning())
            QDBusConnection::sessionBus().call(Ipc::method("Stop"),QDBus::Block,1200);
        if (main) main->close();
        QCoreApplication::quit();
    }
};

int main(int argc,char **argv) {
    ::umask(0077);
    QApplication app(argc,argv);
    QTranslator qt;
    if (qt.load("qtbase_zh_CN", QLibraryInfo::path(QLibraryInfo::TranslationsPath)))
        app.installTranslator(&qt);
    QApplication::setApplicationName("aeolian");
    QApplication::setApplicationDisplayName("风铃邮件 · Aeolian");
    QApplication::setDesktopFileName("org.aeolian.Mail");
    QApplication::setOrganizationName("Aeolian");
    QApplication::setApplicationVersion(AEOLIAN_VERSION);
    QApplication::setWindowIcon(QIcon::fromTheme(QApplication::desktopFileName(), QIcon(":/assets/aeolian.svg")));
    QCommandLineParser parser;
    parser.setApplicationDescription("风铃邮件 · Aeolian · IMAP / POP3 桌面邮件客户端");
    parser.addHelpOption();
    parser.addVersionOption();
    parser.addOption({"service","只启动后台收信服务和系统托盘"});
    parser.addOption({"open","打开指定邮件、settings 或 compose","id"});
    parser.addOption({"quit","退出前台和后台服务"});
    parser.addOption({"print-eml","独立打印本地 EML 为 PDF，省略路径时选择文件"});
    parser.addPositionalArgument("file","与 --print-eml 一起使用的本地邮件路径","[file.eml]");
    parser.process(app);
    if (parser.isSet("print-eml")) return printLocalMail(app, parser.positionalArguments());
    auto bus=QDBusConnection::sessionBus();
    if (parser.isSet("quit")) {
        if (Ipc::registered(Ipc::service))
            bus.call(Ipc::method(Ipc::registered(Ipc::ui)?"RequestQuit":"Stop"),QDBus::Block,2000);
        return 0;
    }
    bool daemon=parser.isSet("service");
    app.setProperty("daemon",daemon);
    if (!bus.isConnected() || !QFileInfo::exists(Ipc::worker())) {
        const QString message = !bus.isConnected() ? "请在图形桌面会话中启动风铃邮件，未能连接 D-Bus。"
            : "找不到邮件助手，请保留程序旁的 worker 文件夹。";
        if (!daemon) QMessageBox::critical(nullptr,"风铃邮件",message);
        else qCritical("%s",qPrintable(message));
        return 1;
    }
    if (Ipc::registered("org.qingyou.Mail") || Ipc::registered("org.qingyou.Window")) {
        const auto text=QStringLiteral("旧版轻邮仍在运行。请先从旧版托盘选择「退出并停止收信」，再启动风铃邮件。");
        if (daemon) { qWarning("%s", qPrintable(text)); return 0; }
        QMessageBox::information(nullptr,"风铃邮件",text);
        return 1;
    }
    // Only import preferences we know, leaving the existing profile untouched.
    QSettings preferences;
    QSettings previous("QingYou","qingyou");
    for (const auto key: {"window/geometry","window/compact","trayHintShown"})
        if (!preferences.contains(key) && previous.contains(key))
            preferences.setValue(key,previous.value(key));
    preferences.sync();
    if (daemon) {
        app.setQuitOnLastWindowClosed(false);
        if (!bus.registerService(Ipc::service)) return Ipc::registered(Ipc::service)?0:1;
        Service service;
        if (!bus.registerObject(Ipc::path,&service,QDBusConnection::ExportAllSlots |
                                                   QDBusConnection::ExportAllSignals)) return 1;
        return app.exec();
    }
    auto id=parser.value("open");
    if (!bus.registerService(Ipc::ui)) {
        auto call=QDBusMessage::createMethodCall(Ipc::ui,"/Window",Ipc::ui,"Open");
        call << id;
        auto result=bus.call(call,QDBus::Block,1500);
        return result.type()==QDBusMessage::ErrorMessage?1:0;
    }
    Window window;
    if (!bus.registerObject("/Window",&window,QDBusConnection::ExportAllSlots)) return 1;
    QTimer::singleShot(0,&window,[&window,id] { window.Open(id); });
    return app.exec();
}
#include "main.moc"
