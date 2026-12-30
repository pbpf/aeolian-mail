// SPDX-FileCopyrightText: 2026 Aeolian contributors
// SPDX-License-Identifier: GPL-3.0-or-later
#include "client.h"
#include "dialogs.h"
#include "mainwindow.h"
#include "readertext.h"
#include <QApplication>
#include <QCheckBox>
#include <QLabel>
#include <QLineEdit>
#include <QListWidget>
#include <QPushButton>
#include <QTextEdit>
#include <QPlainTextEdit>
#include <QTemporaryDir>
#include <QTest>
#include <QProcess>
#include <QFile>
#include <QFileDialog>
#include <QTimer>
#include <QComboBox>
#include <QDialog>
#include <QMessageBox>
#include <QTabWidget>
#include <QDir>

static int testCancelCheck() {
    Client client;
    bool ok = false;
    QTimer::singleShot(0, &client, [&]{
        auto *editor = qobject_cast<QDialog*>(qApp->activeModalWidget());
        if (!editor) return;
        QLineEdit *email = nullptr;
        for (auto *f : editor->findChildren<QLineEdit*>()) {
            if (f->accessibleName() == "邮箱地址") {
                email = f;
                f->setText("offline@example.test");
            } else if (f->accessibleName().endsWith("服务器")) f->setText("mail.example.test");
            else if (f->accessibleName() == "收信密码") f->setText("offline");
        }
        for (auto *test : editor->findChildren<QPushButton*>()) {
            if (test->text() != "测试连接" || !email) continue;
            test->click();
            const bool progress = QTest::qWaitFor([&]{
                for (auto *l : editor->findChildren<QLabel*>())
                    if (l->text() == "正在登录收信服务器…") return true;
                return false;
            }, 2000);
            QTest::keyClick(editor, Qt::Key_Escape);
            ok = progress && QTest::qWaitFor([&]{return test->isEnabled();}, 2000)
                && editor->isVisible() && email->isEnabled() && email->text()=="offline@example.test";
            break;
        }
        editor->done(QDialog::Rejected);
    });
    openSettings(&client, nullptr, true);
    return ok ? 0 : 32;
}

// Run the actual dialog and Client against a deliberately slow, isolated worker.
static int runCancelCheck(QDir temp) {
    if (!temp.mkdir("worker")) return 33;
    const auto exe = temp.filePath("check-ui");
    if (!QFile::copy(qApp->applicationFilePath(),exe)) return 34;
    QFile worker(temp.filePath("worker/bridge.py"));
    if (!worker.open(QIODevice::WriteOnly)) return 35;
    worker.write("import json,sys,time\n"
                 "assert json.load(sys.stdin)['op']=='accountCheck'\n"
                 "print('AEOLIAN 正在登录收信服务器…',file=sys.stderr,flush=True)\n"
                 "time.sleep(10)\n");
    worker.close();
    return QProcess::execute(exe, {"--cancel-check"});
}

static bool testMergeFlags(Client &client) {
    bool cancelled=false, accepted=false, complete=false, hidden=false;
    QTimer::singleShot(0,&client,[&] {
        auto *dialog = qobject_cast<QDialog*>(qApp->activeModalWidget());
        if (!dialog) return;
        auto *tabs = dialog->findChild<QTabWidget*>();
        auto *list = dialog->findChild<QListWidget*>();
        auto *version = dialog->findChild<QLabel*>("settingsVersion");
        if (!version || !version->isVisible() || version->text() != "版本 12.34.56")
            return dialog->reject();
        QPushButton *merge=nullptr;
        for (auto *b : dialog->findChildren<QPushButton*>())
            if (b->text()=="合并旧标记") merge=b;
        if (tabs && list && merge && QTest::qWaitFor([&]{return list->count()==2;},3000)) {
            tabs->setCurrentIndex(1);
            if (!version->isVisible()) return dialog->reject();
            if (merge->isVisible()) return dialog->reject();  // POP3
            list->setCurrentRow(1);
            if (!merge->isVisible()) return dialog->reject();
            for (bool confirm : {false,true}) {
                QTimer::singleShot(0,dialog,[&,confirm] {
                    auto *box = qobject_cast<QMessageBox*>(qApp->activeModalWidget());
                    if (!box) return;
                    if (box->text().contains("legacy@example.test") && box->defaultButton()
                        && box->defaultButton()->text()=="取消" && box->informativeText().contains("2 个")) {
                        for (auto *b : box->buttons()) {
                            if (b->text()!=(confirm ? "合并到服务器" : "取消")) continue;
                            (confirm ? accepted : cancelled)=true;
                            return b->click();
                        }
                    }
                    box->reject();
                });
                merge->click();
            }
            QTimer feedback;
            QObject::connect(&feedback,&QTimer::timeout,dialog,[&] {
                if (auto *box = qobject_cast<QMessageBox*>(qApp->activeModalWidget())) {
                    complete=box->text().contains("2 个标记加入后台同步队列");
                    box->accept();
                }
            });
            feedback.start(10);
            hidden=QTest::qWaitFor([&]{return complete && !merge->isVisible() && tabs->isEnabled();},3000);
        }
        dialog->reject();
    });
    openSettings(&client,nullptr);
    return cancelled && accepted && complete && hidden;
}

static bool testSyncProgress(Client &client, MainWindow &window) {
    auto *status = window.findChild<QPushButton*>("status");
    auto *sync = window.findChild<QPushButton*>("sync");
    if (!status || !sync) return false;
    const auto normal = sync->toolTip();
    client.statusChanged("sample", "正在登录收信服务器…", false);
    // Refreshing the message list mid-sync must not show the previous success.
    client.dataChanged();
    if (!QTest::qWaitFor([&]{return client.findChildren<QProcess*>().isEmpty();}, 4000))
        return false;
    if (status->accessibleName() != "正在登录收信服务器…" || sync->toolTip() != status->accessibleName())
        return false;
    client.statusChanged("sample", "已同步", false);
    if (!status->accessibleName().startsWith("已同步") || sync->toolTip() != normal) return false;
    client.statusChanged("sample", "系统密钥环已锁定。", true);
    auto *banner = window.findChild<QLabel*>("errorText");
    if (!banner || !banner->isVisible()) return false;
    client.statusChanged("sample", "已同步", false);
    if (banner->isVisible()) return false;
    client.statusChanged("sample", "正在检查新邮件…", false);
    client.statusChanged({}, "邮件助手意外停止", true);
    return status->accessibleName().contains("意外停止") && sync->toolTip() == normal && sync->isEnabled();
}

static bool testFlagRefresh(Client &client, MainWindow &window, QListWidget *list) {
    // The preceding test leaves one unread message in a filtered archive.
    auto *read = window.findChild<QPushButton*>("toggleRead");
    auto *star = window.findChild<QPushButton*>("toggleStar");
    if (!read || !star || list->count()!=1) return false;
    const auto id = list->item(0)->data(Qt::UserRole).toJsonObject()["id"].toString();
    auto idle = [&]{return client.findChildren<QProcess*>().isEmpty();};
    list->setCurrentRow(0);
    if (!QTest::qWaitFor([&]{return !list->count() && idle();},4000)) return false;
    if (!read->isVisible() || !read->toolTip().contains("仅本机")) return false;
    // Apply external changes to the cache, then emit the same signal as the
    // tray. Repainting cannot mark unread mail read or leave a stale star.
    for (bool value : {true,false}) {
        client.request("update",{{"id",id},{"unread",value},{"starred",value}},&window,
                       [&](QJsonObject){ client.dataChanged(); });
        if (!QTest::qWaitFor(idle,4000) || list->count()!=int(value)
            || !read->toolTip().startsWith(value ? "标为已读" : "标为未读")
            || !star->toolTip().startsWith(value ? "取消星标" : "添加星标")) return false;
    }
    star->click();
    star->click();
    read->click();
    read->click();
    if (!QTest::qWaitFor(idle,4000) || list->count()!=0) return false;
    return star->toolTip().startsWith("添加星标") && read->toolTip().startsWith("标为未读");
}

static int testUnread(MainWindow &window, QListWidget *list, QTextEdit *body,
                      QLineEdit *search, const QString &snapshot) {
    auto *filter=window.findChild<QPushButton*>("unreadOnly");
    auto *all=window.findChild<QCheckBox*>("selectAll");
    auto *read=window.findChild<QPushButton*>("markRead");
    if (!filter || !all || !read) return 11;
    auto counts=[&](int total,int unread,int checked) {
        if (list->count()!=total) return false;
        for (int i=0; i<total; ++i) {
            const auto *item=list->item(i);
            if (item->data(Qt::UserRole).toJsonObject().value("unread").toBool()) --unread;
            if (item->checkState()==Qt::Checked) --checked;
        }
        return unread==0 && checked==0;
    };
    search->clear();
    if (!QTest::qWaitFor([&]{return counts(7,3,0) && filter->isEnabled();},4000)) return 12;
    filter->click();
    if (!QTest::qWaitFor([&]{return filter->isChecked() && counts(3,3,0) && list->isVisible();},4000)) return 13;

    // Clicking the row checkbox must neither open the message nor implicitly mark it read.
    const auto checkFirst=[&]{
        const auto rect=list->visualItemRect(list->item(0));
        QTest::mouseClick(list->viewport(),Qt::LeftButton,Qt::NoModifier,QPoint(16,rect.top()+21));
    };
    checkFirst();
    if (!QTest::qWaitFor([&]{return counts(3,3,1) && read->isEnabled();},3000)) return 14;
    checkFirst();
    if (!QTest::qWaitFor([&]{return counts(3,3,0) && all->isEnabled();},3000)) return 15;
    auto allChecked=[&]{
        return counts(3,3,3) && all->checkState()==Qt::Checked && all->isEnabled()
               && read->isVisible() && read->isEnabled() && body->toPlainText().isEmpty();
    };
    auto noneChecked=[&]{return counts(3,3,0) && all->checkState()==Qt::Unchecked;};
    all->click();
    if (!QTest::qWaitFor(allChecked,4000)) return 16;
    if (!snapshot.isEmpty() && !window.grab().save(snapshot)) return 17;
    all->click();
    if (!QTest::qWaitFor(noneChecked,3000)) return 18;
    list->setFocus();
    QTest::keyClick(list,Qt::Key_A,Qt::ControlModifier);
    if (!QTest::qWaitFor(allChecked,4000)) return 19;
    QTest::keyClick(list,Qt::Key_Escape);
    if (!QTest::qWaitFor(noneChecked,3000)) return 20;
    all->click();
    if (!QTest::qWaitFor(allChecked,4000)) return 21;
    read->click();
    if (!QTest::qWaitFor([&]{return filter->isChecked() && filter->isEnabled() && !list->count()
                                  && all->checkState()==Qt::Unchecked;},4000)) return 22;
    filter->click();
    if (!QTest::qWaitFor([&]{return !filter->isChecked() && counts(7,0,0);},4000)) return 23;
    auto *rail=window.findChild<QWidget*>("rail");
    QAbstractButton *archive=nullptr, *next=nullptr;
    for (auto *b:rail->findChildren<QAbstractButton*>())
        if (b->text()=="归档") archive=b;
    for (auto *b:window.findChildren<QPushButton*>())
        if (b->toolTip()=="下一页") next=b;
    if (!archive || !next) return 24;
    archive->click();
    if (!QTest::qWaitFor([&]{return counts(100,100,0) && next->isEnabled();},4000)) return 25;
    all->click();
    if (!QTest::qWaitFor([&]{return all->text().contains("105") && read->isEnabled();},4000)) return 26;
    next->click();
    if (!QTest::qWaitFor([&]{return counts(5,5,5);},4000)) return 27;
    checkFirst();
    if (!counts(5,5,4) || !all->text().contains("104")) return 28;
    read->click();
    if (!QTest::qWaitFor([&]{return counts(5,1,0);},4000)) return 29;
    filter->click();
    if (!QTest::qWaitFor([&]{return counts(1,1,0);},4000)) return 30;
    return 0;
}

static bool testHistory(MainWindow &window, QTextEdit *body) {
    auto *toggle = window.findChild<QPushButton*>("historyToggle");
    if (!toggle || !toggle->isVisible()) return false;
    const auto expanded = body->toPlainText();
    if (!expanded.contains("周宁\n历史引用\n发件人：lin@example.test") ||
        !expanded.contains("\n收件人：zhou@example.test") ||
        !expanded.contains("\n主题：《沿岸》送印安排") ||
        !expanded.contains("写道：\n我先去和印厂确认档期。")) return false;
    toggle->click();
    if (body->toPlainText().contains("印厂确认档期") || !body->toPlainText().contains("书脊")) return false;
    toggle->click();
    if (body->toPlainText() != expanded) return false;

    const auto inlineReply = separateReply("> 第一条问题\n这里是我的回答。\n\n> 第二条问题");
    const auto normal = separateReply("配置说明中的发件人：产品团队，请联系项目助理。");
    const auto outlook = separateReply("Thanks.\nFrom: Sam\nSent: Yesterday\nTo: Lee\nSubject: Agenda\nSee below.");
    const auto gmail = separateReply("Thanks.\nOn Mon, Dec 28, 2026, Joe <joe@example.test> wrote:\n> Draft note");
    return inlineReply.reply.contains("这里是我的回答。") && inlineReply.history == "> 第二条问题" &&
           normal.history.isEmpty() && outlook.reply == "Thanks." && outlook.history.contains("\nSent: Yesterday") &&
           gmail.reply == "Thanks." && gmail.history.contains("> Draft note");
}

static bool testMailExports(MainWindow &window, QListWidget *list, QTextEdit *body, const QDir &dir) {
    // Use the offline draft even for cancellation so a regression cannot initiate a download.
    auto *print = window.findChild<QPushButton*>("printPdf");
    auto *eml = window.findChild<QPushButton*>("exportEml");
    auto *local = window.findChild<QPushButton*>("printLocalEml");
    auto *rail = window.findChild<QWidget*>("rail");
    if (!print || !eml || !local || !local->isVisible() || !rail) return false;
    for (auto *b : rail->findChildren<QAbstractButton*>())
        if (b->text()=="草稿箱") b->click();
    if (!QTest::qWaitFor([&]{return list->count()==1 && list->item(0)->text().contains("读书会邀请函");},3000))
        return false;
    list->setCurrentRow(0);
    if (!QTest::qWaitFor([&]{return body->toPlainText().contains("周六") &&
                                     print->isVisible() && eml->isVisible();},3000)) return false;

    // Both Ctrl+P and Ctrl+O open the preview asynchronously after the worker replies.
    enum { PrintDraft, CancelExport, SaveDraft, PrintFile } step = PrintDraft;
    int previews = 0, saves = 0, opens = 0;
    QTimer dialogs;
    QObject::connect(&dialogs,&QTimer::timeout,&window,[&] {
        auto *dialog = qobject_cast<QDialog*>(qApp->activeModalWidget());
        if (!dialog) return;
        if (dialog->objectName()=="mailPrintDialog") ++previews;
        if (auto *picker = qobject_cast<QFileDialog*>(dialog)) {
            const bool saving = picker->acceptMode()==QFileDialog::AcceptSave;
            if (saving) ++saves;
            else ++opens;
            if ((saving && step==SaveDraft && saves==2) || (!saving && step==PrintFile && opens==1)) {
                picker->setDirectory(dir);
                picker->setFocus(); // selectFile preserves text in a focused filename editor.
                picker->selectFile(saving ? "draft" : "draft.eml");
                return dialog->accept();
            }
        }
        dialog->reject();
    });
    dialogs.start(10);
    auto shortcut = [&](Qt::Key key, Qt::KeyboardModifiers modifiers=Qt::ControlModifier) {
        window.activateWindow();
        body->setFocus();
        if (!QTest::qWaitFor([&]{return body->hasFocus();},1000)) return false;
        QTest::keyClick(body,key,modifiers);
        return true;
    };
    if (!shortcut(Qt::Key_P) || !QTest::qWaitFor([&]{return previews==1 && print->isEnabled();},4000))
        return false;
    step = CancelExport;
    if (!shortcut(Qt::Key_S,Qt::ControlModifier | Qt::ShiftModifier) || saves!=1 || !eml->isEnabled())
        return false;
    step = SaveDraft;
    eml->click();
    QFile file(dir.filePath("draft.eml"));
    if (saves!=2 || !QTest::qWaitFor([&]{return file.exists() && eml->isEnabled();},4000)
        || !file.open(QIODevice::ReadOnly)) return false;
    const auto raw = file.readAll();
    if (!raw.contains("Subject:") || !raw.contains("text/plain") || !raw.contains("lin@example.test")) return false;
    step = PrintFile;
    return shortcut(Qt::Key_O) && opens==1 &&
           QTest::qWaitFor([&]{return previews==2 && local->isEnabled();},4000);
}

static bool testReplyComposer(Client &client, MainWindow &window) {
    QJsonObject source;
    client.request("get", {{"id","quoted-sent"}}, &window, [&](QJsonObject result){
        source = result["message"].toObject();
    });
    if (!QTest::qWaitFor([&]{return !source.isEmpty();}, 3000)) return false;
    bool saved = false;
    QTimer::singleShot(0, &window, [&]{
        auto *editor = qobject_cast<QDialog*>(qApp->activeModalWidget());
        if (!editor) return;
        auto *body = editor->findChild<QPlainTextEdit*>();
        auto *account = editor->findChild<QComboBox*>();
        if (!body || !account) return editor->reject();
        body->insertPlainText("已确认");
        const int caret = body->textCursor().position();
        const bool preserved = QTest::qWaitFor([&]{
            return account->count() && body->toPlainText().contains("> > 复核稿");
        }, 3000);
        if (preserved && body->textCursor().position() == caret &&
            body->toPlainText().startsWith("已确认")) {
            for (auto *button : editor->findChildren<QPushButton*>()) {
                if (button->text() != "存草稿") continue;
                button->click();
                saved = QTest::qWaitFor([&]{
                    for (auto *status : editor->findChildren<QLabel*>())
                        if (status->text() == "已保存至草稿箱") return true;
                    return false;
                }, 3000);
                break;
            }
        }
        // Close directly on failures so the save/discard prompt cannot hang a test.
        editor->done(QDialog::Rejected);
    });
    openComposer(&client, &window, source, "reply");
    return saved;
}

int main(int argc,char **argv) {
    QTemporaryDir tmp;
    if (!tmp.isValid()) return 1;
    for (const char *key: {"XDG_CONFIG_HOME","XDG_DATA_HOME","XDG_CACHE_HOME","XDG_RUNTIME_DIR","HOME"})
        qputenv(key,tmp.path().toUtf8());
    qputenv("QT_QPA_PLATFORM","offscreen");
    qputenv("QT_QPA_PLATFORMTHEME","generic");
    qputenv("DBUS_SESSION_BUS_ADDRESS","unix:path="+tmp.path().toUtf8()+"/absent");
    QApplication::setAttribute(Qt::AA_DontUseNativeDialogs);
    QApplication app(argc,argv);
    app.setApplicationVersion("12.34.56");
    if (app.arguments().value(1)=="--cancel-check" &&
            QFile::exists(app.applicationDirPath()+"/.aeolian-test"))
        return testCancelCheck();
    app.setWindowIcon(QIcon(":/assets/aeolian.svg"));
    app.setOrganizationName("AeolianTest");
    if (!QFile(tmp.path()+"/.aeolian-test").open(QIODevice::WriteOnly)) return 2;
    if (QProcess::execute("/usr/bin/python3",{"-I","-B",app.arguments().at(1),"--bulk"})!=0) return 3;
    Client client;
    MainWindow window(&client);
    window.resize(1060,684);
    window.show();
    auto *list=window.findChild<QListWidget*>("messages");
    auto *body=window.findChild<QTextEdit*>();
    auto *subject=window.findChild<QLabel*>("subject");
    auto *search=window.findChild<QLineEdit*>();
    if (!list || !search || !body || !subject || !QTest::qWaitFor([&]{return list->count()==7;},4000)) return 4;
    list->setCurrentRow(0);
    if (!QTest::qWaitFor([&]{return body->toPlainText().contains("书脊");},3000)) return 5;
    list->setFocus();
    if (!QTest::qWaitFor([&]{return body->isVisible() && subject->text().contains("沿岸");},3000)) return 5;
    if (!testHistory(window, body)) return 39;
    if (app.arguments().size()>2 && !window.grab().save(app.arguments().at(2))) return 6;
    search->setText("灯塔");
    if (!QTest::qWaitFor([&]{return list->count()==1;},3000)) return 7;
    list->setCurrentRow(0);
    if (!QTest::qWaitFor([&]{return body->toPlainText().contains("灯塔");},3000)) return 8;
    window.resize(430,620);
    if (!QTest::qWaitFor([&]{return !list->isVisible() && body->isVisible();},3000)) return 9;
    window.resize(1060,684);
    if (int step=testUnread(window,list,body,search,app.arguments().value(3))) {
        qWarning("Unread/selection UI test failed at step %d",step);
        return step;
    }
    if (!testFlagRefresh(client,window,list)) return 36;
    bool hasPop=false;
    QTimer::singleShot(0,&window,[&]{
        if (auto *d=qobject_cast<QDialog*>(app.activeModalWidget())) {
            hasPop=QTest::qWaitFor([&]{
                for (auto *box:d->findChildren<QComboBox*>())
                    if (box->currentText().contains("POP3") || box->currentText().contains("lin@example.test"))
                        return true;
                return false;
            },3000);
            d->reject();
        }
    });
    window.composeMail();
    if (!hasPop) return 10;
    if (!testSyncProgress(client, window)) return 31;
    if (!testMergeFlags(client)) return 37;
    if (!testMailExports(window,list,body,QDir(tmp.path()))) return 38;
    if (!testReplyComposer(client,window)) return 40;
    return runCancelCheck(QDir(tmp.path()));
}
