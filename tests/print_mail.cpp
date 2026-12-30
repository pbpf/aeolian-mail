// SPDX-FileCopyrightText: 2026 Aeolian contributors
// SPDX-License-Identifier: GPL-3.0-or-later
#include "client.h"
#include "mailprint.h"
#include <QApplication>
#include <QCheckBox>
#include <QComboBox>
#include <QDoubleSpinBox>
#include <QFileDialog>
#include <QRegularExpression>
#include <QProcess>
#include <QPushButton>
#include <QSpinBox>
#include <QStandardPaths>
#include <QTemporaryDir>
#include <QTest>
#include <QTimer>

static bool checkPdf(const QString &path, int pages, const QStringList &expected, bool list)
{
    QFile file(path);
    if (!file.open(QIODevice::ReadOnly) || !file.read(6).startsWith("%PDF-")) return false;
    if (QStandardPaths::findExecutable("pdftotext").isEmpty()) return true;
    QProcess extract;
    extract.start("pdftotext", {"-layout", path, "-"});
    if (!extract.waitForFinished(5000) || extract.exitCode()) return false;
    auto text = QString::fromUtf8(extract.readAllStandardOutput());
    if (text.count('\f') != pages || text.contains("private") || text.contains("agenda.csv") != list)
        return false;
    text.remove(QRegularExpression("\\s"));
    for (const auto &value : expected) {
        if (!text.contains(value)) {
            qWarning() << "PDF text missing:" << value;
            return false;
        }
    }
    return true;
}

static bool checkSpacing(const QString &path)
{
    QString body;
    QStringList markers;
    for (int i = 0; i < 180; ++i) {
        markers << QString("Row%1.").arg(i);
        body += markers.last() + " " + QString("Sample text ").repeated(i % 3 ? 1 : 18);
        body += i % 2 ? "\n" : "\n\n\n";
    }
    const QJsonObject mail{{"body", body}};
    const MailPrintOptions tight{QPageSize::A4, false, 11, true, 1.0, 0, 10, true};
    const MailPrintDocument doc(mail, tight);
    if (doc.pageCount() < 2 || !doc.savePdf(path) ||
        !checkPdf(path, doc.pageCount(), markers, false)) return false;

    // Vary one control at a time without relying on any particular system font.
    auto morePages = [&](const MailPrintOptions &o) {
        return MailPrintDocument(mail, o).pageCount() > doc.pageCount();
    };
    auto lines = tight, paragraphs = tight, margins = tight, blanks = tight;
    lines.lineSpacing = 2.0;
    paragraphs.paragraphSpacing = 24;
    margins.marginMm = 28;
    blanks.compactBlankLines = false;
    return morePages(lines) && morePages(paragraphs) && morePages(margins) && morePages(blanks);
}

static bool checkPresets(QDialog *dialog)
{
    auto *compact = dialog->findChild<QPushButton*>("printCompact");
    auto *standard = dialog->findChild<QPushButton*>("printStandard");
    auto *loose = dialog->findChild<QPushButton*>("printLoose");
    auto *lines = dialog->findChild<QDoubleSpinBox*>("printLineSpacing");
    auto *paragraphs = dialog->findChild<QSpinBox*>("printParagraphSpacing");
    auto *margin = dialog->findChild<QSpinBox*>("printMargin");
    auto *blanks = dialog->findChild<QCheckBox*>("printCompactBlanks");
    if (!compact || !standard || !loose || !lines || !paragraphs || !margin || !blanks) return false;
    loose->click();
    if (!loose->isChecked()) return false;
    compact->click();
    if (!compact->isChecked() || lines->value() != 1.0 || paragraphs->value() != 0 ||
        margin->value() != 10 || !blanks->isChecked()) return false;
    paragraphs->setValue(17);
    if (compact->isChecked() || standard->isChecked() || loose->isChecked()) return false;
    standard->click();
    return standard->isChecked() && lines->value() == 1.25 && paragraphs->value() == 3 &&
           margin->value() == 17 && !blanks->isChecked();
}

int main(int argc, char **argv)
{
    QTemporaryDir home;
    if (!home.isValid()) return 1;
    for (const char *key : {"XDG_CONFIG_HOME","XDG_DATA_HOME","XDG_CACHE_HOME","XDG_RUNTIME_DIR","HOME"})
        qputenv(key,home.path().toUtf8());
    qputenv("QT_QPA_PLATFORM","offscreen");
    qputenv("QT_QPA_PLATFORMTHEME","generic");
    qputenv("DBUS_SESSION_BUS_ADDRESS","unix:path="+home.path().toUtf8()+"/absent");
    QApplication::setAttribute(Qt::AA_DontUseNativeDialogs);
    QApplication app(argc,argv);
    const bool samples = app.arguments().size() == 3;
    const QDir output(samples ? app.arguments().at(2) : home.path());
    QString path = samples ? app.arguments().at(1) : home.filePath("sample.eml");
    if (!samples) {
        QFile eml(path);
        if (!eml.open(QIODevice::WriteOnly)) return 2;
        eml.write("From: reader@example.test\r\nTo: editor@example.test\r\n"
                  "Subject: Meeting\r\nContent-Type: multipart/mixed; boundary=mail\r\n\r\n"
                  "--mail\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n"
                  "周五读书会\r\n\r\n> 已经收到\r\n--mail\r\nContent-Type: text/csv\r\n"
                  "Content-Disposition: attachment; filename=agenda.csv\r\n\r\n"
                  "private\r\n--mail--\r\n");
    }
    Client client;
    QJsonObject message;
    client.request("printMail", {{"path", path}}, &app, [&](QJsonObject result){
        message = result["message"].toObject();
        message["printMode"] = result["mode"];
    });
    if (!QTest::qWaitFor([&]{return !message.isEmpty();}, 5000) || message["printMode"] != "file"
        || QFile::exists(home.filePath("aeolian/mail.sqlite3"))) return 3;
    MailPrintDocument doc(message, {});
    if (doc.pageCount() != 1 || doc.size().width() >= doc.size().height()) return 4;
    const QString pdf = output.filePath("sample.pdf");
    bool captured = false;
    QTimer::singleShot(100, &app, [&]{
        auto *dialog = qobject_cast<QDialog*>(app.activeModalWidget());
        if (!dialog) return;
        auto *save = dialog->findChild<QPushButton*>("savePdf");
        if (!save) return dialog->reject();
        if (samples) dialog->resize(890, 734);
        captured = !samples || dialog->grab().save(output.filePath("print.png"));
        QTimer::singleShot(20, dialog, [&]{
            if (auto *picker = qobject_cast<QFileDialog*>(app.activeModalWidget())) {
                picker->setDirectory(output);
                picker->setFocus();
                picker->selectFile("sample");
                static_cast<QDialog*>(picker)->accept();
            }
        });
        save->click();
    });
    if (!printMailPdf(nullptr, message) || !captured ||
        !checkPdf(pdf, 1, {"周五读书会"}, true)) return 5;

    message["body"] = QString("BEGIN\n") + QString("长段落夹杂 English 和中文，换行后也应保持顺序。").repeated(100)
        + "\nhttps://example.test/" + QString(350,'a') + "\nEND";
    message["cc"] = QString("team@example.test, ").repeated(12) + "last@example.test";
    const MailPrintOptions options{QPageSize::Letter, true, 13, false};
    MailPrintDocument longMail(message, options);
    const auto full = output.filePath("pages.pdf");
    if (longMail.pageCount() < 2 || longMail.size().width() <= longMail.size().height()
        || !longMail.savePdf(full) || !checkPdf(full, longMail.pageCount(),
            {"BEGIN","last@example.test",QString(350,'a'),"END"}, false)) return 6;
    if (!QFile::link(full, home.filePath("link.pdf")) || doc.savePdf(home.filePath("link.pdf"))
        || doc.savePdf(home.path()) || doc.savePdf(home.filePath("missing/dir.pdf"))) return 7;
    if (!checkSpacing(home.filePath("spacing.pdf"))) return 11;
    bool changed = false;
    QTimer::singleShot(10, &app, [&]{
        auto *dialog = qobject_cast<QDialog*>(app.activeModalWidget());
        if (!dialog) return;
        if (!checkPresets(dialog)) return dialog->reject();
        for (auto *box : dialog->findChildren<QComboBox*>()) box->setCurrentIndex(box->count()-1);
        for (auto *check : dialog->findChildren<QCheckBox*>()) check->click();
        for (auto *button : dialog->findChildren<QPushButton*>()) {
            if (button->text()=="下一页" && button->isEnabled()) {
                button->click();
                changed = true;
            }
        }
        dialog->reject();
    });
    if (printMailPdf(nullptr, message) || !changed) return 8;

    // A pasted encoded block should not require a fresh search for the next
    // word boundary on every line. The CTest time limit guards this case.
    const MailPrintDocument block({{"body", QString(1024 * 1024, 'A')}}, {});
    if (block.pageCount() < 2) return 10;

    // Exercise both standalone startup modes without D-Bus or an account.
    int previews = 0;
    QTimer inspect;
    QObject::connect(&inspect, &QTimer::timeout, &app, [&]{
        auto *dialog = qobject_cast<QDialog*>(app.activeModalWidget());
        if (!dialog) return;
        if (dialog->objectName()=="openEmlDialog") {
            auto *picker = qobject_cast<QFileDialog*>(dialog);
            picker->setDirectory(QFileInfo(path).dir());
            picker->setFocus();
            picker->selectFile(QFileInfo(path).fileName());
            dialog->accept();
        } else if (dialog->objectName()=="mailPrintDialog") {
            ++previews;
            dialog->reject();
        }
    });
    inspect.start(20);
    if (printLocalMail(app, {path}) || printLocalMail(app, {}) || previews != 2 ||
        QFile::exists(home.filePath("aeolian/mail.sqlite3"))) return 9;
    return 0;
}
