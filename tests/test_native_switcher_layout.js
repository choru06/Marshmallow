// SPDX-License-Identifier: MIT
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const {test} = require('node:test');
const logic = vm.createContext({});
vm.runInContext(fs.readFileSync(path.join(__dirname, '../companion-shell/standalone/SwitcherLayout.js'), 'utf8')
    .replace(/^\.pragma library\s*/m, ''), logic);

function check(width, height, body, control, count) {
    const m = logic.metrics(width, height, body, control, count);
    assert.ok(m.panelWidth <= width && m.panelHeight <= height, 'panel fits output');
    assert.ok(m.panelWidth > 0 && m.panelHeight > 0);
    if (count) {
        assert.ok(m.cardWidth >= 48 && m.cardHeight >= 48, 'touch target');
        assert.ok(m.cardWidth + 2 * m.pad <= m.panelWidth, 'one full card fits');
        assert.ok(m.headerHeight + m.headerGap + m.cardHeight + 2 * m.pad <= m.panelHeight);
        assert.ok(m.iconSize + m.iconGap + m.titleHeight + 2 * m.cardInset <= m.cardHeight);
        assert.ok(m.titleHeight > 0 && m.titleLines >= 1 && m.titleLines <= 2);
        assert.ok(m.iconSize <= m.cardWidth - 2 * m.cardInset);
    }
    return m;
}

test('standard landscape preserves the existing card and icon dimensions', () => {
    const m = check(1024, 720, 16, 16, 5);
    assert.equal(m.cardWidth, 168);
    assert.equal(m.cardHeight, 184);
    assert.equal(m.iconSize, 72);
    assert.equal(m.showBadge, true);
});

test('short landscape, portrait and enlarged text never push cards outside the panel', () => {
    for (const [w, h] of [[640, 240], [320, 240], [240, 320], [180, 120], [96, 96]]) {
        for (const scale of [1, 1.3, 2]) {
            const m = check(w, h, 16 * scale, 16 * scale, 20);
            assert.ok(m.panelWidth <= w && m.panelHeight <= h);
        }
    }
});

test('compact cards drop decoration before sacrificing the title and hit target', () => {
    const m = check(240, 120, 24, 28, 3);
    assert.equal(m.iconSize, 0);
    assert.equal(m.iconGap, 0);
    assert.equal(m.showBadge, false);
});

test('empty state stays inside narrow outputs and single window does not fill the screen', () => {
    check(180, 120, 24, 28, 0);
    const m = check(1024, 720, 16, 16, 1);
    assert.equal(m.panelWidth, m.cardWidth + 2 * m.pad);
});

test('margins yield before the 48px hit target whenever the output can fit it', () => {
    for (const [w, h] of [[48, 48], [50, 240], [240, 50], [53, 53], [60, 64]]) {
        check(w, h, 16, 16, 3);
    }
});

test('a temporarily unavailable output never produces negative dimensions', () => {
    for (const [w, h] of [[0, 0], [320, 0], [0, 240]]) {
        for (const count of [0, 5]) {
            const m = logic.metrics(w, h, 16, 16, count);
            assert.ok(m.panelWidth >= 0 && m.panelWidth <= w);
            assert.ok(m.panelHeight >= 0 && m.panelHeight <= h);
            assert.ok(m.cardWidth >= 0 && m.cardHeight >= 0 && m.titleHeight >= 0);
        }
    }
});

test('active badge reserves a separate band without shrinking the standard icon', () => {
    const m = logic.metrics(1024, 720, 16, 16, 5, 13);
    assert.equal(m.showBadge, true);
    assert.equal(m.iconSize, 72);
    assert.ok(m.badgeHeight >= 22 && m.badgeBand >= m.badgeHeight + 4);
    assert.ok(m.badgeBand + m.iconSize + m.iconGap + m.titleHeight + 2 * m.cardInset <= m.cardHeight);
});

test('compact and enlarged text cards preserve the current-window label inline', () => {
    for (const m of [logic.metrics(320, 240, 16, 16, 5, 13), logic.metrics(1024, 720, 21, 20, 5, 17)]) {
        assert.equal(m.showBadge, false);
        assert.equal(m.badgeBand, 0);
        assert.equal(logic.cardTitle('작업 문서', true, m.showBadge), '지금 · 작업 문서');
        assert.equal(logic.cardTitle('작업 문서', false, m.showBadge), '작업 문서');
    }
    assert.equal(logic.cardTitle('작업 문서', true, true), '작업 문서');
});
