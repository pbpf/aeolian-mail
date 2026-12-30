// SPDX-FileCopyrightText: 2026 Aeolian contributors
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once
#include <QJsonObject>
#include <QPageLayout>
#include <QStringList>
#include <memory>

class QWidget;
class QApplication;
class QPainter;

struct MailPrintOptions {
    QPageSize::PageSizeId paper = QPageSize::A4;
    bool landscape = false;
    int points = 11;
    bool attachments = true;
    qreal lineSpacing = 1.25; // Multiple of the body font's natural line height.
    int paragraphSpacing = 3; // Extra points between explicit paragraphs.
    int marginMm = 17;
    bool compactBlankLines = false;
};

// Preview and PDF share the same pagination and text layout.
class MailPrintDocument {
public:
    MailPrintDocument(const QJsonObject &message, const MailPrintOptions &options);
    ~MailPrintDocument();
    int pageCount() const;
    QSize size() const;
    void paintPage(QPainter &painter, int page, const QRectF &target) const;
    bool savePdf(const QString &path) const;
private:
    struct Data;
    std::unique_ptr<Data> data;
};

QString selectMailFile(QWidget *parent);
QString mailExportPath(QWidget *parent, const QJsonObject &message, const QString &extension);
bool printMailPdf(QWidget *parent, const QJsonObject &message);
int printLocalMail(QApplication &app, const QStringList &files);
