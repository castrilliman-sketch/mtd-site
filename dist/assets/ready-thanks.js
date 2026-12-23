/* MTD Ready System thank-you page: asks the delivery endpoint for the download using the Stripe Checkout Session id. */
(function () {
  var box = document.getElementById('rs-thanks');
  if (!box) return;
  var endpoint = box.getAttribute('data-endpoint');
  var statusEl = document.getElementById('rs-status');
  var btn = document.getElementById('rs-again');
  var HELP = 'help@mtdsoftwarecompare.co.uk';
  var MSG = {
    unpaid: 'We could not find a completed payment for this link. If you have just paid, wait a minute and refresh this page.',
    expired: 'This download link has expired (links last 30 days from payment).',
    limit: 'This download link has reached its limit of 5 downloads.',
    invalid: 'This page needs the link you were sent after payment. It looks incomplete or invalid.',
    unavailable: 'The download is temporarily unavailable.'
  };
  var id = new URLSearchParams(location.search).get('session_id') || '';
  function show(text, kind) {
    statusEl.textContent = text;
    statusEl.className = 'rs-status ' + (kind || '');
  }
  function fail(code, extra) {
    var m = (MSG[code] || MSG.unavailable);
    show(m + ' Please email ' + HELP + (extra ? ' (' + extra + ')' : '') + ' and we will sort it out.', 'bad');
    btn.hidden = true;
  }
  function go() {
    if (!/^cs_(live|test)_[A-Za-z0-9]{10,200}$/.test(id)) return fail('invalid');
    btn.disabled = true;
    show('Checking your payment…', 'wait');
    fetch(endpoint + '?session_id=' + encodeURIComponent(id) + '&product=' + encodeURIComponent(box.getAttribute('data-product') || 'mtd-ready-system'), { cache: 'no-store' }).then(function (r) {
      var type = r.headers.get('content-type') || '';
      if (r.ok && type.indexOf('application/zip') === 0) {
        var left = r.headers.get('X-Downloads-Remaining');
        return r.blob().then(function (b) {
          var a = document.createElement('a');
          a.href = URL.createObjectURL(b);
          a.download = box.getAttribute('data-filename') || 'MTD-Ready-System-v1.zip';
          document.body.appendChild(a); a.click(); a.remove();
          setTimeout(function () { URL.revokeObjectURL(a.href); }, 10000);
          show('Payment confirmed. Your download has started.' + (left !== null ? ' Downloads left on this link: ' + left + '.' : ''), 'ok');
          btn.hidden = (left === '0'); btn.disabled = false;
        });
      }
      return r.json().catch(function () { return {}; }).then(function (j) { fail(j.error || 'unavailable'); });
    }).catch(function () { fail('unavailable'); });
  }
  btn.addEventListener('click', go);
  go();
})();
