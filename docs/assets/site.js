/* Gianfilippo Cisternino — shared site script.
   APPS is the single list of apps: the header Apps menu is built from it.
   To add an app, add one entry (paths are relative to the site root; a missing language falls back to `en`). */
var APPS = [
    {
        id: 'holdings',
        name: 'Holdings',
        icon: 'assets/logo/logo-160.webp',
        url: { en: '', it: 'it/', es: 'es/', fr: 'fr/', de: 'de/' },
        tagline: {
            en: 'Private net-worth tracker',
            it: 'Patrimonio netto, in privato',
            es: 'Tu patrimonio neto, en privado',
            fr: 'Votre patrimoine net, en privé',
            de: 'Dein Nettovermögen, ganz privat'
        }
    }
];

(function () {
    var doc = document.documentElement;
    doc.classList.add('js');
    var lang = (doc.lang || 'en').slice(0, 2); // pick() falls back to en

    var script = document.currentScript || document.querySelector('script[src*="assets/site.js"]');
    var root = new URL('..', script.src).href; // .../assets/site.js → site root
    function pick(v) { return v && typeof v === 'object' ? (v[lang] != null ? v[lang] : v.en) : v; }
    function href(p) { return new URL(p, root).href; }
    function el(tag, attrs, children) {
        var n = document.createElement(tag);
        for (var k in attrs) { if (attrs[k] != null) n.setAttribute(k, attrs[k]); }
        (children || []).forEach(function (c) { n.appendChild(typeof c === 'string' ? document.createTextNode(c) : c); });
        return n;
    }
    var here = location.href.split('#')[0].replace(/index\.html$/, '');

    function appRow(app) {
        var url = href(pick(app.url));
        return el('a', { class: 'app-row', href: url, 'aria-current': url === here ? 'page' : null }, [
            el('img', { src: href(app.icon), alt: '', width: '40', height: '40' }),
            el('span', { class: 't' }, [el('strong', {}, [app.name]), el('span', {}, [pick(app.tagline)])])
        ]);
    }

    // ---- header Apps menu ----
    var header = document.querySelector('.site-header');
    var toggle = header && header.querySelector('.apps-toggle');
    var panel = header && header.querySelector('.apps-panel');
    if (toggle && panel) {
        var list = el('ul', {}, APPS.map(function (a) { return el('li', {}, [appRow(a)]); }));
        panel.insertBefore(list, panel.firstChild);
        toggle.setAttribute('role', 'button');
        toggle.setAttribute('aria-expanded', 'false');
        toggle.setAttribute('aria-controls', panel.id);
        function setOpen(open) {
            toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
            panel.hidden = !open;
        }
        toggle.addEventListener('click', function (e) { e.preventDefault(); setOpen(panel.hidden); });
        toggle.addEventListener('keydown', function (e) { if (e.key === ' ') { e.preventDefault(); setOpen(panel.hidden); } });
        document.addEventListener('click', function (e) { if (!panel.hidden && !toggle.contains(e.target) && !panel.contains(e.target)) setOpen(false); });
        document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !panel.hidden) { setOpen(false); toggle.focus(); } });
    }
    var menuBtn = header && header.querySelector('.menu-toggle');
    if (menuBtn) {
        menuBtn.addEventListener('click', function () {
            var open = header.classList.toggle('open');
            menuBtn.setAttribute('aria-expanded', open ? 'true' : 'false');
        });
    }
    // ---- language menu: a native <details>, closed by an outside click, Escape or tabbing away ----
    var langs = header && header.querySelector('details.site-lang');
    if (langs) {
        document.addEventListener('click', function (e) { if (!langs.contains(e.target)) langs.open = false; });
        document.addEventListener('keydown', function (e) {
            if (e.key === 'Escape' && langs.open) { langs.open = false; langs.querySelector('summary').focus(); }
        });
        langs.addEventListener('focusout', function (e) { if (e.relatedTarget && !langs.contains(e.relatedTarget)) langs.open = false; });
    }
    // ---- copy buttons: button[data-copy="<id>"] copies that element's text (T-891) ----
    Array.prototype.forEach.call(document.querySelectorAll('button[data-copy]'), function (btn) {
        var label = btn.textContent;
        var timer;
        function flash(text) {
            btn.textContent = text;
            clearTimeout(timer);
            timer = setTimeout(function () { btn.textContent = label; }, 2000);
        }
        function fallback(target) {
            var range = document.createRange();
            range.selectNodeContents(target);
            var sel = window.getSelection();
            sel.removeAllRanges();
            sel.addRange(range);
            var ok = false;
            try { ok = document.execCommand('copy'); } catch (e) { ok = false; }
            if (ok) sel.removeAllRanges();
            return ok;
        }
        btn.addEventListener('click', function () {
            var target = document.getElementById(btn.getAttribute('data-copy'));
            if (!target) return;
            var text = target.textContent;
            function failed() { if (!fallback(target)) flash(btn.getAttribute('data-failed')); else flash(btn.getAttribute('data-copied')); }
            if (navigator.clipboard && navigator.clipboard.writeText) {
                navigator.clipboard.writeText(text).then(function () { flash(btn.getAttribute('data-copied')); }, failed);
            } else { failed(); }
        });
    });
})();
