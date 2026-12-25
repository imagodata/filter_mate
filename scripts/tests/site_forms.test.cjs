// Run with: node --test scripts/tests/site_forms.test.cjs
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const source = fs.readFileSync(path.resolve(__dirname, '../../website/assets/fm-forms.js'), 'utf8');

class Node {
    constructor(tag) { this.tag = tag; this.children = []; this.attributes = {}; this.events = {}; this.hidden = false; this.text = ''; }
    set textContent(value) { this.text = value; this.children = []; }
    get textContent() { return this.text; }
    setAttribute(name, value) { this.attributes[name] = String(value); }
    getAttribute(name) { return name in this.attributes ? this.attributes[name] : null; }
    appendChild(child) { this.children.push(child); return child; }
    addEventListener(name, callback) { this.events[name] = callback; }
    focus() { this.focused = true; }
}

function open({ lang = 'fr', forms = ['usage', 'review'], search = '' } = {}) {
    const window = { location: { search } };
    const body = new Node('body');
    const sections = forms.map((name) => {
        const section = { soon: new Node('p'), help: new Node('p'), box: new Node('div') };
        section.help.hidden = true;
        section.box.hidden = true;
        section.box.setAttribute('data-fm-form', name);
        section.box.closest = () => ({ querySelector: (css) => (css === '.fm-form-soon' ? section.soon : section.help) });
        return section;
    });
    const waiting = () => sections.flatMap((s) => s.box.children).filter((n) => n.tag === 'iframe' && !n.src);
    vm.runInNewContext(source, {
        window, URLSearchParams, encodeURIComponent,
        document: {
            documentElement: { lang }, body,
            createElement: (tag) => new Node(tag),
            querySelectorAll: (css) => (css === '[data-fm-form]' ? sections.map((s) => s.box) : waiting()),
        },
    });
    return { window, body, sections, waiting, click: (i) => sections[i].box.children[0].events.click() };
}

test('an opened page asks nothing of Tally and says what a click does', () => {
    const { body, sections } = open();
    assert.equal(body.children.length, 0);
    for (const { box, soon, help } of sections) {
        assert.deepEqual(box.children.map((n) => n.tag), ['button', 'p']);
        assert.equal(box.children[0].text, 'Afficher le formulaire');
        assert.match(box.children[1].text, /identifiant/);
        assert.deepEqual([box.hidden, soon.hidden, help.hidden], [false, true, false]);
    }
    assert.equal(open({ lang: 'en' }).sections[0].box.children[0].text, 'Show the form');
});

test('a click loads that form only, with its ref, and gives it the focus', () => {
    const page = open({ search: '?ref=plugin-menu' });
    page.click(0);
    const [frame] = page.sections[0].box.children;
    assert.equal(page.sections[0].box.children.length, 1);
    assert.match(frame.getAttribute('data-tally-src'), /^https:\/\/tally\.so\/embed\/zEMv4Z\?.*&ref=plugin-menu$/);
    assert.equal(frame.focused, true);
    assert.equal(page.sections[1].box.children[0].tag, 'button');
    assert.deepEqual(page.body.children.map((n) => n.src), ['https://tally.so/widgets/embed.js']);
});

test('a second form uses the same script, whether it has arrived or not', () => {
    const page = open({ forms: ['usage', 'review', 'feature'] });
    let loads = 0;
    page.click(0);
    page.click(1);
    assert.equal(page.body.children.length, 1);
    page.window.Tally = { loadEmbeds: () => { loads += 1; page.waiting().forEach((frame) => { frame.src = 'tally'; }); } };
    page.body.children[0].onload();
    assert.equal(loads, 1);
    page.click(2);
    assert.equal(loads, 2);
    assert.equal(page.body.children.length, 1);
    assert.equal(page.waiting().length, 0);
});

test('without the script of Tally the frame still opens the form', () => {
    const page = open();
    page.click(0);
    page.body.children[0].onerror();
    const [frame] = page.sections[0].box.children;
    assert.equal(frame.src, frame.getAttribute('data-tally-src'));
    page.click(1);
    assert.equal(page.waiting().length, 0);
});
