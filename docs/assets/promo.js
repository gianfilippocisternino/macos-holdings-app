/* Holdings product page: promo video (T-919). Vanilla, loaded with `defer` on the two home pages.
   - One <video>, created by this script, with ONE source: the 16:9 file, or the 9:16 Reel on narrow portrait
     screens (the media query is in data-mq on the frame). The other file is never requested; the poster
     <picture> in the HTML follows the same query in CSS, so the box never changes size.
   - Starts muted, looping, inline, only while the frame is in view; pauses when it leaves.
     No autoplay with prefers-reduced-motion, Save-Data or without IntersectionObserver: poster + play button.
   - Rotating the device (or resizing across the query) swaps the source, keeping position and play state.
   - Play/pause and sound buttons with localized labels (data-label-*); tapping the picture toggles pause. */
(function () {
    var QUERY = '(orientation: portrait) and (max-width: 900px)';
    function pickVariant(matches) { return matches ? 'reel' : 'land'; }
    window.HoldingsPromo = { QUERY: QUERY, pickVariant: pickVariant };

    var frame = document.querySelector('[data-promo]');
    if (!frame) return;
    var d = frame.dataset;
    var mq = window.matchMedia ? window.matchMedia(d.mq || QUERY) : null;
    var reduce = !!(window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches);
    var saveData = !!(navigator.connection && navigator.connection.saveData);
    var autoplay = !reduce && !saveData && 'IntersectionObserver' in window;

    var variant = pickVariant(mq && mq.matches), loadedVariant = null;
    var inView = false, userPaused = false;

    var ICON = {
        play: 'M8 5v14l11-7z',
        pause: 'M6 5h4v14H6zM14 5h4v14h-4z',
        soundOn: 'M3 9v6h4l5 4V5L7 9zM16.5 12a4.5 4.5 0 0 0-2.5-4v8a4.5 4.5 0 0 0 2.5-4zM14 3.2v2.1a7 7 0 0 1 0 13.4v2.1a9 9 0 0 0 0-17.6z',
        soundOff: 'M3 9v6h4l5 4V5L7 9zM16 9.4 17.4 8l2.1 2.1L21.6 8 23 9.4l-2.1 2.1L23 13.6 21.6 15l-2.1-2.1L17.4 15 16 13.6l2.1-2.1z'
    };
    function svg(main, alt) {
        function p(c, dd) { return '<path class="' + c + '" d="' + dd + '"/>'; }
        return '<svg viewBox="0 0 24 24" aria-hidden="true" focusable="false"><g class="i-main">' + p('', ICON[main]) + '</g>' +
            (alt ? '<g class="i-alt">' + p('', ICON[alt]) + '</g>' : '') + '</svg>';
    }
    function button(cls, icons, label) {
        var b = document.createElement('button');
        b.type = 'button'; b.className = cls; b.innerHTML = icons; b.setAttribute('aria-label', label);
        return b;
    }

    var video = document.createElement('video');
    video.className = 'promo-video';
    video.muted = true; video.defaultMuted = true; video.setAttribute('muted', '');
    video.loop = true; video.setAttribute('loop', '');
    video.setAttribute('playsinline', ''); video.playsInline = true;
    video.preload = 'none'; video.setAttribute('preload', 'none');
    video.setAttribute('aria-label', d.labelVideo || (frame.querySelector('.promo-poster img') || {}).alt || '');
    video.disablePictureInPicture = true;

    var big = button('promo-big', svg('play'), d.labelPlay);
    var toggle = button('promo-btn promo-play', svg('play', 'pause'), d.labelPlay);
    var sound = button('promo-btn promo-sound', svg('soundOff', 'soundOn'), d.labelSoundOn);
    frame.appendChild(video); frame.appendChild(big); frame.appendChild(toggle); frame.appendChild(sound);
    frame.classList.add('is-ready');

    function sourceOf(v) { return v === 'reel' ? d.srcReel : d.srcLand; }

    function sync() {
        var playing = !video.paused;
        toggle.setAttribute('aria-label', playing ? d.labelPause : d.labelPlay);
        big.setAttribute('aria-label', d.labelPlay);
        if (playing) toggle.setAttribute('data-alt', '1'); else toggle.removeAttribute('data-alt');
        var on = !video.muted;
        sound.setAttribute('aria-label', on ? d.labelSoundOff : d.labelSoundOn);
        if (on) sound.setAttribute('data-alt', '1'); else sound.removeAttribute('data-alt');
    }

    // Sets the source for the current variant (aborting any download of the other one) the first time and after a swap.
    function ensureSource(resumeAt) {
        if (loadedVariant === variant) return;
        loadedVariant = variant;
        video.preload = 'auto';
        video.src = sourceOf(variant);
        frame.classList.remove('is-shown');
        if (resumeAt > 0) {
            video.addEventListener('loadedmetadata', function onMeta() {
                video.removeEventListener('loadedmetadata', onMeta);
                try { video.currentTime = resumeAt * (video.duration || 0); } catch (e) { /* ignored */ }
            });
        }
    }

    function play() {
        ensureSource(0);
        var p = video.play();
        // AbortError = our own pause()/source swap interrupted the request: not a blocked autoplay, keep the controls
        if (p && p.catch) p.catch(function (e) { if (e && e.name === 'AbortError') return; frame.classList.remove('is-started'); sync(); });
    }
    function pause() { video.pause(); }

    video.addEventListener('playing', function () { frame.classList.add('is-shown', 'is-started'); sync(); });
    video.addEventListener('loadeddata', function () { frame.classList.add('is-shown'); });
    video.addEventListener('pause', sync);
    video.addEventListener('play', sync);
    video.addEventListener('volumechange', sync);
    video.addEventListener('error', function () {
        loadedVariant = null;                                      // let the next play request load the file again (e.g. after a network drop)
        frame.classList.remove('is-shown', 'is-started'); sync();
    });

    function userToggle() {
        if (video.paused) { userPaused = false; play(); } else { userPaused = true; pause(); }
    }
    big.addEventListener('click', userToggle);
    toggle.addEventListener('click', userToggle);
    video.addEventListener('click', userToggle);
    sound.addEventListener('click', function () {
        video.muted = !video.muted;
        if (!video.muted && video.paused && loadedVariant !== null && !userPaused) play();
        sync();
    });

    if (autoplay) {
        new IntersectionObserver(function (entries) {
            inView = entries[entries.length - 1].isIntersecting;
            if (inView && !userPaused) play();
            else if (!inView && loadedVariant !== null) pause();
        }, { threshold: 0.35 }).observe(frame);
    }

    function onQuery() {
        var next = pickVariant(mq.matches);
        if (next === variant) return;
        variant = next;
        if (loadedVariant === null) return;                       // nothing downloaded yet: only the poster changes
        var ratio = video.duration ? video.currentTime / video.duration : 0;
        var resume = !video.paused || (autoplay && inView && !userPaused);
        ensureSource(ratio);
        if (resume) play();
    }
    if (mq) { if (mq.addEventListener) mq.addEventListener('change', onQuery); else if (mq.addListener) mq.addListener(onQuery); }
    sync();
})();
