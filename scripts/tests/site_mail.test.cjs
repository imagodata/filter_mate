// Run with: node --test scripts/tests/site_mail.test.cjs
const { test } = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

// The part of fm.js that deals with the addresses, alone: the rest needs a whole page.
const source = fs.readFileSync(path.resolve(__dirname, '../../website/assets/fm.js'), 'utf8');
const part = source.match(/document\.querySelectorAll\('\.fm-mail'\)[\s\S]*?\n {4}\}\);/)[0];

function shown(text, french) {
    const events = {};
    const made = [];
    const said = { textContent: text, after(button) { this.next = button; }, replaceWith(link) { this.now = link; } };
    const createElement = (tag) => {
        const node = { tag, addEventListener: (name, act) => { events[name] = act; }, focus() { this.focused = true; }, remove() { this.gone = true; } };
        made.push(node);
        return node;
    };
    vm.runInNewContext(part, { french, document: { createElement, querySelectorAll: () => [said] } });
    return { said, made, click: () => events.click() };
}

test('an address is put together only when somebody asks for it', () => {
    for (const [text, french, label] of [
        ['a.b+c (arobase) mon-domaine (point) co (point) fr', true, 'Afficher l’adresse'],
        ['a.b+c (at) mon-domaine (dot) co (dot) fr', false, 'Show the address']]) {
        const page = shown(text, french);
        assert.equal(page.said.next.textContent, label);
        assert.equal(page.said.now, undefined);
        assert.deepEqual(page.made.map((node) => node.tag), ['button']);
        page.click();
        const link = page.said.now;
        assert.equal(link.textContent, 'a.b+c@mon-domaine.co.fr');
        assert.equal(link.href, 'mailto:a.b+c@mon-domaine.co.fr');
        assert.ok(link.focused && page.said.next.gone);
    }
});
