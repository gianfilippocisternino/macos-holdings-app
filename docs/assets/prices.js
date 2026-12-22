/* Holdings — in-app prices in the visitor's country.
   The HTML already carries the default prices (US on English pages, the page language's country on the others),
   so without JS, or when the country is unknown, nothing changes.
   The country is guessed on the device only, never by asking a server:
     1. the time zone (Intl.DateTimeFormat().resolvedOptions().timeZone) → country, via prices.json "zones"
        (a zone of a country with no storefront ends the guess: the defaults stay);
     2. only when the zone is unknown (UTC, Etc/…), the region of the browser languages (navigator.languages, e.g. de-CH → CH).
   Prices come from assets/prices.json (built by tools/fetch_prices.py from the App Store pages);
   every [data-price="<product>"] is rewritten with Intl.NumberFormat in that country's currency and
   every [data-price-note] explains that these are the prices in your country, final price on the App Store. */
(function () {
    var doc = document.documentElement;
    var lang = (doc.lang || 'en').slice(0, 2);
    var script = document.currentScript || document.querySelector('script[src*="assets/prices.js"]');
    if (!script || !window.fetch || !window.Intl || !Intl.NumberFormat) return;

    var NOTE = {
        en: 'Prices in your country ({country}); the final price is the one shown on the App Store.',
        it: 'Prezzi nel tuo paese ({country}); il prezzo finale è quello indicato sull\u2019App Store.',
        es: 'Precios en tu país ({country}); el precio final es el que se muestra en el App Store.',
        fr: 'Prix dans votre pays ({country}) ; le prix final est celui affiché sur l\u2019App Store.',
        de: 'Preise in deinem Land ({country}); es gilt der im App Store angezeigte Endpreis.'
    };

    if (!NOTE[lang]) lang = 'en';

    function regionOf(tag) {
        // Only an explicit region counts ("de-CH" → CH); a bare "de" says nothing about the country.
        try { if (Intl.Locale) { var r = new Intl.Locale(tag).region; if (r && /^[A-Z]{2}$/i.test(r)) return r.toUpperCase(); } } catch (e) {}
        var m = /^[a-z]{2,3}(?:[-_][A-Za-z]{4})?[-_]([A-Za-z]{2})(?:[-_]|$)/.exec(tag || '');
        return m ? m[1].toUpperCase() : null;
    }

    // Returns the storefront code to use, or null when the country cannot be told.
    function detectCountry(data, timeZone, languages) {
        function known(cc) {
            if (!cc) return null;
            if (data.countries[cc]) return cc;
            if (data.aliases && data.aliases[cc] && data.countries[data.aliases[cc]]) return data.aliases[cc];
            return null;
        }
        // A zone of a country without a storefront (Asia/Shanghai) answers too: the browser
        // language (often en-US) would otherwise pass for the visitor's country.
        if (data.zones[timeZone]) return known(data.zones[timeZone]);
        for (var i = 0; i < (languages || []).length; i++) {
            var cc = known(regionOf(languages[i]));
            if (cc) return cc;
        }
        return null;
    }

    function formatter(country, currency, wholeOnly) {
        var opts = { style: 'currency', currency: currency };
        if (wholeOnly) { opts.minimumFractionDigits = 0; opts.maximumFractionDigits = 0; }
        var locales = [lang + '-' + country, lang];
        try { return new Intl.NumberFormat(locales, opts); } catch (e) { return new Intl.NumberFormat(lang, opts); }
    }

    function apply(data, country) {
        var entry = data.countries[country];
        var prices = entry.p;
        // Countries where every price is a whole amount (JPY, CHF 4.00, INR 299…) read better without decimals.
        var wholeOnly = Object.keys(prices).every(function (k) { return prices[k] % 1 === 0; });
        var fmt = formatter(country, entry.cur, wholeOnly);
        var zero = formatter(country, entry.cur, true);
        document.querySelectorAll('[data-price]').forEach(function (el) {
            var key = el.getAttribute('data-price');
            var amount = key === 'free' ? 0 : prices[key];
            if (typeof amount !== 'number') return;
            el.textContent = (key === 'free' ? zero : fmt).format(amount);
        });
        var name = country;
        try { if (Intl.DisplayNames) name = new Intl.DisplayNames([lang], { type: 'region' }).of(country) || country; } catch (e) {}
        document.querySelectorAll('[data-price-note]').forEach(function (el) {
            el.textContent = NOTE[lang].replace('{country}', name);
        });
        doc.setAttribute('data-price-country', country);
    }

    window.HoldingsPrices = { detectCountry: detectCountry, regionOf: regionOf };

    if (!document.querySelector('[data-price]')) return;
    // Same ?v= as prices.js, so a price update reaches returning visitors (no stale cached JSON).
    var pricesUrl = new URL('prices.json', script.src);
    pricesUrl.search = new URL(script.src).search;
    fetch(pricesUrl.href, { credentials: 'omit' })
        .then(function (r) { return r.ok ? r.json() : null; })
        .then(function (data) {
            if (!data || !data.countries || !data.zones) return;
            var tz = '';
            try { tz = Intl.DateTimeFormat().resolvedOptions().timeZone || ''; } catch (e) {}
            var langs = navigator.languages && navigator.languages.length ? navigator.languages : [navigator.language];
            var country = detectCountry(data, tz, langs);
            if (country) apply(data, country);
        })
        .catch(function () { /* keep the default prices already in the HTML */ });
})();
