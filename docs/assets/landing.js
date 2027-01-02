/* Holdings product page — motion (T-889). Vanilla, no dependencies, loaded with `defer`.
   - scroll reveals ([data-reveal] → .is-visible) with IntersectionObserver
   - opened from an ad (?ct=<known code>), the App Store links become Apple campaign links
   - on an iPhone Duo, the Duo device replaces the iPhone (hero and device row)
   - rotating screenshots in each device (.screen[data-rotate]) with crossfade, dots, pause off-screen
   - light tilt of the hero iPhone (fine pointers only) and scroll parallax of the iPad/iPhone stage
   prefers-reduced-motion: no auto-rotation, no tilt/parallax; content is never hidden. */
(function () {
    var root = document.documentElement;
    var mq = window.matchMedia ? window.matchMedia('(prefers-reduced-motion: reduce)') : null;
    var reduce = !!(mq && mq.matches);
    var hasIO = 'IntersectionObserver' in window;
    var lang = (root.lang || 'en').slice(0, 2);

    // ---- ad campaigns: App Store links carry the ad's code ----------------------
    // Each Instagram ad opens the page with ?ct=<code>; App Store Connect counts the downloads per code.
    // Only the codes listed here are accepted, and the link is built from these constants: nothing else
    // is copied from the address. No cookie, no storage, no request. The link names no country, so the
    // App Store isn't pinned to the US one for the ads shown elsewhere.
    var campaign = (/[?&]ct=(igads-reel60|igads-etf|igads-calc)(?=&|$)/.exec(location.search) || [])[1];
    if (campaign) {
        var storeLinks = document.querySelectorAll('a[href^="https://apps.apple.com/"][href$="/id6771145916"]');
        Array.prototype.forEach.call(storeLinks, function (a) {
            a.setAttribute('href', 'https://apps.apple.com/app/apple-store/id6771145916?pt=128648065&ct=' + campaign + '&mt=8');
        });
    }

    // ---- iPhone Duo: show the Duo device instead of the iPhone ------------------
    // No browser API names the model, so the Duo is told by its screen: an iPhone user agent, @3x, and
    // screen points (portrait, either order) of the outer display (closed, 466x678) or the inner one
    // (open, 669x951), ±2 pt (sizes from the iPhone Duo simulator profile). Display Zoom changes these
    // sizes, so a zoomed Duo gets the iPhone; nothing else matches them. ?device=duo|iphone forces it (tests).
    // Runs before the rotators: the unused figures are removed, so every data-rotate key stays unique.
    function isDuo(ua, w, h, dpr) {
        if (!/iPhone/.test(ua || '') || Math.round(dpr || 0) !== 3) return false;
        var a = Math.min(w, h), b = Math.max(w, h);
        function near(x, y) { return Math.abs(a - x) <= 2 && Math.abs(b - y) <= 2; }
        return near(466, 678) || near(669, 951);
    }
    window.HoldingsDevice = { isDuo: isDuo };
    var forced = (/[?&]device=(duo|iphone)\b/.exec(location.search) || [])[1];
    var duo = forced ? forced === 'duo'
        : isDuo(navigator.userAgent, screen.width, screen.height, window.devicePixelRatio);
    document.querySelectorAll(duo ? '.device-iphone' : '.device-duo').forEach(function (f) { f.parentNode.removeChild(f); });
    if (duo) {
        document.querySelectorAll('.device-duo').forEach(function (f) { f.hidden = false; });
        var firstChip = document.querySelector('.device-duo .shot[data-chip]');
        var chipText = document.querySelector('.hero-chip span');
        if (firstChip && chipText) chipText.textContent = firstChip.getAttribute('data-chip');
    }

    var hero = document.querySelector('.hero');
    if (hero) requestAnimationFrame(function () { hero.classList.add('is-in'); });

    // ---- scroll reveals ---------------------------------------------------------
    var items = document.querySelectorAll('[data-reveal]');
    if (reduce || !hasIO) {
        items.forEach(function (el) { el.classList.add('is-visible'); });
    } else {
        var io = new IntersectionObserver(function (entries) {
            entries.forEach(function (e) {
                if (e.isIntersecting) { e.target.classList.add('is-visible'); io.unobserve(e.target); }
            });
        }, { rootMargin: '0px 0px -8% 0px' });
        items.forEach(function (el) { io.observe(el); });
    }
    root.classList.add('ready');

    // ---- rotating screenshots -------------------------------------------------
    var chip = document.querySelector('.hero-chip span');
    var dotLabel = ({ it: 'Mostra schermata ', es: 'Mostrar pantalla ', fr: 'Afficher l’écran ', de: 'Bildschirm anzeigen ' })[lang] || 'Show screen ';
    document.querySelectorAll('.screen[data-rotate]').forEach(function (screen, gi) {
        var shots = Array.prototype.slice.call(screen.querySelectorAll('.shot'));
        if (shots.length < 2) return;
        var idx = 0;
        shots.forEach(function (s, i) { if (s.classList.contains('is-active')) idx = i; });
        var isHero = !!screen.closest('.hero');
        var dots = [];
        // data-rotate keys are unique per page; the dots are not always a sibling of the device (hero: .hero-tilt wraps it)
        var holder = document.querySelector('.shot-dots[data-for="' + screen.getAttribute('data-rotate') + '"]');

        function sync() {
            shots.forEach(function (s, i) {
                var on = i === idx;
                s.classList.toggle('is-active', on);
                s.parentNode.setAttribute('aria-hidden', on ? 'false' : 'true');
            });
            dots.forEach(function (d, i) { d.setAttribute('aria-pressed', i === idx ? 'true' : 'false'); });
            if (isHero && chip) {
                var text = shots[idx].getAttribute('data-chip');
                if (reduce) { chip.textContent = text; return; }
                chip.classList.add('is-out');
                setTimeout(function () { chip.textContent = text; chip.classList.remove('is-out'); }, 250);
            }
        }
        function go(i) {
            idx = (i + shots.length) % shots.length;
            // a not-yet-loaded lazy shot would flash empty: load it before it fades in
            var img = shots[idx];
            if (img.loading === 'lazy') img.loading = 'eager';
            sync();
        }
        if (holder) {
            shots.forEach(function (s, i) {
                var b = document.createElement('button');
                b.type = 'button';
                b.setAttribute('aria-label', dotLabel + (i + 1) + ': ' + (s.getAttribute('data-chip') || s.alt));
                b.addEventListener('click', function () { userTook = true; go(i); plan(); });
                holder.appendChild(b);
                dots.push(b);
            });
        }
        shots.forEach(function (s, i) { s.parentNode.setAttribute('aria-hidden', i === idx ? 'false' : 'true'); });
        dots.forEach(function (d, i) { d.setAttribute('aria-pressed', i === idx ? 'true' : 'false'); });
        if (reduce) return;

        // auto-advance only while visible, the tab is shown, not hovered/focused, and until a dot is used
        var visible = !hasIO, hovered = false, userTook = false, timer = null;
        var device = screen.closest('.device');
        var area = holder ? [device, holder] : [device];
        area.forEach(function (n) {
            n.addEventListener('mouseenter', function () { hovered = true; plan(); });
            n.addEventListener('mouseleave', function () { hovered = false; plan(); });
            n.addEventListener('focusin', function () { hovered = true; plan(); });
            n.addEventListener('focusout', function () { hovered = false; plan(); });
        });
        function plan() {
            var run = visible && !hovered && !userTook && !document.hidden;
            if (run && !timer) timer = setInterval(function () { go(idx + 1); }, 4200 + gi * 600);
            if (!run && timer) { clearInterval(timer); timer = null; }
        }
        document.addEventListener('visibilitychange', plan);
        if (hasIO) {
            new IntersectionObserver(function (entries) {
                visible = entries[0].isIntersecting; plan();
            }, { threshold: 0.25 }).observe(device);
        }
        plan();
    });

    // ---- section bar ------------------------------------------------------------
    var navBar = document.querySelector('.product-nav');
    var navList = document.querySelector('.product-nav ul');
    var navLinks = navList ? Array.prototype.slice.call(navList.querySelectorAll('a[href^="#"]')) : [];
    var navTargets = navLinks.map(function (a) { return document.getElementById(a.getAttribute('href').slice(1)); });

    // ---- section bar on narrow screens: one row while scrolling down -------------
    // Under 980 px the links hang in a second row under the bar (landing.css). It hides while the page
    // scrolls down (.is-compact) and comes back on a scroll up, near the top, or when a link gets focus.
    // An in-page jump hides it first and keeps it hidden until the scroll settles, so the target lands
    // just below the one-row bar (.js [id] scroll-margin-top). Runs with reduced motion too (no transition).
    var compact = false;
    if (navBar && navList) {
        var NEAR_TOP = 80, STEP = 12;
        var lastY = window.scrollY, travel = 0, jumping = false, settle = 0;
        function setCompact(on) {
            if (on === compact) return;
            compact = on;
            navBar.classList.toggle('is-compact', on);
        }
        function endJumpLater() {
            clearTimeout(settle);
            settle = setTimeout(function () { jumping = false; lastY = window.scrollY; travel = 0; }, 180);
        }
        function onBarScroll() {
            var y = window.scrollY;
            if (jumping) { lastY = y; endJumpLater(); return; }
            var d = y - lastY;
            lastY = y;
            if (y <= NEAR_TOP) { travel = 0; setCompact(false); return; }
            travel = (d > 0) === (travel > 0) ? travel + d : d;
            if (travel > STEP) setCompact(true);
            else if (travel < -STEP) setCompact(false);
        }
        document.addEventListener('click', function (e) {
            // a click that opens a new tab or that a handler cancelled does not move this page
            if (e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
            var a = e.target.closest ? e.target.closest('a[href^="#"]') : null;
            var id = a ? a.getAttribute('href').slice(1) : '';
            var t = id && document.getElementById(id);
            if (!t) return;
            // Chrome focuses a tapped/clicked link, and :focus-within would then keep the link row
            // open for the rest of the scroll; keyboard activation (detail 0) keeps its focus.
            if (e.detail && navList.contains(a)) a.blur();
            var top = t.getBoundingClientRect().top + window.scrollY - (parseFloat(getComputedStyle(t).scrollMarginTop) || 0);
            if (top <= NEAR_TOP) return;
            setCompact(true);
            jumping = true;
            endJumpLater(); // in case the page does not move at all
        });
        if (window.scrollY > NEAR_TOP) setCompact(true);
        window.addEventListener('scroll', onBarScroll, { passive: true });
    }

    // ---- section bar: mark the section in view (aria-current) -------------------
    // The current section is the last one whose top has passed under the sticky bar.
    // On narrow screens the bar scrolls sideways: keep the current link in view.
    if (navLinks.length) {
        var spyPending = false, current = null;
        function spy() {
            spyPending = false;
            // the line under the bar, and under the link row while it shows
            var line = Math.max(navBar ? navBar.getBoundingClientRect().bottom : 0,
                compact ? 0 : navList.getBoundingClientRect().bottom) + 24;
            var found = null;
            navTargets.forEach(function (t, i) { if (t && t.getBoundingClientRect().top <= line) found = navLinks[i]; });
            if (found === current) return;
            if (current) current.removeAttribute('aria-current');
            current = found;
            if (current) {
                current.setAttribute('aria-current', 'true');
                if (navList.scrollWidth > navList.clientWidth) {
                    var l = current.offsetLeft - navList.offsetLeft, w = current.offsetWidth;
                    if (l < navList.scrollLeft || l + w > navList.scrollLeft + navList.clientWidth)
                        navList.scrollTo({ left: Math.max(0, l - 24), behavior: reduce ? 'auto' : 'smooth' });
                }
            }
        }
        function onSpyScroll() { if (!spyPending) { spyPending = true; requestAnimationFrame(spy); } }
        window.addEventListener('scroll', onSpyScroll, { passive: true });
        window.addEventListener('resize', onSpyScroll, { passive: true });
        spy();
    }

    if (reduce) return;

    // ---- light tilt of the hero iPhone (mouse/trackpad only) -------------------
    var tilt = document.querySelector('.hero-tilt');
    if (tilt && hero && window.matchMedia('(hover: hover) and (pointer: fine)').matches) {
        var raf = 0, rx = 0, ry = 0;
        hero.addEventListener('pointermove', function (e) {
            var r = hero.getBoundingClientRect();
            ry = ((e.clientX - r.left) / r.width - 0.5) * 10;   // ±5°
            rx = -((e.clientY - r.top) / r.height - 0.5) * 6;   // ±3°
            if (!raf) raf = requestAnimationFrame(function () {
                raf = 0;
                tilt.style.transform = 'rotateX(' + rx.toFixed(2) + 'deg) rotateY(' + ry.toFixed(2) + 'deg)';
            });
        });
        hero.addEventListener('pointerleave', function () { tilt.style.transform = ''; });
    }

    // ---- scroll parallax of the device stage -----------------------------------
    var stage = document.querySelector('.stage');
    var movers = stage ? stage.querySelectorAll('[data-parallax]') : [];
    if (movers.length && hasIO) {
        var on = false, pending = false;
        function update() {
            pending = false;
            var r = stage.getBoundingClientRect();
            var vh = window.innerHeight || 1;
            var p = Math.max(-1, Math.min(1, (r.top + r.height / 2 - vh / 2) / vh)); // -1 … 1, 0 = centered
            movers.forEach(function (m) {
                m.style.transform = 'translate3d(0,' + (p * parseFloat(m.getAttribute('data-parallax'))).toFixed(1) + 'px,0)';
            });
        }
        function onScroll() { if (on && !pending) { pending = true; requestAnimationFrame(update); } }
        new IntersectionObserver(function (entries) { on = entries[0].isIntersecting; if (on) onScroll(); }).observe(stage);
        window.addEventListener('scroll', onScroll, { passive: true });
        window.addEventListener('resize', onScroll, { passive: true });
    }
})();
