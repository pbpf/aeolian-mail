// SPDX-FileCopyrightText: 2026 Aeolian contributors
// SPDX-License-Identifier: GPL-3.0-or-later
#include "mainwindow.h"
#include "client.h"
#include "dialogs.h"
#include "mailprint.h"
#include "readertext.h"

#include <QApplication>
#include <QCheckBox>
#include <QCloseEvent>
#include <QComboBox>
#include <QDateTime>
#include <QDir>
#include <QFileDialog>
#include <QFileInfo>
#include <QFrame>
#include <QJsonArray>
#include <QLabel>
#include <QLineEdit>
#include <QListWidget>
#include <QMenu>
#include <QMessageBox>
#include <QMouseEvent>
#include <QKeyEvent>
#include <QSet>
#include <QPainter>
#include <QPixmapCache>
#include <QPushButton>
#include <QScrollBar>
#include <QSettings>
#include <QShortcut>
#include <QStandardPaths>
#include <QStyledItemDelegate>
#include <QTextBlockFormat>
#include <QTextBlock>
#include <QTextEdit>
#include <QTextDocument>
#include <QTimer>
#include <QVBoxLayout>
#include <optional>

namespace {

struct Theme {
    bool dark = QApplication::palette().color(QPalette::Window).lightness() < 128;
    QColor paper{dark ? "#20232b" : "#ffffff"};
    QColor ink{dark ? "#f2f5fa" : "#192332"};
    QColor muted{dark ? "#aebace" : "#5c697a"};
    QColor sub{dark ? "#c7d1df" : "#495567"};
    QColor rail{dark ? "#191d24" : "#f5f7fa"};
    QColor edge{dark ? "#343b47" : "#e3e7ed"};
    QColor border{dark ? "#424957" : "#d9dfe7"};
    QColor soft{dark ? "#2a303a" : "#eef1f6"};
    QColor brand{dark ? "#94b9ff" : "#225bdc"};
    QColor fill{dark ? "#3167d8" : "#265fe2"};
    QColor wash{dark ? "#203457" : "#edf4ff"};
    QColor active{dark ? "#253c63" : "#e2ecff"};
    QColor green{dark ? "#65d2a4" : "#118157"};
    QColor warn{dark ? "#ff938b" : "#b33932"};
    QColor amber{dark ? "#f7c160" : "#ac6d0b"};
};

// These fixed paths are the same glyphs used in the approved sketch.
QIcon glyph(const QByteArray &type, const QColor &color, bool filled = false)
{
    static const QHash<QByteArray, QByteArray> paths = {
        {"search", "M20 20l-4.6-4.6 M17 10.5a6.5 6.5 0 1 1-13 0 6.5 6.5 0 1 1 13 0"},
        {"inbox", "M3 13l3-9h12l3 9v6a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z M3 13h5l1.7 3h4.6l1.7-3h5"},
        {"write", "M12 4H5Q3 4 3 6v13q0 2 2 2h13q2 0 2-2v-7 M9 12L18.5 2.5q.65-.65 1.3 0l1.7 1.7q.65.65 0 1.3L12 15l-4 1z"},
        {"star", "M12 2.7l2.95 6.1 6.75.98-4.85 4.75 1.15 6.69L12 18l-6 3.22 1.15-6.69L2.3 9.78l6.75-.98z"},
        {"draft", "M14 3H6q-2 0-2 2v14q0 2 2 2h12q2 0 2-2V9z M14 3v6h6 M8 13h8m-8 4h5"},
        {"send", "M3 8.5L21 3l-5.5 18-4.25-8.25z M11.25 12.75L21 3"},
        {"archive", "M4 8v11q0 1 1 1h14q1 0 1-1V8 M3 4h18v4H3z M10 12h4"},
        {"trash", "M3 6h18M9 6V3h6v3 M5.5 6l.9 13q.1 2 2 2h7.2q1.9 0 2-2l.9-13 M10 10v7m4-7v7"},
        {"sync", "M20 5v5h-5 M4 19v-5h5 M20 10C18 3 9 1 4.8 8M4 14c2 7 11 9 15.2 2"},
        {"cloud", "M5 18a4.5 4.5 0 0 1-.6-8.8 7.5 7.5 0 0 1 14.7 1.1A3.9 3.9 0 0 1 19 18 M8 15l3 3 5-6"},
        {"settings", "M10 3l.5-1h3l1 2.5 2 .9 2.5-.8 2 2.8-1.6 2.2.4 2.2L22 13l-.8 3.3-2.6.3-1.5 1.6.1 2.7-3.1 1.1-1.6-2.1h-2L8.7 22l-3-1.6.4-2.6-1.4-1.7-2.6-.4-.4-3.2 2.4-1.4.6-2.1L3.4 6.7l2.2-2.5 2.6.9 1.5-.7z M15.5 12a3.5 3.5 0 1 1-7 0 3.5 3.5 0 0 1 7 0"},
        {"x", "M5 5l14 14M5 19L19 5"},
        {"back", "M20 12H4m7-7-7 7 7 7"},
        {"paperclip", "M20.5 11L12 19.5a6 6 0 0 1-8.5-8.5L12 2.5A4 4 0 0 1 17.7 8.2L9 17a2 2 0 0 1-2.8-2.8L14 6.5"},
        {"reply", "M10 5l-7 6 7 6v-4c5 0 8 1 11 6-1-8-5-10-11-10z"},
        {"forward", "M14 5l7 6-7 6v-4c-5 0-8 1-11 6 1-8 5-10 11-10z"},
        {"unread", "M12 5H5q-2 0-2 2v10q0 2 2 2h14q2 0 2-2v-6M3 7l9 6 4-3M22 5a3 3 0 1 1-6 0 3 3 0 1 1 6 0"},
        {"exit", "M12 2v10M6.5 5a9 9 0 1 0 11 0"},
        {"error", "M12 8v5m0 3v.2M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0"},
        {"read", "M3 9l9-7 9 7v10q0 2-2 2H5q-2 0-2-2V9l9 6 9-6"},
        {"download", "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4"},
        {"export", "M10 4H5q-2 0-2 2v13q0 2 2 2h13q2 0 2-2v-5 M10 14L21 3m-7 0h7v7"},
        {"print", "M6 8V3h12v5 M6 17H4q-2 0-2-2v-5q0-2 2-2h16q2 0 2 2v5q0 2-2 2h-2 M6 14h12v7H6z M17 11h1"},
        {"compact", "M5 5h14M5 10h14M5 15h14M5 20h14"},
        {"comfy", "M5 5h14M5 12h14M5 19h14"},
        {"add", "M4 12h16M12 4v16"},
        {"restore", "M9 5l-5 5 5 5M4 10h10a5 5 0 0 1 0 10H9"},
        {"next", "M4 12h16m-7-7 7 7-7 7"}
    };
    const QString key = QString("aeolian:%1:%2:%3").arg(QString::fromLatin1(type), color.name()).arg(filled);
    QPixmap pix;
    if (!QPixmapCache::find(key, &pix)) {
        const QByteArray svg = "<svg xmlns='http://www.w3.org/2000/svg' width='72' height='72' "
            "viewBox='0 0 24 24'><path fill='" + QByteArray(filled ? "#ffca57" : "none")
            + "' stroke='" + color.name().toLatin1()
            + "' stroke-width='1.7' stroke-linecap='round' stroke-linejoin='round' d='"
            + paths.value(type) + "'/></svg>";
        pix.loadFromData(svg, "SVG");
        QPixmapCache::insert(key, pix);
    }
    return QIcon(pix);
}

QFont fontFor(int size, bool bold = false)
{
    QFont font = QApplication::font();
    font.setPixelSize(size);
    font.setWeight(bold ? QFont::Bold : QFont::Normal);
    return font;
}

struct Folder { QString id, title; QByteArray image; };
const Folder folders[] = {{"inbox","收件箱","inbox"}, {"starred","星标邮件","star"},
                          {"drafts","草稿箱","draft"}, {"sent","已发送","send"},
                          {"archive","归档","archive"}, {"trash","已删除","trash"}};

QString dateLabel(qint64 seconds, bool full = false)
{
    if (seconds <= 0)
        return {};
    const auto dt = QDateTime::fromSecsSinceEpoch(seconds);
    auto today = QDate::currentDate();
    if (dt.date() == today)
        return (full ? QStringLiteral("今天 ") : QString()) + dt.toString("HH:mm");
    if (!full && dt.date() == today.addDays(-1))
        return QStringLiteral("昨天");
    return dt.toString(full ? "yyyy-MM-dd HH:mm" : "MM-dd");
}

QString subjectOf(const QJsonObject &m)
{
    auto subject = m["subject"].toString().simplified();
    return subject.isEmpty() ? QStringLiteral("（无主题）") : subject;
}

QString senderOf(const QJsonObject &m, bool forList = false)
{
    auto name = m["sender"].toString().simplified();
    if (name.isEmpty())
        name = m["senderEmail"].toString();
    if (forList && (m["folder"] == "sent" || m["folder"] == "drafts"))
        name = "至 " + m["recipients"].toString().simplified();
    return name.trimmed().isEmpty() ? QStringLiteral("未知发件人") : name;
}

class RailButton final : public QAbstractButton
{
public:
    RailButton(const Theme &theme, QByteArray image, const QString &name, QWidget *parent)
        : QAbstractButton(parent), colors(theme), symbol(image)
    {
        setText(name);
        setAccessibleName(name);
        setToolTip(name);
        setFixedHeight(39);
        setSizePolicy(QSizePolicy::Expanding, QSizePolicy::Fixed);
        setFocusPolicy(Qt::StrongFocus);
    }
    void setCount(int n)
    {
        count = n;
        setAccessibleName(count ? text() + QStringLiteral(" %1").arg(count) : text());
        update();
    }
    QSize sizeHint() const override { return QSize(44, 39); }
private:
    const Theme &colors;
    QByteArray symbol;
    int count = 0;

    void paintEvent(QPaintEvent *) override
    {
        QPainter p(this);
        p.setRenderHint(QPainter::Antialiasing);
        const bool write = symbol == "write";
        const bool hover = underMouse() || isDown();
        const bool slim = width() < 105;
        QColor fg = write ? QColor(Qt::white) : isChecked() ? colors.brand : colors.sub;
        QColor bg = write ? (hover ? colors.fill.darker(114) : colors.fill) :
                    isChecked() ? colors.active : hover ? colors.soft : QColor(Qt::transparent);
        if (!isEnabled())
            p.setOpacity(.45);
        p.setPen(hasFocus() ? QPen(colors.brand, 1) : QPen(Qt::NoPen));
        p.setBrush(bg);
        p.drawRoundedRect(rect().adjusted(1, 1, -1, -1), 7, 7);
        const int x = slim ? (width() - 18) / 2 : write ? (width() - 68) / 2 : 10;
        glyph(symbol, fg).paint(&p, x, 10, 18, 18);
        p.setPen(fg);
        if (!slim) {
            p.setFont(fontFor(14, isChecked()));
            p.drawText(QRect(x + 27, 0, width() - x - 27, height()),
                       Qt::AlignVCenter | Qt::AlignLeft, text());
        }
        if (count) {
            p.setFont(fontFor(slim ? 10 : 12, true));
            p.drawText(rect().adjusted(0, 0, slim ? -2 : -10, 0),
                       Qt::AlignRight | (slim ? Qt::AlignTop : Qt::AlignVCenter),
                       count > 999 ? QStringLiteral("999+") : QString::number(count));
        }
    }
};

// Checking a row must not select it for reading. In particular, the normal
// currentItemChanged path automatically marks a message as read.
class MailList final : public QListWidget
{
public:
    std::function<void(QListWidgetItem *)> toggle;
    std::function<void()> checkAll;
    static constexpr int checkWidth = 32;
private:
    bool checking = false;
    bool onCheck(QMouseEvent *event) {
        auto *item = itemAt(event->position().toPoint());
        return item && item->data(Qt::CheckStateRole).isValid() &&
            event->button()==Qt::LeftButton &&
            (event->position().x()<checkWidth || event->modifiers().testFlag(Qt::ControlModifier));
    }
    void mousePressEvent(QMouseEvent *event) override {
        checking = onCheck(event);
        if (checking) {
            toggle(itemAt(event->position().toPoint()));
            event->accept();
        } else QListWidget::mousePressEvent(event);
    }
    void mouseDoubleClickEvent(QMouseEvent *event) override {
        if (onCheck(event)) { checking=true; event->accept(); }
        else QListWidget::mouseDoubleClickEvent(event);
    }
    void mouseReleaseEvent(QMouseEvent *event) override {
        if (checking) { checking=false; event->accept(); }
        else QListWidget::mouseReleaseEvent(event);
    }
    void mouseMoveEvent(QMouseEvent *event) override {
        if (!checking) QListWidget::mouseMoveEvent(event);
    }
    void keyPressEvent(QKeyEvent *event) override {
        if (event->matches(QKeySequence::SelectAll)) { checkAll(); return; }
        if (event->key()==Qt::Key_Space && currentItem() && currentItem()->data(Qt::CheckStateRole).isValid()) {
            toggle(currentItem());
            return;
        }
        QListWidget::keyPressEvent(event);
    }
};

class MailDelegate final : public QStyledItemDelegate
{
public:
    MailDelegate(const Theme &theme, const bool &compactMode, QObject *parent)
        : QStyledItemDelegate(parent), colors(theme), compact(compactMode) {}

    QSize sizeHint(const QStyleOptionViewItem &, const QModelIndex &) const override
    {
        return QSize(150, compact ? 62 : 84);
    }

    void paint(QPainter *p, const QStyleOptionViewItem &o, const QModelIndex &index) const override
    {
        const auto m = index.data(Qt::UserRole).toJsonObject();
        const auto check = index.data(Qt::CheckStateRole);
        const bool checked = check.isValid() && check.toInt()==Qt::Checked;
        const bool selected = o.state & QStyle::State_Selected;
        const bool unread = m["unread"].toBool();
        const bool star = m["starred"].toBool();
        const bool hasFiles = !m["attachments"].toArray().isEmpty();
        const auto r = o.rect;
        p->save();
        p->setRenderHint(QPainter::Antialiasing);
        p->setClipRect(r);
        p->fillRect(r, selected || checked ? colors.wash :
                    (o.state & QStyle::State_MouseOver) ? colors.rail : colors.paper);
        if (selected)
            p->fillRect(r.x(), r.y(), 3, r.height(), colors.brand);
        else
            p->fillRect(r.left()+22, r.bottom(), r.width()-37, 1, colors.edge);
        if (check.isValid()) {
            QRectF rect(r.x()+10.5, r.y()+14.5, 14, 14);
            p->setPen(QPen(checked ? colors.fill : colors.border, 1.2));
            p->setBrush(checked ? colors.fill : colors.paper);
            p->drawRoundedRect(rect,3,3);
            if (checked) {
                p->setPen(QPen(Qt::white,1.8,Qt::SolidLine,Qt::RoundCap,Qt::RoundJoin));
                p->drawPolyline(QPolygonF{rect.topLeft()+QPointF(3,7),rect.topLeft()+QPointF(6,10),
                                          rect.topLeft()+QPointF(11,4)});
            }
        }
        if (unread) {
            p->setPen(Qt::NoPen);
            p->setBrush(colors.brand);
            p->drawEllipse(QRect(r.x()+(check.isValid()?14:9), r.y()+(check.isValid()?40:18), 7, 7));
        }
        const int left = r.left()+(check.isValid()?MailList::checkWidth+1:22), right = r.right()-13;
        auto line = [&](const QString &str, int offset, int end, QColor color, QFont font) {
            p->setFont(font);
            p->setPen(color);
            p->drawText(QRect(left, r.top()+offset, end-left, 21),
                        Qt::AlignVCenter | Qt::AlignLeft,
                        QFontMetrics(font).elidedText(str, Qt::ElideRight, end-left));
        };
        auto date = dateLabel(m["timestamp"].toInteger());
        p->setPen(colors.muted);
        p->setFont(fontFor(12));
        p->drawText(QRect(left, r.top()+11, right-left, 21),
                    Qt::AlignVCenter | Qt::AlignRight, date);
        int end = right - p->fontMetrics().horizontalAdvance(date) - 8;
        if (star || hasFiles) {
            const auto icon = star ? glyph("star", colors.amber, true) : glyph("paperclip", colors.sub);
            icon.paint(p, end-15, r.top()+14, 15, 15);
            end -= 19;
        }
        line(senderOf(m, true), 11, end, colors.ink, fontFor(14, unread));
        line(subjectOf(m), 33, right, unread ? colors.ink : colors.sub, fontFor(13, unread));
        if (!compact)
            line(m["preview"].toString().simplified(), 54, right, colors.muted, fontFor(12));
        p->restore();
    }
private:
    const Theme &colors;
    const bool &compact;
};

class AccountPicker final : public QComboBox
{
public:
    explicit AccountPicker(const Theme &t) : colors(t) {}

protected:
    void paintEvent(QPaintEvent *) override
    {
        QPainter p(this);
        p.setRenderHint(QPainter::Antialiasing);
        p.setBrush(colors.paper);
        p.setPen(hasFocus() ? colors.brand : colors.border);
        p.drawRoundedRect(rect().adjusted(1,1,-1,-1), 7, 7);
        p.setPen(colors.ink);
        const auto area = rect().adjusted(11,0,-27,0);
        p.drawText(area, Qt::AlignVCenter | Qt::AlignLeft,
                   fontMetrics().elidedText(currentText(), Qt::ElideRight, area.width()));
        p.setPen(QPen(colors.sub, 1.5, Qt::SolidLine, Qt::RoundCap, Qt::RoundJoin));
        p.translate(width()-15, height()/2);
        p.drawPolyline(QPolygonF{{-4,-2},{0,2},{4,-2}});
    }

private:
    const Theme &colors;
};

template<typename Layout> Layout *box(QWidget *parent, int gap = 0)
{
    auto *layout = new Layout(parent);
    layout->setContentsMargins(0,0,0,0);
    layout->setSpacing(gap);
    return layout;
}

QLabel *label(const QString &txt, const QString &role = {})
{
    auto *l = new QLabel;
    l->setTextFormat(Qt::PlainText);
    l->setObjectName(role);
    l->setText(txt);
    l->setMinimumWidth(0);
    l->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Preferred);
    return l;
}

QPushButton *button(const QString &name, const QString &tip, const QString &role = "tool")
{
    auto *b = new QPushButton(name);
    b->setObjectName(role);
    b->setAccessibleName(tip);
    b->setToolTip(tip);
    b->setFixedHeight(34);
    b->setIconSize(QSize(17,17));
    if (name.isEmpty())
        b->setFixedWidth(34);
    return b;
}

void elide(QLabel *l, const QString &text)
{
    l->setToolTip(Qt::convertFromPlainText(text));
    l->setText(l->fontMetrics().elidedText(text, Qt::ElideRight, l->width()-1));
    l->setAccessibleName(text);
}

bool confirmCopy(QWidget *parent, const QString &title, const QString &question,
                 const QString &detail, const QString &action)
{
    QMessageBox box(QMessageBox::Question, title, {}, QMessageBox::NoButton, parent);
    box.setTextFormat(Qt::PlainText);
    box.setText(question);
    box.setInformativeText(detail);
    auto *yes = box.addButton(action, QMessageBox::AcceptRole);
    box.setDefaultButton(box.addButton("取消", QMessageBox::RejectRole));
    box.exec();
    return box.clickedButton() == yes;
}

bool confirmAttachments(QWidget *parent, const QJsonObject &source, bool printing)
{
    if (!source["remoteId"].toString().isEmpty() || source["attachments"].toArray().isEmpty())
        return true;
    return confirmCopy(parent, printing ? "打印为 PDF" : "导出 EML", "使用本机当前的附件重建邮件？",
                       "附件将从磁盘重新读取，内容可能与写信时不同。", printing ? "继续打印" : "继续导出");
}

// A network request can finish while the user is editing a draft or choosing a file.
// Wait for the reader to be available. Closing it drops the continuation.
void whenReaderReady(QWidget *parent, const std::function<void()> &show)
{
    if (!parent->isVisible() || qApp->property("closingAll").toBool()) return;
    if (QApplication::activeModalWidget()) {
        QTimer::singleShot(250, parent, [parent, show]{ whenReaderReady(parent, show); });
        return;
    }
    show();
}

} // namespace

struct MainWindow::Ui {
    explicit Ui(MainWindow *parent, Client *c) : w(parent), client(c) {}

    MainWindow *w;
    Client *client;
    Theme colors;
    QWidget *root, *sidebar, *column, *reader, *details, *empty, *pager, *tools, *brand;
    QVBoxLayout *nav, *content;
    QLineEdit *search;
    QAction *searchIcon;
    QComboBox *account;
    MailList *list;
    QWidget *selectionBar;
    QCheckBox *selectAll;
    QPushButton *unreadOnly, *markRead;
    QSet<QString> checkedIds;
    int matching = 0, selectionRev = 0;
    bool fetchingIds = false, marking = false;
    QTextEdit *body;
    QPushButton *historyToggle;
    ReaderText readerText;
    QString readerTextId;
    bool showHistory = true;
    QLabel *brandName, *heading, *listHint, *page, *blankTitle, *blankHint, *errorLabel;
    QLabel *subject, *avatar, *sender, *recipient, *sentAt;
    QPushButton *sync, *add, *status, *prev, *next, *back, *closeError, *setup, *density;
    QPushButton *archive, *trash, *star, *read, *reply, *forward, *file;
    QPushButton *exportEml, *printPdf, *printLocalEml;
    RailButton *write;
    QHash<QString, RailButton *> folderButtons;
    QTimer *searchDelay;
    QJsonArray accounts;
    QHash<QString, QString> syncProgress;
    QHash<QString, int> pendingToggles;
    QJsonObject message;
    QString folder = "inbox", accountId, selectedId;
    int offset = 0, stateRev = 0, listRev = 0, readRev = 0;
    static constexpr int limit = 100;
    bool hasError = false, reading = false, ready = false, loaded = false;
    bool composeWhenReady = false;
    bool compact = QSettings().value("window/compact", false).toBool();
    QString errorText;
    std::optional<QString> syncErrorAccount;

    void build();
    void buildReader();
    void theme();
    void adapt();
    void refresh();
    void updateStatus();
    void setStatus(const QString &id, const QString &text, bool error);
    void report(const QString &text, bool failed = true);
    void switchFolder(const QString &name, bool clearSearch = true);
    void loadList();
    QJsonObject filters() const;
    void resetSelection();
    void syncSelection();
    void selectResults();
    void markSelectedRead();
    void clearMessage();
    void open(const QString &id, bool external = false);
    void paintMessage(bool resetBody);
    void paintReaderText();
    void update(QJsonObject args);
    void saveFile(int index);
    void requestOutput(const QString &op, const QJsonObject &args, Client::Result done);
    void saveEml(const QString &id, const QString &path, bool textOnly = false);
    void preparePrint(const QJsonObject &args, const QJsonArray &protectedAttachments = {});
    void fileMenu();
    void syncNow();

    template<typename Func> void click(QAbstractButton *b, Func fn)
    {
        QObject::connect(b, &QAbstractButton::clicked, w, fn);
    }
    template<typename Func> void shortcut(const QKeySequence &key, Func fn)
    {
        new QShortcut(key, w, fn);
    }
};

void MainWindow::Ui::build()
{
    root = new QWidget;
    root->setObjectName("mailRoot");
    w->setCentralWidget(root);
    auto *outer = box<QVBoxLayout>(root);
    auto *bar = new QWidget;
    bar->setObjectName("topbar");
    bar->setFixedHeight(54);
    auto *top = box<QHBoxLayout>(bar);
    brand = new QWidget;
    auto *brandLine = box<QHBoxLayout>(brand, 9);
    brandLine->setContentsMargins(18,0,0,0);
    auto *mark = new QLabel;
    mark->setPixmap(client->appIcon().pixmap(QSize(28,28), w->devicePixelRatioF()));
    mark->setFixedSize(28,28);
    brandLine->addWidget(mark);
    brandName = label("风铃邮件", "brand");
    brandLine->addWidget(brandName, 1);
    top->addWidget(brand);
    search = new QLineEdit;
    search->setPlaceholderText("搜索邮件      Ctrl K");
    search->setAccessibleName("搜索当前文件夹");
    search->setClearButtonEnabled(true);
    search->setMaxLength(255);
    search->setFixedHeight(34);
    search->setMinimumWidth(90);
    search->setMaximumWidth(405);
    searchIcon = search->addAction(QIcon(), QLineEdit::LeadingPosition);
    top->addWidget(search, 4);
    top->addSpacing(12);
    top->addStretch(1);
    account = new AccountPicker(colors);
    account->setAccessibleName("切换邮箱");
    account->setSizeAdjustPolicy(QComboBox::AdjustToMinimumContentsLengthWithIcon);
    account->setMinimumWidth(95);
    account->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Fixed);
    account->setMaximumWidth(260);
    account->setFixedHeight(34);
    top->addWidget(account, 2);
    top->addSpacing(6);
    printLocalEml = button("打印本地 EML…", "打开本地 EML 文件并打印为 PDF  Ctrl+O", "printLocalEml");
    click(printLocalEml, [this]{
        const auto path = selectMailFile(w);
        if (!path.isEmpty())
            preparePrint({{"path", path}});
    });
    top->addWidget(printLocalEml);
    setup = button("设置", "邮箱与后台设置");
    click(setup, [this]{ w->showSettings(); });
    top->addWidget(setup);
    top->addSpacing(12);
    outer->addWidget(bar);

    auto *banner = new QWidget;
    banner->setObjectName("banner");
    auto *errorRow = box<QHBoxLayout>(banner, 6);
    errorRow->setContentsMargins(12,2,6,2);
    errorLabel = label({}, "errorText");
    errorLabel->setTextInteractionFlags(Qt::TextSelectableByMouse);
    errorRow->addWidget(errorLabel, 1);
    closeError = button({}, "关闭提示");
    errorRow->addWidget(closeError);
    banner->hide();
    outer->addWidget(banner);
    click(closeError, [this]{ report({}); });

    auto *row = new QHBoxLayout;
    row->setSpacing(0);
    outer->addLayout(row, 1);
    sidebar = new QWidget;
    sidebar->setObjectName("rail");
    nav = box<QVBoxLayout>(sidebar, 3);
    write = new RailButton(colors, "write", "写邮件", sidebar);
    write->setToolTip("写邮件  Ctrl+N");
    nav->addWidget(write);
    nav->addSpacing(12);
    click(write, [this]{ w->composeMail(); });
    for (const auto &f : folders) {
        auto *b = new RailButton(colors, f.image, f.title, sidebar);
        b->setCheckable(true);
        b->setAutoExclusive(true);
        b->setChecked(f.id == folder);
        folderButtons.insert(f.id, b);
        nav->addWidget(b);
        click(b, [this, id=f.id]{ switchFolder(id); });
    }
    nav->addStretch(1);
    auto *settings = new RailButton(colors, "settings", "设置", sidebar);
    nav->addWidget(settings);
    click(settings, [this]{ w->showSettings(); });
    nav->addSpacing(5);
    status = button("同步状态", "查看同步状态", "status");
    status->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Fixed);
    nav->addWidget(status);
    click(status, [this]{ hasError ? w->showSettings() : syncNow(); });
    row->addWidget(sidebar);

    column = new QWidget;
    column->setObjectName("column");
    auto *col = box<QVBoxLayout>(column);
    auto *header = new QWidget;
    header->setObjectName("tools");
    header->setFixedHeight(51);
    auto *headerLine = box<QHBoxLayout>(header, 5);
    headerLine->setContentsMargins(11,0,6,0);
    headerLine->setSpacing(2);
    heading = label("收件箱", "heading");
    headerLine->addWidget(heading, 1);
    sync = button({}, "立即同步  F5", "sync");
    unreadOnly = button("仅看未读", "只显示当前文件夹中的未读邮件", "unreadOnly");
    unreadOnly->setCheckable(true);
    unreadOnly->setFixedHeight(29);
    headerLine->addWidget(unreadOnly);
    density = button({}, "紧凑列表");
    density->setCheckable(true);
    density->setChecked(compact);
    headerLine->addWidget(density);
    headerLine->addWidget(sync);
    col->addWidget(header);
    selectionBar = new QWidget;
    selectionBar->setObjectName("selectionBar");
    auto *selectionLine = box<QHBoxLayout>(selectionBar,3);
    selectionLine->setContentsMargins(10,2,6,3);
    selectAll = new QCheckBox("全选");
    selectAll->setObjectName("selectAll");
    selectAll->setAccessibleName("全选所有匹配邮件");
    selectAll->setSizePolicy(QSizePolicy::Ignored, QSizePolicy::Preferred);
    selectAll->setEnabled(false);
    markRead = button("标为已读", "将选中的邮件标为已读", "markRead");
    markRead->setFixedHeight(30);
    markRead->setEnabled(false);
    selectionLine->addWidget(selectAll, 1);
    selectionLine->addWidget(markRead);
    col->addWidget(selectionBar);
    list = new MailList;
    list->setObjectName("messages");
    list->setFrameStyle(QFrame::NoFrame);
    list->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
    list->setVerticalScrollMode(QAbstractItemView::ScrollPerPixel);
    list->setUniformItemSizes(true);
    list->setMouseTracking(true);
    list->setItemDelegate(new MailDelegate(colors, compact, list));
    list->setAccessibleName("邮件列表");
    col->addWidget(list, 1);
    listHint = label("正在读取…", "muted");
    listHint->setAlignment(Qt::AlignCenter);
    listHint->setWordWrap(true);
    col->addWidget(listHint, 1);
    pager = new QWidget;
    auto *buttons = box<QHBoxLayout>(pager, 4);
    buttons->setContentsMargins(8,3,8,3);
    prev = button({}, "上一页");
    next = button({}, "下一页");
    page = label({}, "muted");
    page->setAlignment(Qt::AlignCenter);
    buttons->addWidget(prev);
    buttons->addWidget(page, 1);
    buttons->addWidget(next);
    pager->hide();
    col->addWidget(pager);
    row->addWidget(column);
    buildReader();
    row->addWidget(reader, 1);

    searchDelay = new QTimer(w);
    searchDelay->setSingleShot(true);
    searchDelay->setInterval(230);
    QObject::connect(search, &QLineEdit::textChanged, w, [this]{
        ++listRev;
        resetSelection();
        searchDelay->start();
    });
    QObject::connect(searchDelay, &QTimer::timeout, w, [this]{ switchFolder(folder, false); });
    QObject::connect(account, &QComboBox::activated, w, [this](int i){
        accountId = account->itemData(i).toString();
        account->setToolTip(account->currentText().toHtmlEscaped());
        updateStatus();
        switchFolder("inbox");
    });
    QObject::connect(list, &QListWidget::currentItemChanged, w, [this](QListWidgetItem *item) {
        if (item)
            open(item->data(Qt::UserRole).toJsonObject()["id"].toString());
    });
    auto revisit = [this](QListWidgetItem *item){
        if (item && !reading && item->data(Qt::UserRole).toJsonObject()["id"] == selectedId) {
            if (message["unread"].toBool())
                update({{"unread", false}});
            reading = true;
            adapt();
        }
    };
    QObject::connect(list, &QListWidget::itemClicked, w, revisit);
    QObject::connect(list, &QListWidget::itemActivated, w, revisit);
    click(unreadOnly, [this]{ switchFolder(folder,false); });
    click(selectAll, [this]{
        if (matching>0 && checkedIds.size()==matching) {
            checkedIds.clear();
            syncSelection();
        } else selectResults();
    });
    click(markRead, [this]{ markSelectedRead(); });
    list->toggle = [this](QListWidgetItem *item){
        if (!selectAll->isEnabled() || !item) return;
        const auto id=item->data(Qt::UserRole).toJsonObject()["id"].toString();
        if (!checkedIds.remove(id)) checkedIds.insert(id);
        syncSelection();
    };
    list->checkAll = [this]{ selectResults(); };
    click(sync, [this]{ syncNow(); });
    click(density, [this]{
        compact = density->isChecked();
        QSettings().setValue("window/compact", compact);
        density->setToolTip(compact ? "显示摘要" : "紧凑列表");
        density->setIcon(glyph(compact ? "comfy" : "compact", colors.sub));
        list->doItemsLayout();
        if (auto *item = list->currentItem())
            list->scrollToItem(item);
    });
    click(prev, [this]{ offset = qMax(0, offset-limit); clearMessage(); loadList(); });
    click(next, [this]{ offset += limit; clearMessage(); loadList(); });
    shortcut(QKeySequence("Ctrl+K"), [this]{ search->setFocus(); search->selectAll(); });
    shortcut(QKeySequence::SelectAll, [this]{
        if (search->hasFocus()) search->selectAll();
        else if (body->hasFocus()) body->selectAll();
        else if (column->isVisible()) selectResults();
    });
    shortcut(QKeySequence("Ctrl+Q"), [this]{ client->quitAll(); });
    shortcut(QKeySequence::New, [this]{ w->composeMail(); });
    shortcut(QKeySequence("Ctrl+R"), [this]{ if (reply->isVisible()) reply->click(); });
    shortcut(QKeySequence("Ctrl+O"), [this]{ printLocalEml->click(); });
    shortcut(QKeySequence("Ctrl+P"), [this]{ if (printPdf->isVisible()) printPdf->click(); });
    shortcut(QKeySequence("Ctrl+Shift+S"), [this]{ if (exportEml->isVisible()) exportEml->click(); });
    shortcut(QKeySequence("F5"), [this]{ syncNow(); });
    shortcut(QKeySequence(Qt::Key_Escape), [this]{
        if (!checkedIds.isEmpty() || fetchingIds) {
            ++selectionRev;
            fetchingIds=false;
            checkedIds.clear();
            syncSelection();
        } else if (search->hasFocus() && !search->text().isEmpty())
            search->clear();
        else if (back->isVisible())
            back->click();
        else
            list->setFocus();
    });
    QObject::connect(client, &Client::dataChanged, w, [this]{ refresh(); });
    QObject::connect(client, &Client::statusChanged, w,
                     [this](const QString &id, const QString &text, bool error){ setStatus(id, text, error); });
    ready = true;
    theme();
    clearMessage();
    refresh();
}

void MainWindow::Ui::buildReader()
{
    reader = new QWidget;
    auto *layout = box<QVBoxLayout>(reader);
    tools = new QWidget;
    tools->setObjectName("tools");
    tools->setFixedHeight(51);
    auto *line = box<QHBoxLayout>(tools, 4);
    line->setContentsMargins(12,0,12,0);
    back = button({}, "返回列表  Esc");
    archive = button("归档", "在本地归档");
    trash = button("删除", "移到本地已删除文件夹");
    exportEml = button("导出 EML", "导出为 EML  Ctrl+Shift+S", "exportEml");
    printPdf = button("打印", "打印为 PDF  Ctrl+P", "printPdf");
    star = button({}, "添加星标", "toggleStar");
    read = button({}, "标为未读", "toggleRead");
    line->addWidget(back);
    line->addWidget(archive);
    line->addWidget(trash);
    line->addWidget(exportEml);
    line->addWidget(printPdf);
    line->addStretch();
    line->addWidget(read);
    line->addWidget(star);
    layout->addWidget(tools);

    empty = new QWidget;
    auto *placeholder = box<QVBoxLayout>(empty, 10);
    auto *picture = label({}, "picture");
    picture->setAlignment(Qt::AlignCenter);
    picture->setFixedHeight(62);
    blankTitle = label({}, "welcome");
    blankTitle->setAlignment(Qt::AlignCenter);
    blankHint = label({}, "muted");
    blankHint->setWordWrap(true);
    blankHint->setAlignment(Qt::AlignCenter);
    add = button("添加邮箱", "添加 IMAP 或 POP3 邮箱", "primary");
    placeholder->setContentsMargins(16,0,16,0);
    placeholder->addStretch(2);
    placeholder->addWidget(picture);
    placeholder->addWidget(blankTitle);
    placeholder->addWidget(blankHint);
    placeholder->addSpacing(8);
    placeholder->addWidget(add, 0, Qt::AlignHCenter);
    placeholder->addStretch(3);
    layout->addWidget(empty, 1);
    details = new QWidget;
    content = box<QVBoxLayout>(details);
    subject = label({}, "subject");
    subject->setTextInteractionFlags(Qt::TextSelectableByMouse | Qt::TextSelectableByKeyboard);
    subject->setFixedHeight(34);
    content->addWidget(subject);
    content->addSpacing(15);
    auto *address = new QHBoxLayout;
    address->setSpacing(10);
    avatar = label({}, "avatar");
    avatar->setSizePolicy(QSizePolicy::Fixed,QSizePolicy::Fixed);
    avatar->setFixedSize(38,38);
    avatar->setAlignment(Qt::AlignCenter);
    address->addWidget(avatar);
    auto *people = new QVBoxLayout;
    people->setSpacing(0);
    sender = label({}, "sender");
    recipient = label({}, "muted");
    sender->setTextInteractionFlags(Qt::TextSelectableByMouse);
    recipient->setTextInteractionFlags(Qt::TextSelectableByMouse);
    people->addWidget(sender);
    people->addWidget(recipient);
    address->addLayout(people,1);
    sentAt = label({}, "muted");
    sentAt->setSizePolicy(QSizePolicy::Preferred,QSizePolicy::Preferred);
    address->addWidget(sentAt);
    content->addLayout(address);
    content->addSpacing(16);
    body = new QTextEdit;
    body->setAccessibleName("邮件正文");
    body->setAcceptRichText(false);
    body->setReadOnly(true);
    body->setFrameStyle(QFrame::NoFrame);
    body->setHorizontalScrollBarPolicy(Qt::ScrollBarAlwaysOff);
    body->setWordWrapMode(QTextOption::WrapAtWordBoundaryOrAnywhere);
    body->document()->setDocumentMargin(0);
    content->addWidget(body,1);
    file = button("附件", "保存附件", "attachment");
    file->setSizePolicy(QSizePolicy::Ignored,QSizePolicy::Fixed);
    file->setFixedHeight(43);
    file->setMaximumWidth(350);
    content->addSpacing(10);
    content->addWidget(file);
    content->addSpacing(17);
    auto *actions = new QHBoxLayout;
    actions->setSpacing(10);
    reply = button("回复", "回复邮件  Ctrl+R", "outline");
    forward = button("转发", "转发邮件", "outline");
    historyToggle = button("收起历史引用", "切换历史引用的显示", "historyToggle");
    historyToggle->hide();
    actions->addWidget(reply);
    actions->addWidget(forward);
    actions->addStretch(1);
    actions->addWidget(historyToggle);
    content->addLayout(actions);
    layout->addWidget(details, 1);

    click(add, [this]{ openSettings(client, w, true); });
    click(back, [this]{ reading = false; adapt(); list->setFocus(); });
    click(historyToggle, [this]{
        showHistory = !showHistory;
        const auto scroll = body->verticalScrollBar()->value();
        paintReaderText();
        body->verticalScrollBar()->setValue(scroll);
    });
    click(archive, [this]{ update({{"folder", message["folder"] == "archive" ? "inbox" : "archive"}}); });
    click(trash, [this]{ update({{"folder", message["folder"] == "trash" ? "restore" : "trash"}}); });
    click(printPdf, [this]{
        const auto source = message;
        if (selectedId.isEmpty() || source["id"] != selectedId || !confirmAttachments(w, source, true))
            return;
        // The parsed EML has no local paths. Keep them only for the PDF overwrite check.
        QJsonArray protectedAttachments;
        if (source["remoteId"].toString().isEmpty()) {
            for (const auto &item : source["attachments"].toArray())
                protectedAttachments.append(QJsonObject{{"path", item.toObject().value("path")}});
        }
        preparePrint({{"id", source["id"]}}, protectedAttachments);
    });
    click(exportEml, [this]{
        const auto source = message;
        if (selectedId.isEmpty() || source["id"] != selectedId || !confirmAttachments(w, source, false))
            return;
        const auto path = mailExportPath(w, source, "eml");
        if (!path.isEmpty())
            saveEml(source["id"].toString(), path);
    });
    click(star, [this]{ update({{"starred", !message["starred"].toBool()}}); });
    click(read, [this]{ update({{"unread", !message["unread"].toBool()}}); });
    click(reply, [this]{
        const auto source = message;
        openComposer(client, w, source, source["folder"] == "drafts" ? "draft" : "reply");
        if (source["folder"] == "drafts") {
            clearMessage();
            loadList();
        }
    });
    click(forward, [this]{
        const auto source = message;
        openComposer(client, w, source, "forward");
    });
    click(file, [this]{ fileMenu(); });
}

void MainWindow::Ui::theme()
{
    colors = Theme{};
    const auto &c = colors;
    root->setStyleSheet(QStringLiteral(R"(
        QWidget#mailRoot { background:%1; }
        QWidget#topbar { background:%2; border-bottom:1px solid %3; }
        QWidget#rail { background:%2; border-right:1px solid %3; }
        QWidget#column { border-right:1px solid %3; }
        QWidget#tools { border-bottom:1px solid %3; }
        QWidget#selectionBar { border-bottom:1px solid %3; }
        QCheckBox#selectAll { spacing:7px; color:%10; font-size:13px; }
        QCheckBox#selectAll::indicator { width:15px; height:15px; }
        QCheckBox#selectAll:disabled { color:%5; }
        QLabel { background:transparent; color:%4; font-size:14px; }
        QLabel#brand { font-size:18px; font-weight:700; }
        QLabel#heading { font-size:17px; font-weight:700; }
        QLabel#welcome { font-size:20px; font-weight:700; }
        QLabel#subject { font-size:21px; font-weight:700; }
        QLabel#sender { font-size:14px; font-weight:700; }
        QLabel#picture { color:%11; }
        QLabel#muted { color:%5; font-size:12px; }
        QLabel#avatar { background:%12; color:%13; font-size:17px; font-weight:600; border-radius:19px; }
        QWidget#banner { background:%9; border-bottom:1px solid %3; }
        QLabel#errorText { color:%14; font-size:13px; }
        QLabel#notice { color:%7; font-size:13px; }
        QListWidget#messages, QTextEdit { background:%1; color:%4; border:0; font-size:15px;
             selection-background-color:%8; selection-color:white; }
        QLineEdit, QComboBox { background:%1; color:%4; border:1px solid %6; border-radius:7px;
             padding:0px 9px; font-size:13px; }
        QLineEdit:focus, QComboBox:focus { border-color:%7; }
        QComboBox::drop-down { border:none; width:22px; }
        QScrollBar:vertical { width:9px; border:none; background:transparent; }
        QScrollBar::handle:vertical { min-height:24px; background:%6; border-radius:3px; margin:2px 1px; }
        QScrollBar::handle:vertical:hover { background:%5; }
        QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background:none; }
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height:0; }
        QPushButton { background:transparent; color:%10; border:1px solid transparent;
             border-radius:7px; padding:0 7px; font-size:13px; }
        QPushButton#primary { background:%8; color:white; padding:0 15px; }
        QPushButton#outline, QPushButton#attachment { border:1px solid %6; padding:0 14px; }
        QPushButton#attachment { text-align:left; }
        QPushButton#status { border-top:1px solid %3; border-radius:0; padding:0 1px;
            font-size:12px; color:%5; text-align:left; }
        QPushButton:hover, QPushButton#status:hover { background:%9; }
        QPushButton#primary:hover { background:#194ed1; }
        QPushButton#unreadOnly { font-size:12px; padding:0 7px; }
        QPushButton#unreadOnly:checked { background:%11; color:%7; font-weight:700; }
        QPushButton#historyToggle { color:%7; font-size:13px; padding:6px 8px; }
        QPushButton#markRead { font-size:13px; color:%7; padding:0 7px; }
        QPushButton#markRead:disabled { color:%5; }
        QPushButton:focus { border-color:%7; }
        QPushButton:disabled { color:%5; }
    )").arg(c.paper.name(), c.rail.name(), c.edge.name(), c.ink.name(), c.muted.name(),
            c.border.name(), c.brand.name(), c.fill.name(), c.soft.name(), c.sub.name(),
            c.active.name(), c.dark ? "#234c49" : "#d6f0ed", c.dark ? "#a0e6da" : "#126760",
            c.warn.name()));
    searchIcon->setIcon(glyph("search", c.muted));
    markRead->setIcon(glyph("read", c.sub));
    density->setIcon(glyph(compact ? "comfy" : "compact", c.sub));
    density->setToolTip(compact ? "显示摘要" : "紧凑列表");
    setup->setIcon(glyph("settings", c.sub));
    printLocalEml->setIcon(glyph("draft", c.sub));
    add->setIcon(glyph("add", Qt::white));
    back->setIcon(glyph("back", c.sub));
    exportEml->setIcon(glyph("export", c.sub));
    printPdf->setIcon(glyph("print", c.sub));
    prev->setIcon(glyph("back", c.sub));
    next->setIcon(glyph("next", c.sub));
    forward->setIcon(glyph("forward", c.ink));
    file->setIcon(glyph("download", c.ink));
    closeError->setIcon(glyph("x", c.muted));
    root->findChild<QLabel*>("picture")->setPixmap(glyph("inbox", c.brand).pixmap(48,48));
    if (!message.isEmpty()) {
        const auto scroll = body->verticalScrollBar()->value();
        paintReaderText();
        body->verticalScrollBar()->setValue(scroll);
    }
    adapt();
}

void MainWindow::Ui::adapt()
{
    if (!ready)
        return;
    int width = w->width();
    bool single = width < 655;
    bool narrow = width < 720;
    int navWidth = narrow ? 62 : qBound(144, 18*width/100, 196);
    brand->setFixedWidth(narrow ? 52 : navWidth);
    brandName->setVisible(!narrow);
    sidebar->setFixedWidth(navWidth);
    int pad = width > 840 ? 12 : 8;
    nav->setContentsMargins(pad,16,pad,12);
    column->setFixedWidth(single ? width-navWidth : qBound(218, width*30/100, 370));
    unreadOnly->setText(column->width() < 272 ? "未读" : "仅看未读");
    bool firstRun = accounts.isEmpty();
    bool showDetail = reading || firstRun;
    search->setVisible(!firstRun);
    account->setVisible(!firstRun);
    setup->setVisible(firstRun);
    printLocalEml->setText(narrow && !firstRun ? "打印 EML" : "打印本地 EML…");
    sidebar->setVisible(!firstRun && (!single || !showDetail));
    column->setVisible(!firstRun && (!single || !showDetail));
    reader->setVisible(!single || showDetail);
    back->setVisible(single && !accounts.isEmpty());
    tools->setVisible(!message.isEmpty() || (single && !accounts.isEmpty()));
    const int readerWidth = single ? width : width - navWidth - column->width();
    exportEml->setText(readerWidth < 480 ? "" : "导出 EML");
    printPdf->setText(readerWidth < 480 ? "" : "打印");
    int margin = width < 860 ? 17 : qBound(22, width/39, 32);
    content->setContentsMargins(margin,20,margin,22);
    updateStatus();
    if (!errorText.isEmpty())
        elide(errorLabel, errorText);
    if (!message.isEmpty())
        paintMessage(false);
}

void MainWindow::Ui::report(const QString &text, bool failed)
{
    syncErrorAccount.reset();
    errorText = text.simplified();
    errorLabel->parentWidget()->setVisible(!errorText.isEmpty());
    if (!errorText.isEmpty()) {
        errorLabel->setObjectName(failed ? "errorText" : "notice");
        errorLabel->style()->unpolish(errorLabel);
        errorLabel->style()->polish(errorLabel);
        elide(errorLabel, errorText);
        QTimer::singleShot(0, w, [this]{ elide(errorLabel, errorText); });
    }
}

void MainWindow::Ui::refresh()
{
    const int rev = ++stateRev;
    client->request("state", {}, w, [this,rev](QJsonObject result){
        if (rev != stateRev)
            return;
        const QString error = result["error"].toString();
        if (!error.isEmpty()) {
            report(error);
            listHint->setText("读取失败");
            return;
        }
        loaded = true;
        accounts = result["accounts"].toArray();
        QSignalBlocker block(account);
        account->clear();
        account->addItem("全部邮箱", "");
        for (const auto &value : std::as_const(accounts)) {
            const auto a = value.toObject();
            account->addItem(a["email"].toString() + " · " + a["protocol"].toString().toUpper(), a["id"].toString());
        }
        syncProgress.removeIf([this](const auto &it){ return account->findData(it.key()) < 0; });
        if (!message.isEmpty() && account->findData(message["accountId"].toString()) < 0)
            clearMessage();
        if (account->findData(accountId) < 0) {
            accountId.clear();
            offset = 0;
            resetSelection();
        }
        account->setCurrentIndex(accounts.size() == 1 ? 1 : qMax(0, account->findData(accountId)));
        account->setVisible(!accounts.isEmpty());
        account->setToolTip(account->currentText().toHtmlEscaped());
        search->setEnabled(!accounts.isEmpty());
        sync->setEnabled(!accounts.isEmpty());
        write->setEnabled(!accounts.isEmpty());
        if (accounts.isEmpty()) {
            ++listRev;
            resetSelection();
            clearMessage();
            list->clear();
            list->hide();
            pager->hide();
            listHint->setText("还没有邮件");
            listHint->show();
            for (auto *b : std::as_const(folderButtons))
                b->setCount(0);
        } else {
            if (message.isEmpty() && selectedId.isEmpty())
                clearMessage();
            loadList();
        }
        adapt();
        if (composeWhenReady) {
            composeWhenReady = false;
            QTimer::singleShot(0, w, &MainWindow::composeMail);
        }
    });
}

void MainWindow::Ui::updateStatus()
{
    QString info, progress;
    hasError = false;
    for (const auto &value : std::as_const(accounts)) {
        auto a = value.toObject();
        if (!accountId.isEmpty() && a["id"] != accountId)
            continue;
        // A list refresh during a download still sees the previous completed
        // status in SQLite. Keep the worker's current step until it finishes.
        const auto step = syncProgress.value(a["id"].toString());
        if (!step.isEmpty()) {
            progress = step;
            continue;
        }
        auto text = a["status"].toString();
        if ((text.isEmpty() || text == "已同步") && a["lastSync"].toInteger())
            text = "已同步 " + dateLabel(a["lastSync"].toInteger());
        if (text.isEmpty())
            text = "等待同步";
        if (a["statusError"].toBool() && !hasError) {
            hasError = true;
            info = a["email"].toString() + "  " + text;
        } else if (!hasError) info = text;
    }
    const bool active = !progress.isEmpty();
    if (active && !hasError) info = progress;
    if (accounts.isEmpty())
        info = "尚未添加邮箱";
    sync->setIcon(glyph("sync", active ? colors.brand : colors.sub));
    sync->setToolTip(active ? progress : QStringLiteral("立即同步  F5"));
    sync->setAccessibleName(sync->toolTip());
    status->setEnabled(!accounts.isEmpty());
    status->setToolTip(Qt::convertFromPlainText(info + (hasError ? "  ·  查看设置" : "")));
    status->setAccessibleName(info);
    status->setIcon(hasError ? glyph("error", colors.warn) :
                    active ? glyph("sync", colors.brand) : glyph("cloud", colors.green));
    status->setText(sidebar->width() < 100 ? QString() :
        status->fontMetrics().elidedText(hasError ? "同步异常" : info, Qt::ElideRight, sidebar->width()-52));
}

void MainWindow::Ui::setStatus(const QString &id, const QString &text, bool error)
{
    if (!error && text.endsWith("…")) {
        if (!id.isEmpty()) syncProgress.insert(id, text);
        else for (const auto &a : std::as_const(accounts))
            syncProgress.insert(a.toObject()["id"].toString(), text);
        updateStatus();
        return;
    }
    if (id.isEmpty()) syncProgress.clear();
    else syncProgress.remove(id);
    for (int i = 0; i < accounts.size(); ++i) {
        auto a = accounts[i].toObject();
        if (id.isEmpty() || id == a["id"]) {
            a["status"] = text;
            a["statusError"] = error;
            accounts[i] = a;
        }
    }
    updateStatus();
    if (error && (id.isEmpty() || accountId.isEmpty() || id == accountId)) {
        report(text);
        syncErrorAccount = id;
    } else if (!error && syncErrorAccount &&
               (id.isEmpty() || id == *syncErrorAccount || (syncErrorAccount->isEmpty() && !hasError))) {
        report({});
    }
}

void MainWindow::Ui::syncNow()
{
    if (!accounts.isEmpty()) {
        report({});
        setStatus(accountId, "正在同步…", false);
        client->sync(accountId);
    }
}

void MainWindow::Ui::switchFolder(const QString &name, bool clearSearch)
{
    if (clearSearch) {
        QSignalBlocker block(search);
        search->clear();
    }
    searchDelay->stop();
    folder = name;
    if (clearSearch || folder == "sent" || folder == "drafts") unreadOnly->setChecked(false);
    resetSelection();
    offset = 0;
    list->clear();
    pager->hide();
    folderButtons.value(folder)->setChecked(true);
    heading->setText(folderButtons[folder]->text());
    clearMessage();
    loadList();
}

QJsonObject MainWindow::Ui::filters() const
{
    return {{"folder",folder}, {"accountId",accountId}, {"query",search->text().trimmed()},
            {"unreadOnly",unreadOnly->isChecked()}};
}

void MainWindow::Ui::resetSelection()
{
    ++selectionRev;
    fetchingIds = false;
    checkedIds.clear();
    matching = 0;
    syncSelection();
}

void MainWindow::Ui::syncSelection()
{
    const bool available = folder != "sent" && folder != "drafts";
    selectionBar->setVisible(available);
    unreadOnly->setVisible(available);
    const auto n = checkedIds.size();
    const bool busy = fetchingIds || marking;
    const auto state = !n ? Qt::Unchecked : n == matching ? Qt::Checked : Qt::PartiallyChecked;
    selectAll->setCheckState(state);
    selectAll->setEnabled(available && matching && !busy);
    selectAll->setText(fetchingIds ? QStringLiteral("选择中…") : n ?
                       QString("已选 %1").arg(n) : QStringLiteral("全选"));
    if (message.isEmpty() && !accounts.isEmpty()) {
        blankTitle->setText(n ? QString("已选择 %1 封邮件").arg(n) : QStringLiteral("选择一封邮件阅读"));
        blankHint->setText(n ? "点击「标为已读」批量处理，按 Esc 取消选择" : "可用 ↑ ↓ 浏览邮件，Ctrl K 搜索");
    }
    selectAll->setToolTip(QString("共 %1 封匹配邮件，已选 %2 封。全选包括所有分页（Ctrl+A），Esc 取消。")
                          .arg(matching).arg(n));
    markRead->setEnabled(available && n && !busy);
    markRead->setText(marking ? "处理中…" : "标为已读");
    markRead->setIcon(glyph("read", n ? colors.brand : colors.muted));
    markRead->setToolTip(n ? QString("将选中的 %1 封邮件标为已读。IMAP 会同步到服务器，POP3 仅在本机更改。").arg(n)
                           : QStringLiteral("先勾选邮件或点击全选"));
    QSignalBlocker block(list);
    for (int i=0; i<list->count(); ++i) {
        auto *item=list->item(i);
        const auto id=item->data(Qt::UserRole).toJsonObject().value("id").toString();
        if (available) item->setCheckState(checkedIds.contains(id) ? Qt::Checked : Qt::Unchecked);
        else item->setData(Qt::CheckStateRole,QVariant());
    }
}

void MainWindow::Ui::selectResults()
{
    if (!selectAll->isEnabled() || selectionBar->isHidden()) return;
    if (matching==list->count()) {
        checkedIds.clear();
        for (int i=0; i<list->count(); ++i)
            checkedIds.insert(list->item(i)->data(Qt::UserRole).toJsonObject().value("id").toString());
        syncSelection();
        return;
    }
    // Keep a snapshot of actual IDs across pages. Later arrivals are never
    // swept into the read operation, even when they match the same search.
    fetchingIds = true;
    syncSelection();
    const int rev=++selectionRev;
    client->request("selectionIds", filters(), w, [this,rev](QJsonObject result) {
        if (selectionRev!=rev) return;
        fetchingIds=false;
        if (result.contains("error")) report(result["error"].toString());
        else {
            checkedIds.clear();
            const auto ids=result["ids"].toArray();
            for (const auto &id:ids) checkedIds.insert(id.toString());
            matching=checkedIds.size();
        }
        syncSelection();
    });
}

void MainWindow::Ui::markSelectedRead()
{
    if (marking || fetchingIds || checkedIds.isEmpty()) return;
    marking=true;
    syncSelection();
    const auto rev=selectionRev;
    auto args=filters();
    QJsonArray ids;
    for (const auto &id : std::as_const(checkedIds)) ids.append(id);
    args.insert("ids",ids);
    client->request("markRead",args,w,[this,rev](QJsonObject result) {
        marking=false;
        if (result.contains("error")) {
            syncSelection();
            report(result["error"].toString());
            return;
        }
        if (rev==selectionRev) {
            if (checkedIds.contains(selectedId) && !message.isEmpty()) {
                message["unread"]=false;
                paintMessage(false);
            }
            resetSelection();
            const int changed=result["changed"].toInt();
            auto text=changed ? QString("已将 %1 封邮件标为已读").arg(changed)
                              : QStringLiteral("所选邮件均已读或已移出当前列表");
            if (!result.value("syncAccounts").toArray().isEmpty()) text += "，IMAP 将在后台同步";
            report(text,false);
            QTimer::singleShot(3000,w,[this,text]{ if (errorText==text) report({}); });
        } else syncSelection();
        client->changed();
    });
}

void MainWindow::Ui::loadList()
{
    if (accounts.isEmpty())
        return;
    const int rev = ++listRev;
    auto args=filters();
    args.insert("offset",offset);
    args.insert("limit",limit);
    client->request("list", args, w, [this,rev](QJsonObject result){
        if (rev != listRev)
            return;
        if (!result["error"].toString().isEmpty()) {
            report(result["error"].toString());
            return;
        }
        auto counts = result["counts"].toObject();
        for (const auto &name : {"inbox", "drafts"})
            folderButtons[name]->setCount(counts[name].toInt());
        const int total = result["total"].toInt();
        matching=total;
        if (offset && offset >= total) {
            offset = qMax(0, (total-1)/limit*limit);
            loadList();
            return;
        }
        QSignalBlocker block(list);
        const int scroll = selectedId.isEmpty() ? 0 : list->verticalScrollBar()->value();
        list->clear();
        const auto messages = result["messages"].toArray();
        QSet<QString> pageIds;
        for (const auto &value : messages) {
            auto m = value.toObject();
            pageIds.insert(m["id"].toString());
            auto *item = new QListWidgetItem(list);
            item->setFlags(item->flags() & ~Qt::ItemIsUserCheckable);
            item->setData(Qt::UserRole, m);
            item->setText(senderOf(m,true) + "  " + subjectOf(m));
            item->setToolTip(Qt::convertFromPlainText(item->text()));
            item->setData(Qt::AccessibleTextRole, (m["unread"].toBool() ? "未读 " : "") + item->text());
            if (m["id"] == selectedId) {
                list->setCurrentItem(item);
                if (!message.isEmpty() && message["id"] == m["id"]) {
                    // List results omit the body. An editor may have replaced this draft.
                    if (m["folder"] == "drafts") {
                        const auto current = selectedId;
                        const auto token = readRev;
                        client->request("get", {{"id", current}}, w, [this,current,token,rev](QJsonObject r) {
                            if (token != readRev || rev != listRev || selectedId != current || !r.contains("message")) return;
                            message = r["message"].toObject();
                            paintMessage(true);
                        });
                        continue;
                    }
                    if (pendingToggles.contains(selectedId)) continue;
                    m["body"] = message["body"];
                    m["remoteId"] = message.value("remoteId");
                    message = m;
                    paintMessage(false);
                }
            }
        }
        if (total==messages.size()) checkedIds.intersect(pageIds);
        syncSelection();
        if (!list->currentItem() && message.value("folder") == "drafts") clearMessage();
        // A remote flag change can move the open mail out of the current
        // filter or page. Refresh just the reader without auto-marking it.
        if (!list->currentItem() && !message.isEmpty() && message.value("id")==selectedId
                && !pendingToggles.contains(selectedId)) {
            const auto current = selectedId;
            const auto token = readRev;
            client->request("get", {{"id",current}}, w, [this,current,token,rev](QJsonObject r) {
                if (token!=readRev || rev!=listRev || selectedId!=current ||
                    pendingToggles.contains(current) || !r.contains("message")) return;
                const auto saved = r["message"].toObject();
                message["unread"] = saved["unread"];
                message["starred"] = saved["starred"];
                paintMessage(false);
            });
        }
        list->setVisible(!messages.isEmpty());
        list->verticalScrollBar()->setValue(scroll);
        listHint->setVisible(messages.isEmpty());
        listHint->setText(unreadOnly->isChecked() ? "没有符合条件的未读邮件" :
                          search->text().trimmed().isEmpty() ? "这里还没有邮件" : "没有匹配的邮件");
        pager->setVisible(total > limit);
        prev->setEnabled(offset > 0);
        next->setEnabled(offset + limit < total);
        page->setText(QString("%1–%2 / %3").arg(offset+1).arg(offset+messages.size()).arg(total));
    });
}

void MainWindow::Ui::clearMessage()
{
    ++readRev;
    selectedId.clear();
    message = {};
    reading = false;
    body->clear();
    details->hide();
    empty->show();
    blankTitle->setText(!loaded ? "正在读取邮箱…" : accounts.isEmpty() ? "欢迎使用风铃邮件" : "选择一封邮件阅读");
    blankHint->setText(!loaded ? "" : accounts.isEmpty() ? "连接 IMAP 或 POP3 邮箱，开始收发邮件" : "可用 ↑ ↓ 浏览邮件，Ctrl K 搜索");
    add->setVisible(loaded && accounts.isEmpty());
    adapt();
}

void MainWindow::Ui::open(const QString &id, bool external)
{
    if (id.isEmpty())
        return;
    const int rev = ++readRev;
    selectedId = id;
    client->request("get", {{"id", id}}, w, [this,rev,external](QJsonObject result){
        if (rev != readRev)
            return;
        const QString error = result["error"].toString();
        if (!error.isEmpty()) {
            clearMessage();
            report(error);
            return;
        }
        message = result["message"].toObject();
        if (external) {
            searchDelay->stop();
            QSignalBlocker block(search);
            search->clear();
            accountId = message["accountId"].toString();
            account->setCurrentIndex(account->findData(accountId));
            account->setToolTip(account->currentText().toHtmlEscaped());
            folder = message["folder"].toString();
            if (!folderButtons.contains(folder))
                folder = "inbox";
            unreadOnly->setChecked(false);
            resetSelection();
            folderButtons[folder]->setChecked(true);
            heading->setText(folderButtons[folder]->text());
            offset = 0;
            loadList();
        }
        reading = true;
        empty->hide();
        details->show();
        adapt();
        paintMessage(true);
        if (message["unread"].toBool())
            update({{"unread", false}});
    });
}

void MainWindow::Ui::paintMessage(bool resetBody)
{
    if (message.isEmpty())
        return;
    const auto &m = message;
    const auto &c = colors;
    bool restoring = m["folder"] == "trash";
    bool archived = m["folder"] == "archive";
    bool draft = m["folder"] == "drafts";
    bool starred = m["starred"].toBool();
    bool unread = m["unread"].toBool();
    archive->setVisible(!draft && !restoring && m["folder"] != "sent");
    archive->setText(archived ? (w->width() < 850 ? "移回" : "移回收件箱") : "归档");
    archive->setToolTip(archived ? "移回本地收件箱" : "在本地归档");
    archive->setIcon(glyph(archived ? "restore" : "archive", c.sub));
    trash->setText(restoring ? "恢复" : "删除");
    trash->setToolTip(restoring ? "恢复到原文件夹" : "移到本地已删除文件夹，服务器上的邮件不受影响");
    trash->setIcon(glyph(restoring ? "restore" : "trash", c.sub));
    const auto scope = m["remoteId"].toString().startsWith("imap:")
            ? QStringLiteral("（同步到 IMAP 服务器）") : QStringLiteral("（仅本机）");
    star->setIcon(glyph("star", starred ? c.amber : c.sub, starred));
    star->setToolTip((starred ? "取消星标" : "添加星标") + scope);
    read->setIcon(glyph(unread ? "read" : "unread", c.sub));
    read->setToolTip((unread ? "标为已读" : "标为未读") + scope);
    read->setVisible(!draft && m["folder"] != "sent");
    reply->setIcon(glyph(draft ? "write" : "reply", c.ink));
    reply->setText(draft ? "继续写信" : "回复");
    reply->setVisible(!restoring && m["folder"] != "sent");
    reply->setToolTip(draft ? "编辑草稿" : "回复邮件  Ctrl+R");
    forward->setVisible(!draft);
    for (auto *b : {archive, trash, star, read, reply})
        b->setAccessibleName(b->toolTip());

    if (resetBody) {
        if (readerTextId != m["id"].toString()) {
            readerTextId = m["id"].toString();
            showHistory = true;
        }
        auto rawBody = m["body"].toString();
        readerText = draft ? ReaderText{std::move(rawBody), {}} : separateReply(std::move(rawBody));
        paintReaderText();
        body->verticalScrollBar()->setValue(0);
        auto first = senderOf(m);
        avatar->setText(first.left(first.front().isHighSurrogate() ? 2 : 1));
        sentAt->setText(dateLabel(m["timestamp"].toInteger(), true));
    }
    file->setVisible(!m["attachments"].toArray().isEmpty());
    QTimer::singleShot(0, w, [this]{
        if (message.isEmpty())
            return;
        auto name = senderOf(message);
        QString email = message["senderEmail"].toString().simplified();
        if (!email.isEmpty() && email != name)
            name += "  <" + email + ">";
        auto to = "收件人  " + message["recipients"].toString().simplified();
        if (!message["cc"].toString().isEmpty())
            to += "   抄送  " + message["cc"].toString().simplified();
        elide(subject, subjectOf(message));
        elide(sender, name);
        elide(recipient, to);
        auto attachments = message["attachments"].toArray();
        if (!attachments.isEmpty()) {
            auto text = attachments.size() == 1 ?
                attachments.at(0)["name"].toString() : QString("共 %1 个附件，选择保存").arg(attachments.size());
            file->setToolTip(Qt::convertFromPlainText("保存附件  " + text));
            file->setText(file->fontMetrics().elidedText(text, Qt::ElideMiddle, file->width()-60).replace("&", "&&"));
        }
    });
}

void MainWindow::Ui::paintReaderText()
{
    const bool hasHistory = !readerText.history.isEmpty();
    const bool foldable = hasHistory && !readerText.reply.trimmed().isEmpty();
    const bool visible = hasHistory && (showHistory || !foldable);
    historyToggle->setVisible(foldable);
    historyToggle->setText(showHistory ? "收起历史引用" : "展开历史引用");
    historyToggle->setAccessibleName(historyToggle->text());

    // Use plain text and explicit formatting. Mail content cannot choose its
    // rendering mode or cause a resource fetch.
    const QString heading = "历史引用";
    QString display = readerText.reply;
    qsizetype historyPosition = -1;
    if (visible) {
        if (!display.isEmpty()) display += "\n";
        historyPosition = display.size();
        display += heading + "\n" + readerText.history;
    }
    body->setPlainText(display);
    auto *document = body->document();
    QTextCursor cursor(document);
    cursor.beginEditBlock();
    bool previousQuote = false;
    for (auto block = document->begin(); block.isValid(); block = block.next()) {
        cursor.setPosition(block.position());
        const bool inHistory = historyPosition >= 0 && block.position() >= historyPosition;
        const bool header = block.position() == historyPosition;
        const bool quote = inHistory || QStringView(block.text()).trimmed().startsWith(u'>');
        QTextBlockFormat format;
        format.setLineHeight(125, QTextBlockFormat::ProportionalHeight);
        if (quote) {
            format.setLeftMargin(header ? 8 : 14);
            format.setRightMargin(8);
        }
        if (header) {
            format.setBackground(colors.soft);
            format.setTopMargin(14);
            format.setBottomMargin(7);
        } else if (quote != previousQuote) {
            format.setTopMargin(5);
        }
        cursor.setBlockFormat(format);
        if (quote && block.length() > 1) {
            QTextCharFormat style;
            style.setForeground(header ? colors.ink : colors.muted);
            if (header) style.setFontWeight(QFont::DemiBold);
            cursor.setPosition(block.position() + block.length() - 1, QTextCursor::KeepAnchor);
            cursor.mergeCharFormat(style);
        }
        previousQuote = quote;
    }
    cursor.endEditBlock();
}

void MainWindow::Ui::update(QJsonObject args)
{
    if (message.isEmpty())
        return;
    const auto id = message["id"].toString();
    args.insert("id", id);
    const bool toggling = args.contains("unread") || args.contains("starred");
    if (toggling) {
        // Show the intended state immediately so another click reverses it.
        ++pendingToggles[id];
        for (const auto key : {"starred","unread"})
            if (args.contains(key)) message[key] = args[key];
        paintMessage(false);
    }
    client->request("update", args, w, [this,args,id,toggling](QJsonObject response) {
        if (toggling) {
            if (--pendingToggles[id]==0) pendingToggles.remove(id);
            ++listRev; // Ignore snapshots taken before the edit committed.
        }
        if (!response["error"].toString().isEmpty()) {
            report(response["error"].toString());
            loadList();
            return;
        }
        if (message["id"] == id && !pendingToggles.contains(id)) {
            if (args.contains("folder") || (folder == "starred" && args.contains("starred") && !args["starred"].toBool())) {
                clearMessage();
            } else {
                for (auto key : {"starred", "unread"})
                    if (args.contains(key))
                        message[key] = args[key];
                paintMessage(false);
            }
        }
        client->changed();
    });
}

void MainWindow::Ui::fileMenu()
{
    const auto attachments = message["attachments"].toArray();
    if (attachments.isEmpty())
        return;
    if (attachments.size() == 1) {
        saveFile(0);
        return;
    }
    QMenu menu(w);
    const auto id = message["id"].toString();
    for (int i = 0; i < attachments.size(); ++i) {
        auto a = attachments[i].toObject();
        auto name = menu.fontMetrics().elidedText(a["name"].toString().simplified(), Qt::ElideMiddle, 280);
        auto action = menu.addAction(name.replace("&", "&&") + "   " + QLocale().formattedDataSize(a["size"].toInteger()));
        action->setData(i);
    }
    auto *choice = menu.exec(file->mapToGlobal(file->rect().bottomLeft()));
    if (choice && id == message["id"])
        saveFile(choice->data().toInt());
}

void MainWindow::Ui::saveFile(int index)
{
    const auto id = message["id"].toString();
    auto name = QFileInfo(message["attachments"].toArray().at(index)["name"].toString()).fileName();
    if (name.isEmpty() || name.startsWith('.'))
        name = "附件" + name;
    const auto folderPath = QStandardPaths::writableLocation(QStandardPaths::DownloadLocation);
    auto path = QFileDialog::getSaveFileName(w, "保存附件", QDir(folderPath).filePath(name));
    if (path.isEmpty())
        return;
    file->setEnabled(false);
    report("正在保存附件…", false);
    client->request("download", {{"id", id}, {"index", index}, {"path", path}}, w,
                    [this, path](const QJsonObject &result) {
        file->setEnabled(true);
        const auto error = result["error"].toString();
        report(error.isEmpty() ? "附件已保存到 " + path : error, !error.isEmpty());
    });
}

void MainWindow::Ui::requestOutput(const QString &op, const QJsonObject &args, Client::Result done)
{
    const auto prefix = op == "printMail" ? QStringLiteral("打印邮件 · ") : QStringLiteral("导出 EML · ");
    report(prefix + (args.contains("id") ? "正在准备邮件…" : "正在读取本地 EML…"), false);
    client->request(op, args, w, [this, prefix, done](QJsonObject result) {
        whenReaderReady(w, [this, prefix, done, result]{
            if (errorText.startsWith(prefix)) report({});
            done(result);
        });
    }, [this, prefix](const QString &text){
        // Don't overwrite a newer notice or reopen a dismissed progress banner.
        if (errorText.startsWith(prefix)) report(prefix + text, false);
    });
}

void MainWindow::Ui::saveEml(const QString &id, const QString &path, bool textOnly)
{
    exportEml->setEnabled(false);
    requestOutput("exportEml", {{"id", id}, {"path", path}, {"textOnly", textOnly}},
                  [this, id, path, textOnly](const QJsonObject &result) {
        exportEml->setEnabled(true);
        const auto error = result["error"].toString();
        if (!error.isEmpty()) {
            report("EML 导出失败，" + error);
            if (!textOnly && result["canExportText"].toBool()
                && confirmCopy(w, "导出 EML", "改为导出纯文本副本？",
                    error + "\n\n仅保存本地缓存的邮件信息和正文，不含附件和原始邮件头。"
                            "\n将保存到 " + path + "，如有同名文件将覆盖。", "导出纯文本副本"))
                saveEml(id, path, true);
            return;
        }
        const auto mode = result["mode"].toString();
        if (mode == "original")
            report("已导出原始邮件到 " + path, false);
        else if (mode == "reconstructed")
            report("已导出重建的邮件到 " + path, false);
        else if (mode == "textOnly")
            report("已导出纯文本副本（不含附件和原始邮件头）到 " + path, false);
        else
            report("无法确认 EML 导出结果，请检查 " + path);
    });
}

void MainWindow::Ui::preparePrint(const QJsonObject &args, const QJsonArray &protectedAttachments)
{
    printPdf->setEnabled(false);
    printLocalEml->setEnabled(false);
    requestOutput("printMail", args, [this, args, protectedAttachments](const QJsonObject &result) {
        printPdf->setEnabled(true);
        printLocalEml->setEnabled(true);
        const auto error = result["error"].toString();
        if (!error.isEmpty()) {
            report("无法打印邮件，" + error);
            if (args.contains("id") && !args["textOnly"].toBool() && result["canExportText"].toBool()
                && confirmCopy(w, "打印为 PDF", "改为打印纯文本副本？",
                    error + "\n\n仅使用本地缓存的邮件信息和正文，不含附件和原始邮件头。", "打印纯文本副本"))
                preparePrint({{"id", args["id"]}, {"textOnly", true}}, protectedAttachments);
            return;
        }
        auto source = result["message"].toObject();
        if (source.isEmpty()) {
            report("无法读取要打印的邮件。");
            return;
        }
        source["printMode"] = result["mode"];
        source["protectedAttachments"] = protectedAttachments;
        if (printMailPdf(w, source))
            report("邮件已保存为 PDF", false);
    });
}

MainWindow::MainWindow(Client *client)
    : ui(std::make_unique<Ui>(this, client))
{
    setWindowTitle("风铃邮件 · Aeolian");
    setWindowIcon(client->appIcon());
    setAttribute(Qt::WA_DeleteOnClose);
    setMinimumSize(390, 498);
    ui->build();
    if (!restoreGeometry(QSettings().value("window/geometry").toByteArray()))
        resize(1070, 690);
}

MainWindow::~MainWindow() = default;

void MainWindow::showSettings()
{
    openSettings(ui->client, this);
}

void MainWindow::composeMail()
{
    if (!ui->loaded) {
        ui->composeWhenReady = true;
        return;
    }
    if (ui->accounts.isEmpty()) {
        openSettings(ui->client, this, true);
        return;
    }
    openComposer(ui->client, this, {{"accountId",ui->accountId}});
}

void MainWindow::openMessage(const QString &id)
{
    if (id.isEmpty())
        ui->switchFolder("inbox");
    else
        ui->open(id, true);
}

void MainWindow::closeEvent(QCloseEvent *event)
{
    QSettings().setValue("window/geometry", saveGeometry());
    if (qApp->property("closingAll").toBool() || ui->client->hideToTray()) {
        event->accept();
    } else {
        event->ignore();
        showMinimized();
    }
}

void MainWindow::resizeEvent(QResizeEvent *event)
{
    QMainWindow::resizeEvent(event);
    if (ui)
        ui->adapt();
}

void MainWindow::changeEvent(QEvent *event)
{
    QMainWindow::changeEvent(event);
    if (ui && ui->ready && (event->type() == QEvent::ApplicationPaletteChange ||
                             event->type() == QEvent::PaletteChange) && Theme{}.dark != ui->colors.dark)
        ui->theme();
}
