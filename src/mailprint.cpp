// SPDX-FileCopyrightText: 2026 Aeolian contributors
// SPDX-License-Identifier: GPL-3.0-or-later
#include "mailprint.h"

#include <QDateTime>
#include <QFileDialog>
#include <QJsonArray>
#include <QMessageBox>
#include <QPainter>
#include <QPdfWriter>
#include <QPushButton>
#include <QRegularExpression>
#include <QSaveFile>
#include <QStandardPaths>
#include <QTextLayout>
#include <deque>

namespace {
constexpr int resolution = 144;
constexpr int pixelsPerPoint = resolution / 72;
constexpr int maxPages = 2000;
const QColor ink("#182638"), bodyColor("#233143"), muted("#53677d"), blue("#225ab4"), rule("#cbd5df");

QFont face(int points, bool bold = false)
{
    QFont font;
    font.setFamilies({"WenQuanYi Micro Hei", "Noto Sans CJK SC", "sans-serif"});
    font.setPixelSize(points * pixelsPerPoint);
    font.setWeight(bold ? QFont::Bold : QFont::Normal);
    font.setHintingPreference(QFont::PreferNoHinting);
    return font;
}

QString subjectOf(const QJsonObject &message)
{
    const auto title = message["subject"].toString().simplified();
    return title.isEmpty() ? QStringLiteral("（无主题）") : title;
}

QString suggestedName(const QJsonObject &message, const QString &extension)
{
    QString name = subjectOf(message);
    name.replace(QRegularExpression(R"rx([/\\:*?"<>|\p{Cc}\p{Cf}])rx"), "_");
    name.remove(QRegularExpression(R"(^[. ]+|[. ]+$)"));
    if (name.endsWith("." + extension, Qt::CaseInsensitive)) name.chop(extension.size() + 1);
    name.truncate(60);
    if (!name.isEmpty() && name.back().isHighSurrogate()) name.chop(1);
    return (name.isEmpty() ? QStringLiteral("邮件") : name) + "." + extension;
}

bool validTarget(const QFileInfo &file, const QJsonArray &attachments)
{
    const auto dir = file.dir().canonicalPath();
    if (dir.isEmpty() || file.isSymLink() || (file.exists() && !file.isFile())) return false;
    const auto base = QStandardPaths::writableLocation(QStandardPaths::GenericDataLocation);
    for (const auto &name : {"/aeolian", "/qingyou"}) {
        const auto root = QDir(base + name).canonicalPath();
        if (!root.isEmpty() && (dir == root || dir.startsWith(root + "/"))) return false;
    }
    for (const auto &item : attachments) {
        const auto path = item.toObject()["path"].toString();
        if (!path.isEmpty() && QFileInfo(path) == file) return false;
    }
    return true;
}
}

QString selectMailFile(QWidget *parent)
{
    QFileDialog dialog(parent, "打印本地 EML", {}, "邮件文件 (*.eml *.EML)");
    dialog.setObjectName("openEmlDialog");
    dialog.setFileMode(QFileDialog::ExistingFile);
    dialog.setSupportedSchemes({"file"});
    return dialog.exec() == QDialog::Accepted ? dialog.selectedFiles().value(0) : QString();
}

QString mailExportPath(QWidget *parent, const QJsonObject &message, const QString &extension)
{
    const bool pdf = extension == "pdf";
    auto folder = QStandardPaths::writableLocation(QStandardPaths::DownloadLocation);
    if (folder.isEmpty() || !QDir(folder).exists()) folder = QDir::homePath();
    QFileDialog dialog(parent, pdf ? "保存为 PDF" : "导出 EML",
                       QDir(folder).filePath(suggestedName(message, extension)),
                       pdf ? "PDF 文档 (*.pdf)" : "邮件文件 (*.eml)");
    dialog.setObjectName("mailSaveDialog");
    dialog.setAcceptMode(QFileDialog::AcceptSave);
    dialog.setDefaultSuffix(extension);
    dialog.setSupportedSchemes({"file"});
    // Confirm the actual destination after adding a missing suffix.
    dialog.setOption(QFileDialog::DontConfirmOverwrite);
    while (dialog.exec() == QDialog::Accepted) {
        auto path = dialog.selectedFiles().value(0);
        if (path.isEmpty()) break;
        if (!path.endsWith("." + extension, Qt::CaseInsensitive)) path += "." + extension;
        const QFileInfo file(path);
        if (!validTarget(file, message["attachments"].toArray())
            || !validTarget(file, message["protectedAttachments"].toArray())) {
            QMessageBox::warning(parent, "无法保存", "请选择邮件数据目录以外的普通文件，并避开原附件。");
            continue;
        }
        if (file.exists()) {
            QMessageBox ask(QMessageBox::Question, "替换文件", {}, QMessageBox::NoButton, parent);
            ask.setTextFormat(Qt::PlainText);
            ask.setText("文件已存在，确认替换吗？\n" + file.absoluteFilePath());
            auto *replace = ask.addButton("替换", QMessageBox::AcceptRole);
            ask.setDefaultButton(ask.addButton("取消", QMessageBox::RejectRole));
            ask.exec();
            if (ask.clickedButton() != replace) continue;
        }
        return file.absoluteFilePath();
    }
    return {};
}

struct MailPrintDocument::Data {
    QPageLayout paper;
    QSize size;
    QString title, date, sender;
    struct Line {
        QTextLine text;
        QPointF position;
        QColor color;
        bool quote;
    };
    struct Page {
        QList<Line> lines;
        QList<qreal> rules;
    };
    // QTextLine borrows its backing layout. Keep each paragraph at a stable address.
    std::deque<QTextLayout> paragraphs;
    QList<Page> pages;
    int margin = 0;
    qreal y = 0;
    int top() const { return margin + 53; }
    int footer() const { return size.height() - margin - 40; }
    int width() const { return size.width() - margin * 2; }
    int end() const { return footer() - 32; }

    bool room(qreal height)
    {
        if (y + height <= end()) return true;
        if (pages.size() >= maxPages) return false;
        pages.append(Page{});
        y = top();
        return true;
    }

    // Plain text only. No resource loading or interpretation of markup.
    bool paragraph(const QString &text, const QFont &font, QColor color, int indent = 0,
                   const QString &label = {}, bool quote = false, qreal lineSpacing = 0)
    {
        if (text.isEmpty()) return true;
        auto &layout = paragraphs.emplace_back(text, font);
        QTextOption options;
        // A very long token (e.g. pasted base64) otherwise causes Qt to scan
        // the entire remaining token for a word boundary on every line.
        static const QRegularExpression longToken("[!-~]{1024}");
        const bool continuous = text.size() >= 1024 && text.contains(longToken);
        options.setWrapMode(continuous ? QTextOption::WrapAnywhere :
                                        QTextOption::WrapAtWordBoundaryOrAnywhere);
        options.setTabStopDistance(font.pixelSize() * 2);
        layout.setTextOption(options);
        layout.setCacheEnabled(true);
        layout.beginLayout();
        for (;;) {
            QTextLine line = layout.createLine();
            if (!line.isValid()) break;
            line.setLineWidth(width() - indent);
            // Respect fallback font metrics, even at single spacing. The subject,
            // address rows and attachment list keep their own typography.
            const qreal height = lineSpacing > 0 ? line.height() * lineSpacing :
                                                   qMax(line.height(), font.pixelSize() * 1.62);
            const bool first = line.textStart() == 0;
            const bool more = line.textStart() + line.textLength() < text.size();
            if (!room(first && more ? height * 2 : height)) {
                layout.endLayout();
                return false;
            }
            if (first && !label.isEmpty()) {
                auto &field = paragraphs.emplace_back(label, face(10));
                field.beginLayout();
                auto key = field.createLine();
                key.setLineWidth(indent);
                field.endLayout();
                pages.last().lines.append({key, {qreal(margin), y}, muted, false});
            }
            pages.last().lines.append({line, {qreal(margin + indent), y}, color, quote});
            y += height;
        }
        layout.endLayout();
        return true;
    }

    bool compose(const QJsonObject &m, const MailPrintOptions &options)
    {
        paper = QPageLayout(QPageSize(options.paper),
                            options.landscape ? QPageLayout::Landscape : QPageLayout::Portrait, {});
        paper.setMode(QPageLayout::FullPageMode);
        size = paper.fullRectPixels(resolution).size();
        margin = qRound(qBound(8, options.marginMm, 28) * resolution / 25.4);
        y = top();
        pages.append(Page{});
        title = subjectOf(m);
        if (const auto stamp = m["timestamp"].toInteger())
            date = QDateTime::fromSecsSinceEpoch(stamp).toString("yyyy 年 M 月 d 日   HH:mm");
        sender = m["sender"].toString().simplified();
        const auto email = m["senderEmail"].toString().simplified();
        if (sender.isEmpty()) sender = email;
        else if (!email.isEmpty() && email != sender) sender += "  <" + email + ">";
        if (sender.isEmpty()) sender = "未知发件人";
        if (!paragraph(title, face(18, true), ink)) return false;
        y += 17;
        const auto field = [&](const QString &label, const QString &value) {
            return paragraph(value, face(10), bodyColor, 100, label);
        };
        if (!field("发件人", sender) || !field("收件人", m["recipients"].toString().simplified())
            || !field("抄送", m["cc"].toString().simplified())) return false;
        y += 29;
        if (y < end() - 84) pages.last().rules.append(y);
        y += 24;

        QString body = m["body"].toString();
        body.replace("\r\n", "\n").replace('\r', '\n');
        const auto font = face(options.points);
        const qreal spacing = qBound(1.0, options.lineSpacing, 2.0);
        const int gap = qBound(0, options.paragraphSpacing, 24) * pixelsPerPoint;
        if (body.trimmed().isEmpty()) body = "（无正文）";
        bool hasParagraph = false;
        int blankLines = 0;
        for (const auto part : QStringView(body).tokenize(u'\n')) {
            if (part.trimmed().isEmpty()) {
                ++blankLines;
                continue;
            }
            // Apply gaps only between paragraphs, never at a page boundary or
            // between visual lines that were wrapped by QTextLayout.
            if (hasParagraph) {
                y += gap;
                if (blankLines)
                    y += options.compactBlankLines ? 3 * pixelsPerPoint : blankLines * font.pixelSize() * 0.75;
            }
            blankLines = 0;
            hasParagraph = true;
            const bool quote = part.startsWith(u'>');
            if (!paragraph(part.toString(), font, quote ? muted : bodyColor, quote ? 22 : 0, {}, quote, spacing))
                return false;
        }

        const auto items = m["attachments"].toArray();
        if (options.attachments && !items.isEmpty()) {
            y += 38;
            if (!room(140)) return false;
            pages.last().rules.append(y);
            y += 21;
            if (!paragraph(QString("附件清单  ·  %1 件").arg(items.size()), face(10, true), ink))
                return false;
            y += 9;
            int n = 0;
            for (const auto &item : items) {
                auto name = item.toObject()["name"].toString().replace('\\', '/').section('/', -1).simplified();
                if (name.isEmpty()) name = "未命名附件";
                const auto bytes = item.toObject()["size"].toInteger(-1);
                if (bytes >= 0)
                    name += "     " + QLocale(QLocale::Chinese).formattedDataSize(bytes, 1, QLocale::DataSizeTraditionalFormat);
                if (!paragraph(name, face(10), muted, 62, QString::number(++n) + ".")) return false;
            }
        }
        return true;
    }
};

MailPrintDocument::MailPrintDocument(const QJsonObject &message, const MailPrintOptions &options)
    : data(std::make_unique<Data>())
{
    if (!data->compose(message, options)) data->pages.clear();
}

MailPrintDocument::~MailPrintDocument() = default;
int MailPrintDocument::pageCount() const { return data->pages.size(); }
QSize MailPrintDocument::size() const { return data->size; }

void MailPrintDocument::paintPage(QPainter &p, int page, const QRectF &target) const
{
    if (page < 0 || page >= pageCount()) return;
    p.save();
    p.translate(target.topLeft());
    p.scale(target.width() / size().width(), target.height() / size().height());
    p.setRenderHint(QPainter::Antialiasing);
    p.setRenderHint(QPainter::TextAntialiasing);
    p.fillRect(QRect(QPoint(), size()), Qt::white);
    const int width = data->width();
    const int margin = data->margin;
    const int foot = data->footer();
    const QRect header(margin, margin - 9, width, 40);
    p.setFont(face(9));
    const auto fit = [&](const QString &text) {
        return QFontMetricsF(p.font()).elidedText(text, Qt::ElideRight, width - 310);
    };
    p.setPen(blue);
    if (page == 0) {
        p.setPen(QPen(blue, 2.5, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
        p.save();
        p.translate(margin, margin);
        p.drawRoundedRect(QRectF(1, 1, 28, 20), 3, 3);
        p.drawPolyline(QPolygonF{{2, 3}, {15, 13}, {28, 3}});
        p.restore();
        p.drawText(header.adjusted(42, 0, 0, 0), Qt::AlignVCenter, "电子邮件");
    } else {
        p.drawText(header, Qt::AlignVCenter, fit(data->title));
    }
    p.setPen(muted);
    p.drawText(header, Qt::AlignRight | Qt::AlignVCenter, data->date);
    const auto &sheet = data->pages.at(page);
    for (const auto &line : sheet.lines) {
        if (line.quote) p.fillRect(QRectF(margin, line.position.y(), 4, line.text.height()), rule);
        p.setPen(line.color);
        line.text.draw(&p, line.position);
    }
    p.setPen(QPen(rule, 1.5));
    for (const auto y : sheet.rules) p.drawLine(QLineF(margin, y, margin + width, y));
    p.drawLine(margin, foot, margin + width, foot);
    p.setFont(face(9));
    p.setPen(muted);
    const QRect footer(margin, foot + 10, width, 40);
    p.drawText(footer, Qt::AlignVCenter, fit(data->sender));
    p.drawText(footer, Qt::AlignRight | Qt::AlignVCenter,
               QString("第 %1 页   /   共 %2 页").arg(page+1).arg(pageCount()));
    p.restore();
}

bool MailPrintDocument::savePdf(const QString &path) const
{
    if (!pageCount() || !path.endsWith(".pdf", Qt::CaseInsensitive) ||
        !validTarget(QFileInfo(path), {})) return false;
    QSaveFile file(path);
    if (!file.open(QIODevice::WriteOnly)) return false;
    {
        QPdfWriter writer(&file);
        writer.setResolution(resolution);
        writer.setCreator("Aeolian");
        writer.setTitle(data->title);
        if (!writer.setPageLayout(data->paper)) return false;
        QPainter p;
        if (!p.begin(&writer)) return false;
        for (int i = 0; i < pageCount(); ++i) {
            if (i && !writer.newPage()) return false;
            paintPage(p, i, QRectF(0, 0, writer.width(), writer.height()));
        }
        if (!p.end()) return false;
    }
    return file.commit();
}
