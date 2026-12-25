/* The Tally forms of feedback.html and feedback.fr.html.
 *
 * Form ids come from scripts/tally_forms.py (one per form and language). A null id
 * keeps the section's fallback text (GitHub or e-mail) and embeds nothing, so the
 * page works before the forms exist. The `ref` parameter of the page URL (the
 * plugin menu, the README, a post...) is passed to the form's hidden `ref` field.
 *
 * Nothing is asked of Tally until the visitor clicks « Show the form »: from its first
 * line, Tally keeps an identifier of the visitor in the browser (localStorage, key
 * RESPONDENT) and reports to its error monitoring. The page says so beside the button.
 */
(function () {
    var FORMS = {
        usage:    { en: '0V85zP', fr: 'zEMv4Z' },
        review:   { en: '5X95ov', fr: 'db0VXD' },
        feature:  { en: 'laOZXV', fr: 'RWol1v' },
        testers:  { en: 'o9RQY5', fr: 'GepyaQ' },
        services: { en: 'YjGyXz', fr: 'Dqpy9X' }
    };

    // Tally renders these forms with their dashboard theme (LIGHT): the
    // `theme` query parameter does not override it. Their background is
    // transparent, so the box always keeps a light background via CSS and the
    // answers stay readable in the site's light and dark modes alike.
    var lang = (document.documentElement.lang || 'en').slice(0, 2) === 'fr' ? 'fr' : 'en';
    var ref = 'site';
    try {
        ref = (new URLSearchParams(window.location.search).get('ref') || 'site')
            .replace(/[^A-Za-z0-9_-]/g, '').slice(0, 40) || 'site';
    } catch (e) { /* old browser: keep "site" */ }

    var TEXTS = {
        en: {
            show: 'Show the form',
            note: 'This form is provided by Tally. If you show it, Tally stores an identifier in your browser, ' +
                'which lets it recognise you from one visit to the next.'
        },
        fr: {
            show: 'Afficher le formulaire',
            note: 'Ce formulaire est fourni par Tally. Si vous l’affichez, Tally enregistre dans votre navigateur ' +
                'un identifiant, qui lui permet de vous reconnaître d’une visite à l’autre.'
        }
    }[lang];

    var script = null;
    function loadFrames() {
        if (window.Tally && window.Tally.loadEmbeds) { window.Tally.loadEmbeds(); return; }
        // Their script is blocked or out of reach: the frame alone still works, without its automatic height.
        var frames = document.querySelectorAll('iframe[data-tally-src]:not([src])');
        for (var i = 0; i < frames.length; i++) { frames[i].src = frames[i].getAttribute('data-tally-src'); }
    }
    function loadTally() {
        if (script) {
            // Still on its way: its own onload takes every frame waiting by then.
            if (script.fmDone) { loadFrames(); }
            return;
        }
        script = document.createElement('script');
        script.src = 'https://tally.so/widgets/embed.js';
        script.async = true;
        script.onload = script.onerror = function () { script.fmDone = true; loadFrames(); };
        document.body.appendChild(script);
    }

    function show(box, id) {
        var frame = document.createElement('iframe');
        frame.setAttribute('data-tally-src', 'https://tally.so/embed/' + id +
            '?alignLeft=1&hideTitle=1&transparentBackground=1&dynamicHeight=1&ref=' +
            encodeURIComponent(ref));
        frame.setAttribute('width', '100%');
        frame.setAttribute('height', '420');
        frame.setAttribute('frameborder', '0');
        frame.setAttribute('title', box.getAttribute('data-fm-title') || 'Form');
        box.textContent = '';
        box.appendChild(frame);
        box.setAttribute('data-tally-theme', 'light');
        // The button that had the focus is gone: the form takes it.
        frame.focus();
        loadTally();
    }

    function offer(box, id) {
        var section = box.closest('section') || box.parentNode;
        var button = document.createElement('button');
        button.type = 'button';
        button.className = 'btn btn-primary';
        button.textContent = TEXTS.show;
        button.addEventListener('click', function () { show(box, id); });
        var note = document.createElement('p');
        note.className = 'cloud-form-note';
        note.textContent = TEXTS.note;
        box.appendChild(button);
        box.appendChild(note);
        box.hidden = false;
        var soon = section.querySelector('.fm-form-soon');
        var help = section.querySelector('.fm-form-help');
        if (soon) { soon.hidden = true; }
        if (help) { help.hidden = false; }
    }

    var boxes = document.querySelectorAll('[data-fm-form]');
    for (var i = 0; i < boxes.length; i++) {
        var id = (FORMS[boxes[i].getAttribute('data-fm-form')] || {})[lang];
        if (id) { offer(boxes[i], id); }
    }
})();
