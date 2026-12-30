// SPDX-FileCopyrightText: 2026 Aeolian contributors
// SPDX-License-Identifier: GPL-3.0-or-later
#pragma once

#include <QString>

struct ReaderText {
    QString reply;
    QString history;
};

// Presentation only. The cache, EML exports and reply composer keep their
// original text, even if a mail provider flattened its quoted headers.
ReaderText separateReply(QString text);
