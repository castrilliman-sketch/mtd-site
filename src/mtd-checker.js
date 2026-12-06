/* Do I need MTD? checker. Client-side only: no network, no tracking, nothing stored.
   Decision rules follow GOV.UK guidance last checked 5 December 2026.
   The same check() function is used on the page and in scripts/test_mtd_checker.js. */
(function (root) {
  var THRESHOLDS = [
    { key: 'y2024', year: '2024 to 2025', over: 50000, start: '6 April 2026', startISO: '2026-04-06' },
    { key: 'y2025', year: '2025 to 2026', over: 30000, start: '6 April 2027', startISO: '2027-04-06' },
    { key: 'y2026', year: '2026 to 2027', over: 20000, start: '6 April 2028', startISO: '2028-04-06' }
  ];

  function parseMoney(raw) {
    if (raw === null || raw === undefined) return { ok: true, value: null };
    var s = String(raw).trim();
    if (!s) return { ok: true, value: null };
    s = s.replace(/£/g, '').replace(/,/g, '').replace(/\s/g, '');
    if (!/^\d+(\.\d{1,2})?$/.test(s)) return { ok: false, value: null };
    return { ok: true, value: Number(s) };
  }

  function earliestStart(incomes, todayISO) {
    var hits = [];
    for (var i = 0; i < THRESHOLDS.length; i++) {
      var t = THRESHOLDS[i];
      var n = incomes[t.key];
      if (n === null || n === undefined) continue;
      if (n > t.over) hits.push(t);
    }
    if (!hits.length) return null;
    hits.sort(function (a, b) { return a.startISO < b.startISO ? -1 : 1; });
    var t = hits[0];
    return {
      threshold: t,
      alreadyStarted: t.startISO <= todayISO
    };
  }

  function underAllKnown(incomes) {
    var known = 0;
    for (var i = 0; i < THRESHOLDS.length; i++) {
      var n = incomes[THRESHOLDS[i].key];
      if (n === null || n === undefined) continue;
      known += 1;
      if (n > THRESHOLDS[i].over) return false;
    }
    return known > 0;
  }

  function latestKnownAtOrUnder20k(incomes) {
    var last = null;
    for (var i = 0; i < THRESHOLDS.length; i++) {
      var n = incomes[THRESHOLDS[i].key];
      if (n === null || n === undefined) continue;
      last = n;
    }
    return last !== null && last <= 20000;
  }

  function check(input) {
    var todayISO = input.today || '2026-12-05';
    var incomes = input.incomes || {};
    var sources = {
      eligibility: 'https://www.gov.uk/guidance/find-out-if-and-when-you-need-to-use-making-tax-digital-for-income-tax',
      qualifying: 'https://www.gov.uk/guidance/work-out-your-qualifying-income-for-making-tax-digital-for-income-tax',
      exemption: 'https://www.gov.uk/guidance/find-out-if-you-can-get-an-exemption-from-making-tax-digital-for-income-tax'
    };

    if (input.onSa !== true && input.onSa !== false) {
      return { status: 'error', headline: 'Please answer whether you are a sole trader or landlord registered for Self Assessment.', detail: '', startISO: null, sources: sources, compare: null };
    }
    if (input.incomeSource !== 'sole' && input.incomeSource !== 'property' && input.incomeSource !== 'both' && input.incomeSource !== 'none') {
      return { status: 'error', headline: 'Please say where your income comes from, or that you no longer receive self-employment or property income.', detail: '', startISO: null, sources: sources, compare: null };
    }

    if (input.onSa === false) {
      return {
        status: 'not-in-scope',
        headline: 'You probably do not need to use Making Tax Digital for Income Tax.',
        detail: 'It applies to sole traders and landlords who are registered for Self Assessment and have qualifying income over the threshold. Partnerships will need to use it later; HMRC has not set that date yet. If your situation is unusual, check GOV.UK or HMRC\'s own checker.',
        startISO: null,
        sources: sources,
        compare: null
      };
    }

    if (input.incomeSource === 'none') {
      return {
        status: 'may-not-need',
        headline: 'You may not need to use Making Tax Digital for Income Tax.',
        detail: 'GOV.UK says that if all your self-employment and property income ceased before 6 April 2026, you will not need to use it. You must still send a Self Assessment tax return for the relevant tax year. If you have not told HMRC that the income has stopped, GOV.UK says to contact HMRC.',
        startISO: null,
        sources: sources,
        compare: null
      };
    }

    var parsed = {};
    var missingAll = true;
    for (var i = 0; i < THRESHOLDS.length; i++) {
      var t = THRESHOLDS[i];
      var m = parseMoney(incomes[t.key]);
      if (!m.ok) {
        return { status: 'error', headline: 'Please check the figure for the ' + t.year + ' tax year. Use pounds only, for example 25000 or £25,000.', detail: '', startISO: null, sources: sources, compare: null };
      }
      parsed[t.key] = m.value;
      if (m.value !== null) missingAll = false;
    }
    if (missingAll) {
      return { status: 'error', headline: 'Enter your qualifying income for at least one tax year.', detail: 'Qualifying income is your self-employment plus property income before expenses, from the tax return for that year. Pay, dividends, pensions and a partner\'s share of partnership profit do not count.', startISO: null, sources: sources, compare: null };
    }

    var compare = input.incomeSource === 'property' ? 'landlord' : (input.incomeSource === 'sole' ? 'sole' : 'both');
    var hit = earliestStart(parsed, todayISO);
    if (hit) {
      var already = hit.alreadyStarted;
      return {
        status: already ? 'already-started' : 'will-need',
        headline: already
          ? 'You should already be using Making Tax Digital for Income Tax, from ' + hit.threshold.start + '.'
          : 'You need to use Making Tax Digital for Income Tax from ' + hit.threshold.start + '.',
        detail: 'That is because your qualifying income was over £' + hit.threshold.over.toLocaleString('en-GB') + ' in the ' + hit.threshold.year + ' tax year. HMRC may write to you, but GOV.UK says it is still your responsibility to check and sign up if you have not had a letter. Some people are exempt, for example if they are digitally excluded. This is guidance only, not tax advice.',
        startISO: hit.threshold.startISO,
        start: hit.threshold.start,
        year: hit.threshold.year,
        over: hit.threshold.over,
        sources: sources,
        compare: compare
      };
    }

    if (parsed.y2026 === null && underAllKnown(parsed)) {
      var nextNote = '';
      if (parsed.y2025 !== null && parsed.y2025 <= 30000) {
        nextNote = ' Based on the 2025 to 2026 figure, you do not need to start from 6 April 2027. Whether you need to start from 6 April 2028 depends on whether your qualifying income for 2026 to 2027 is over £20,000.';
      } else if (parsed.y2024 !== null && parsed.y2024 <= 50000 && parsed.y2025 === null) {
        nextNote = ' Based on the 2024 to 2025 figure, you did not need to start from 6 April 2026. Whether you need to start later depends on your 2025 to 2026 and 2026 to 2027 qualifying income.';
      }
      return {
        status: 'not-yet',
        headline: 'From the figures you entered, you do not yet need to use Making Tax Digital for Income Tax.',
        detail: 'The thresholds are over £50,000 in 2024 to 2025 (start 6 April 2026), over £30,000 in 2025 to 2026 (start 6 April 2027), and over £20,000 in 2026 to 2027 (start 6 April 2028).' + nextNote + ' If your qualifying income is £20,000 or less, you are automatically exempt, but you still send a Self Assessment tax return.',
        startISO: null,
        sources: sources,
        compare: compare
      };
    }

    if (latestKnownAtOrUnder20k(parsed) && underAllKnown(parsed)) {
      return {
        status: 'exempt',
        headline: 'You are automatically exempt from Making Tax Digital for Income Tax.',
        detail: 'GOV.UK says you do not need to use it if your qualifying income is £20,000 or less. You still need to send a Self Assessment tax return as normal. If a later year\'s qualifying income goes over £20,000, that can change.',
        startISO: null,
        sources: sources,
        compare: compare
      };
    }

    return {
      status: 'not-yet',
      headline: 'From the figures you entered, you do not yet need to use Making Tax Digital for Income Tax.',
      detail: 'The thresholds are over £50,000 in 2024 to 2025 (start 6 April 2026), over £30,000 in 2025 to 2026 (start 6 April 2027), and over £20,000 in 2026 to 2027 (start 6 April 2028). You still need to send a Self Assessment tax return.',
      startISO: null,
      sources: sources,
      compare: compare
    };
  }

  function radioValue(form, name) {
    var el = form.querySelector('input[name="' + name + '"]:checked');
    return el ? el.value : '';
  }

  function resultHtml(r) {
    var cls = 'info';
    if (r.status === 'error') cls = 'note';
    if (r.status === 'already-started' || r.status === 'will-need') cls = 'note';
    var html = '<div class="' + cls + ' checker-out"><h3>' + escapeHtml(r.headline) + '</h3>';
    if (r.detail) html += '<p>' + escapeHtml(r.detail) + '</p>';
    html += '<p class="disclose">This is guidance only, not tax advice. This site is not affiliated with HMRC. Check your position on GOV.UK or with a qualified adviser before you act.</p>';
    html += '<p class="cta">';
    if (r.compare === 'landlord') {
      html += '<a class="btn" href="/?f=uk_property#directory">See landlord software</a> ';
    } else if (r.compare === 'sole') {
      html += '<a class="btn" href="/?f=sole_trader#directory">See sole trader software</a> ';
    } else if (r.compare === 'both') {
      html += '<a class="btn" href="/?f=uk_property&amp;f=sole_trader#directory">See software for both</a> ';
    }
    html += '<a class="btn ghost" href="/#directory">Compare all software</a></p>';
    html += '<p>Also useful: <a href="/mtd-deadlines/">MTD deadlines for 2026 to 2027</a>';
    if (r.startISO === '2027-04-06') html += ', and <a href="/guides/sign-up-mtd-april-2027/">signing up from April 2027</a>';
    html += '. You can also use <a href="https://www.tax.service.gov.uk/guidance/check-if-you-need-to-use-making-tax-digital-for-income-tax">HMRC\'s own checker</a>.</p>';
    html += '<p class="disclose">Sources: <a href="' + r.sources.eligibility + '">GOV.UK, Find out if and when you need to use Making Tax Digital for Income Tax</a>; <a href="' + r.sources.qualifying + '">Work out your qualifying income</a>; <a href="' + r.sources.exemption + '">Find out if you can get an exemption</a>.</p>';
    html += '</div>';
    return html;
  }

  function escapeHtml(s) {
    return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
  }

  function bind() {
    var form = document.getElementById('mtd-need-form');
    if (!form) return;
    var box = document.getElementById('checker-result');
    var signup = document.getElementById('checker-signup');
    var today = (form.getAttribute('data-today') || '').trim();
    form.addEventListener('submit', function (e) {
      e.preventDefault();
      var result = check({
        today: today,
        onSa: radioValue(form, 'on-sa') === 'yes' ? true : (radioValue(form, 'on-sa') === 'no' ? false : null),
        incomeSource: radioValue(form, 'income-source') || null,
        incomes: {
          y2024: (form.elements['y2024'] && form.elements['y2024'].value) || '',
          y2025: (form.elements['y2025'] && form.elements['y2025'].value) || '',
          y2026: (form.elements['y2026'] && form.elements['y2026'].value) || ''
        }
      });
      if (box) {
        box.hidden = false;
        box.innerHTML = resultHtml(result);
        box.focus && box.focus();
        if (box.scrollIntoView) box.scrollIntoView({ behavior: (window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth'), block: 'nearest' });
      }
      if (signup && result.status !== 'error') signup.hidden = false;
    });
  }

  var api = { check: check, parseMoney: parseMoney, THRESHOLDS: THRESHOLDS, resultHtml: resultHtml };
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  } else {
    root.mtdNeed = api;
    if (root.document) {
      if (root.document.readyState === 'loading') {
        root.document.addEventListener('DOMContentLoaded', bind);
      } else {
        bind();
      }
    }
  }
})(typeof window !== 'undefined' ? window : (typeof global !== 'undefined' ? global : this));
