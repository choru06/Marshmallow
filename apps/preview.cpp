// SPDX-License-Identifier: MIT
#include <QApplication>
#include <QCommandLineParser>
#include <QEasingCurve>
#include <QFile>
#include <QFont>
#include <QFontDatabase>
#include <QFontInfo>
#include <QGraphicsDropShadowEffect>
#include <QHBoxLayout>
#include <QImage>
#include <QJsonDocument>
#include <QJsonObject>
#include <QLabel>
#include <QLineEdit>
#include <QListWidget>
#include <QMainWindow>
#include <QPushButton>
#include <QStyleOptionButton>
#include <QStylePainter>
#include <QStyleHints>
#include <QVariantAnimation>
#if QT_VERSION >= QT_VERSION_CHECK(6, 12, 0)
#include <QAccessibilityHints>
#endif
#include <QTextDocument>
#include <QTabWidget>
#include <QTextEdit>
#include <QTimer>
#include <QVBoxLayout>
#include <cstdio>

class SpringButton : public QPushButton
{
public:
    SpringButton(const QString &text, const QJsonObject &motion, bool reduceMotion)
        : QPushButton(text), reduced(reduceMotion), pressMs(motion["pressMs"].toInt(90)),
          releaseMs(motion["releaseMs"].toInt(280)), overshoot(motion["overshoot"].toDouble(.65))
    {
        connect(&animation, &QVariantAnimation::valueChanged, this, [this](const QVariant &value) {
            depth = value.toReal();
            minDepth = qMin(minDepth, depth);
            maxDepth = qMax(maxDepth, depth);
            update();
        });
        connect(this, &QPushButton::pressed, this, [this] { animatePress(true); });
        connect(this, &QPushButton::released, this, [this] { animatePress(false); });
    }

    bool motionReduced() const {
#if QT_VERSION >= QT_VERSION_CHECK(6, 12, 0)
        if (QGuiApplication::styleHints()->accessibility()->motionPreference() == Qt::MotionPreference::ReducedMotion)
            return true;
#endif
        return reduced;
    }
    bool completedSpring() const { return maxDepth > .5 && minDepth < 0 && qAbs(depth) < .001; }
    int settleTime() const { return releaseMs + qMax(pressMs, 100) + 130; }

protected:
    void paintEvent(QPaintEvent *) override {
        QStylePainter painter(this);
        const QPointF center = QRectF(rect()).center();
        painter.translate(center.x(), center.y() + depth * 1.5);
        painter.scale(1 - .025 * depth, 1 - .045 * depth);
        painter.translate(-center);
        QStyleOptionButton option;
        initStyleOption(&option);
        painter.drawControl(QStyle::CE_PushButton, option);
    }

private:
    void animatePress(bool down) {
        animation.stop();
        if (motionReduced()) {
            depth = 0;
            update();
            return;
        }
        QEasingCurve curve(down ? QEasingCurve::OutCubic : QEasingCurve::OutBack);
        if (!down) curve.setOvershoot(overshoot);
        animation.setEasingCurve(curve);
        animation.setDuration(down ? pressMs : releaseMs);
        animation.setStartValue(depth);
        animation.setEndValue(down ? 1. : 0.);
        animation.start();
    }
    QVariantAnimation animation;
    bool reduced;
    int pressMs, releaseMs;
    qreal overshoot, depth = 0, minDepth = 0, maxDepth = 0;
};

int main(int argc, char **argv)
{
    QApplication app(argc, argv);
    QCommandLineParser options;
    options.addHelpOption();
    QCommandLineOption fontFile("font-file", "Gallery font file", "path", "typography/SUIT-Variable.ttf");
    QCommandLineOption output("output", "Output PNG", "path", "App-Styles.png");
    QCommandLineOption designFile("design", "Marshmallow design tokens", "path", "source/design.json");
    QCommandLineOption interactive("interactive", "Open the gallery and try its controls");
    QCommandLineOption reduced("reduced-motion", "Disable the gallery spring");
    options.addOptions({fontFile, output, designFile, interactive, reduced});
    options.process(app);
    QFile designSource(options.value(designFile));
    QJsonObject motion;
    if (designSource.open(QIODevice::ReadOnly))
        motion = QJsonDocument::fromJson(designSource.readAll()).object()["motion"].toObject();
    QFont uiFont = app.font();
    const int fontId = QFontDatabase::addApplicationFont(options.value(fontFile));
    const auto families = QFontDatabase::applicationFontFamilies(fontId);
    if (!families.isEmpty()) {
        uiFont.setFamily(families.first());
        uiFont.setStyleName({});
        uiFont.setWeight(QFont::Normal);
#if QT_VERSION >= QT_VERSION_CHECK(6, 7, 0)
        uiFont.setVariableAxis("wght", 430);
#endif
    }
    uiFont.setPointSize(12);
    app.setFont(uiFont);
    QMainWindow window;
    window.setWindowTitle("마시멜로 메모");
    auto *base = new QWidget;
    auto *layout = new QVBoxLayout(base);
    layout->setContentsMargins(24, 24, 24, 24);
    layout->setSpacing(16);

    auto *title = new QLabel("주말의 기록");
    auto heading = app.font();
    heading.setPointSize(23);
    heading.setWeight(QFont::DemiBold);
#if QT_VERSION >= QT_VERSION_CHECK(6, 7, 0)
    if (!families.isEmpty()) heading.setVariableAxis("wght", 650);
#endif
    title->setFont(heading);
    layout->addWidget(title);
    auto *search = new QLineEdit;
    search->setPlaceholderText("메모 검색");
    layout->addWidget(search);

    auto *content = new QHBoxLayout;
    content->setSpacing(20);
    auto *list = new QListWidget;
    list->addItems({"모든 메모", "즐겨찾기", "읽을 거리", "산책", "요리"});
    // Row metrics belong to the app. Resizing generic delegate backgrounds in QSS
    // can paint over adjacent rows in an existing view.
    for (int index = 0; index < list->count(); ++index) {
        list->item(index)->setSizeHint(QSize(180, 48));
    }
    list->setCurrentRow(3);
    list->setFixedWidth(224);
    content->addWidget(list);

    auto *tabs = new QTabWidget;
    auto *note = new QTextEdit;
    note->document()->setDocumentMargin(14);
    note->setHtml("<p style='font-size:16pt; font-weight:600'>토요일 산책</p>"
                  "<p>오전 열한 시, 다리 건너 작은 책방에서 만나기.<br>"
                  "강을 따라 천천히 걸으면 골목 끝에 빵집이 보인다.</p>"
                  "<p style='font-weight:600'>챙길 것</p>"
                  "<p>물병, 얇은 겉옷, 돌려줄 책 한 권</p>");
    tabs->addTab(note, "메모");
    tabs->addTab(new QWidget, "첨부");
    content->addWidget(tabs);
    layout->addLayout(content, 1);

    auto *actions = new QHBoxLayout;
    auto *cancel = new SpringButton("취소", motion, options.isSet(reduced));
    auto *save = new SpringButton("저장", motion, options.isSet(reduced));
    save->setDefault(true);
    actions->addStretch();
    actions->addWidget(cancel);
    actions->addWidget(save);
    layout->addLayout(actions);
    window.setCentralWidget(base);
    window.resize(900, 590);
    window.show();
    title->setForegroundRole(QPalette::Text);
    title->setPalette(search->palette());
    auto *listShadow = new QGraphicsDropShadowEffect(list);
    QColor shade = search->palette().text().color();
    shade.setAlphaF(.12);
    listShadow->setColor(shade);
    listShadow->setOffset(0, 2);
    listShadow->setBlurRadius(5);
    list->setGraphicsEffect(listShadow);
    base->setFocusPolicy(Qt::StrongFocus);
    base->setFocus();

    QString savedNote = note->toHtml();
    QObject::connect(save, &QPushButton::clicked, &window, [&] { savedNote = note->toHtml(); });
    QObject::connect(cancel, &QPushButton::clicked, &window, [&] { note->setHtml(savedNote); });
    QObject::connect(search, &QLineEdit::textChanged, list, [list](const QString &filter) {
        for (int i = 0; i < list->count(); ++i)
            list->item(i)->setHidden(!list->item(i)->text().contains(filter, Qt::CaseInsensitive));
    });
    if (options.isSet(interactive)) return app.exec();

    QTimer::singleShot(150, &app, [&] {
        const QRect selected = list->visualItemRect(list->item(3));
        const QRect next = list->visualItemRect(list->item(4));
        std::fprintf(stderr, "font=%s; button=%d; input=%d; row=%d; selected=%d..%d; next=%d..%d\n",
                     qPrintable(QFontInfo(uiFont).family()), save->height(), search->height(),
                     selected.height(), selected.top(), selected.bottom(), next.top(), next.bottom());
        if (app.styleSheet().isEmpty() || save->height() < 48 || cancel->height() < 48 ||
            search->height() < 48 || selected.height() != 48 || next.height() != 48 ||
            selected.intersects(next)) {
            app.exit(2);
            return;
        }
        QImage image(base->size(), QImage::Format_ARGB32_Premultiplied);
        image.fill(Qt::transparent);
        base->render(&image);
        const auto sample = [&](int rowY) {
            const QPoint point = list->viewport()->mapTo(base, QPoint(selected.right() - 18, rowY));
            return image.pixelColor(point);
        };
        const QRect plainRow = list->visualItemRect(list->item(1));
        const QColor viewColor = sample(plainRow.center().y());
        const bool paintContained = sample(selected.center().y()) != viewColor &&
                                    sample(selected.bottom() - 2) != viewColor &&
                                    sample(next.top()) == viewColor &&
                                    sample(next.top() + 2) == viewColor &&
                                    sample(next.center().y()) == viewColor;
        std::fprintf(stderr, "selection=%s; next=%s; view=%s; paint-contained=%d\n",
                     qPrintable(sample(selected.center().y()).name()),
                     qPrintable(sample(next.top() + 2).name()), qPrintable(viewColor.name()),
                     paintContained);
        if (!paintContained || !image.save(options.value(output))) { app.exit(3); return; }
        save->animateClick();
        QTimer::singleShot(save->settleTime(), &app, [&] {
            const bool motionPassed = save->motionReduced() || save->completedSpring();
            std::fprintf(stderr, "motion=%s; settled=%d\n", save->motionReduced() ? "reduced" : "spring",
                         motionPassed);
            app.exit(motionPassed ? 0 : 4);
        });
    });
    return app.exec();
}
