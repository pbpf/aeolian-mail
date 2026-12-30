// SPDX-FileCopyrightText: 2026 Aeolian contributors
// SPDX-License-Identifier: GPL-3.0-or-later
#include "readertext.h"

#include <QMap>
#include <QRegularExpression>

namespace {
enum class Field { Sender, Recipient, Date, Copy, Subject };

Field fieldType(const QRegularExpressionMatch &match)
{
    if (match.hasCaptured("sender")) return Field::Sender;
    if (match.hasCaptured("recipient")) return Field::Recipient;
    if (match.hasCaptured("date")) return Field::Date;
    if (match.hasCaptured("subject")) return Field::Subject;
    return Field::Copy;
}
}

ReaderText separateReply(QString text)
{
    text.replace("\r\n", "\n").replace('\r', '\n');
    const QStringView content(text);
    // A boundary gets a blank separator. A field inside the quoted header
    // gets a line break, even if a previous version cached it inline.
    QMap<qsizetype, int> breaks;
    qsizetype firstQuote = text.size();
    const auto markQuote = [&](qsizetype at) {
        firstQuote = qMin(firstQuote, at);
        breaks[at] = 2;
    };

    static const QRegularExpression divider(QStringLiteral(
        R"((?im)^[ \t]*[-_]{2,}[ \t]*(?:Original Message|Forwarded Message|原始邮件|原始郵件|原邮件|转发邮件)[ \t]*[-_]*[ \t]*$)"));
    for (const auto &match : divider.globalMatch(text))
        markQuote(match.capturedStart());
    static const QRegularExpression attribution(QStringLiteral(
        R"((?im)(?:^[ \t]*On[ \t]+(?=[^\n]{1,240}(?:\b\d{4}\b|@))[^\n]{1,300}?\bwrote[ \t]*[:：]|在[ \t]*\d{4}[-/年]\d{1,2}[-/月]\d{1,2}[^\n]{0,220}?写[道到][ \t]*[:：]))"));
    for (const auto &match : attribution.globalMatch(text)) {
        markQuote(match.capturedStart());
        if (match.capturedEnd() < text.size())
            breaks[match.capturedEnd()] = qMax(1, breaks.value(match.capturedEnd()));
    }

    static const QRegularExpression field(QStringLiteral(
        R"((?i)(?:(?<sender>\bFrom|发件人|寄件者|寄件人)|(?<recipient>\bTo|收件人|收件者)|(?<date>\bSent|\bDate|发送时间|發送時間|日期)|(?<copy>\bCc|抄送人?|副本)|(?<subject>\bSubject|主题|主旨|主題))[ \t\x{00A0}]*[:：])"));
    QList<QRegularExpressionMatch> fields;
    for (auto match : field.globalMatch(text)) fields.append(std::move(match));
    for (qsizetype i = 0; i + 2 < fields.size(); ++i) {
        if (fieldType(fields[i]) != Field::Sender) continue;
        const auto start = fields[i].capturedStart();
        const auto line = start == 0 ? 0 : text.lastIndexOf(u'\n', start - 1) + 1;
        const auto value = content.mid(fields[i].capturedEnd(), fields[i+1].capturedStart() - fields[i].capturedEnd());
        if (value.trimmed().isEmpty() ||
            (!content.mid(line, start-line).trimmed().isEmpty() && !value.contains(u'@')))
            continue;
        bool recipient = false;
        for (qsizetype j = i+1; j < fields.size() && fields[j].capturedStart() - start <= 600; ++j) {
            const auto type = fieldType(fields[j]);
            if (type == Field::Sender) break;
            if (type == Field::Recipient) recipient = true;
            if (type != Field::Subject) continue;
            if (recipient) {
                markQuote(start);
                for (auto fieldIndex = i+1; fieldIndex <= j; ++fieldIndex) {
                    const auto at = fields[fieldIndex].capturedStart();
                    breaks[at] = qMax(1, breaks.value(at));
                }
            }
            break;
        }
    }

    if (firstQuote == text.size()) {
        // A trailing run of conventional '>' quotes is safe to fold.
        // Inline answers between quoted paragraphs stay in the reply.
        qsizetype end = text.size();
        qsizetype quote = end;
        while (end > 0) {
            const auto start = end == 1 ? 0 : text.lastIndexOf(u'\n', end-2) + 1;
            const auto line = content.mid(start, end-start).trimmed();
            if (line.startsWith(u'>')) quote = start;
            else if (!line.isEmpty()) break;
            end = start;
        }
        if (quote < text.size() && !content.first(quote).trimmed().isEmpty())
            return {content.first(quote).toString().trimmed(), content.sliced(quote).toString().trimmed()};
        return {std::move(text), {}};
    }

    ReaderText result;
    result.reply = content.first(firstQuote).toString().trimmed();
    qsizetype offset = firstQuote;
    for (auto it = breaks.cbegin(); it != breaks.cend(); ++it) {
        if (it.key() <= firstQuote) continue;
        const auto part = content.mid(offset, it.key() - offset).trimmed();
        if (!part.isEmpty()) result.history += part;
        if (!result.history.endsWith(u'\n')) result.history += QString(it.value(), u'\n');
        offset = it.key();
    }
    result.history += content.sliced(offset).trimmed();
    return result;
}
