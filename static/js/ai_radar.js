/* AI Radar front-end. External file on purpose: OpenAlgo's CSP is
   script-src 'self', so inline <script> blocks are blocked. */
(function () {
  'use strict';

  var body = document.body;
  var endpoint = body.getAttribute('data-signal-url') || '/ai-radar/signal';
  var refreshSeconds = parseInt(body.getAttribute('data-refresh-seconds') || '900', 10);
  var refreshMs = Math.max(60, refreshSeconds) * 1000;

  var board = document.getElementById('board');
  var checked = document.getElementById('checked');
  var refreshBtn = document.getElementById('refresh');
  var busy = false;

  var money = new Intl.NumberFormat('en-IN', { maximumFractionDigits: 2 });

  function formatMoney(value) {
    if (value === null || value === undefined || value === '') return '—';
    var number = Number(value);
    if (!Number.isFinite(number)) return '—';
    return '₹' + money.format(number);
  }

  function node(tag, className, text) {
    var element = document.createElement(tag);
    if (className) element.className = className;
    if (text !== undefined && text !== null) element.textContent = String(text);
    return element;
  }

  function chip(text, tone) {
    return node('span', 'chip' + (tone ? ' chip-' + tone : ''), text);
  }

  function isStale(signal) {
    if (signal.valid_until) {
      var until = new Date(signal.valid_until).getTime();
      if (!Number.isNaN(until)) return until < Date.now();
    }
    if (!signal.generated_at) return true;
    var generated = new Date(signal.generated_at).getTime();
    return Number.isNaN(generated) || Date.now() - generated > 30 * 60 * 1000;
  }

  function minutesAgo(iso) {
    var then = new Date(iso).getTime();
    if (Number.isNaN(then)) return null;
    return Math.max(0, Math.round((Date.now() - then) / 60000));
  }

  function field(label, value, tone) {
    var wrap = node('div', 'field');
    wrap.appendChild(node('span', 'field-label', label));
    wrap.appendChild(node('span', 'field-value' + (tone ? ' tone-' + tone : ''), value));
    return wrap;
  }

  function renderSignal(signal) {
    var action = String(signal.action || 'WAIT').toUpperCase();
    var card = node('article', 'card card-' + action.toLowerCase());

    var head = node('div', 'card-head');
    var identity = node('div', 'identity');
    identity.appendChild(node('span', 'symbol', signal.symbol || 'UNKNOWN'));
    identity.appendChild(
      chip((signal.exchange || 'NSE') + ' · ' + (signal.interval || '15m'), null)
    );
    if (signal.mode === 'dry_run') identity.appendChild(chip('Dry run', 'muted'));
    if (isStale(signal)) identity.appendChild(chip('Stale', 'danger'));
    head.appendChild(identity);

    head.appendChild(node('span', 'badge badge-' + action.toLowerCase(), action));
    card.appendChild(head);

    var blocked = signal.status && signal.status !== 'ok';
    if (blocked) {
      card.appendChild(
        node('p', 'blocked', 'Held back: ' + (signal.blocked_reason || signal.status))
      );
    }

    var grid = node('div', 'fields');
    grid.appendChild(field('Predicted spot', formatMoney(signal.predicted_spot)));
    grid.appendChild(field('Entry', formatMoney(signal.entry)));
    grid.appendChild(field('Stop loss', formatMoney(signal.stop_loss), 'down'));
    var targets = Array.isArray(signal.targets) ? signal.targets : [];
    grid.appendChild(field('Target', formatMoney(targets.length ? targets[0] : null), 'up'));
    card.appendChild(grid);

    var pct = Math.round(Math.max(0, Math.min(1, Number(signal.confidence) || 0)) * 100);
    var conf = node('div', 'confidence');
    var confTop = node('div', 'confidence-top');
    confTop.appendChild(node('span', 'field-label', 'Confidence'));
    confTop.appendChild(node('span', 'confidence-value', pct + '%'));
    conf.appendChild(confTop);
    var track = node('div', 'track');
    var fill = node('div', 'fill');
    fill.style.width = pct + '%';
    if (pct >= 70) fill.classList.add('good');
    else if (pct >= 50) fill.classList.add('warn');
    else fill.classList.add('bad');
    track.appendChild(fill);
    conf.appendChild(track);
    card.appendChild(conf);

    if (signal.reasoning) {
      var reasoning = node('div', 'reasoning');
      reasoning.appendChild(node('span', 'field-label', 'AI reasoning'));
      reasoning.appendChild(node('p', null, signal.reasoning));
      card.appendChild(reasoning);
    }

    var foot = node('div', 'card-foot');
    var consensus = signal.consensus;
    if (consensus && consensus.bias) {
      var agreement = Math.round((Number(consensus.agreement) || 0) * 100);
      foot.appendChild(
        node(
          'span',
          null,
          'Consensus ' + consensus.bias + ' · ' +
            (consensus.contributors || 0) + '/' + (consensus.registry_size || 0) +
            ' indicators · ' + agreement + '% agreement'
        )
      );
    }
    var age = minutesAgo(signal.generated_at);
    if (age !== null) {
      foot.appendChild(node('span', null, age === 0 ? 'Updated just now' : 'Updated ' + age + ' min ago'));
    }
    if (signal.ltp) foot.appendChild(node('span', null, 'LTP ' + formatMoney(signal.ltp)));
    card.appendChild(foot);

    return card;
  }

  function showMessage(text, tone) {
    board.replaceChildren();
    board.appendChild(node('p', 'note' + (tone ? ' ' + tone : ''), text));
  }

  function load() {
    if (busy) return;
    busy = true;
    if (refreshBtn) refreshBtn.disabled = true;

    fetch(endpoint, {
      method: 'GET',
      credentials: 'same-origin',
      headers: { Accept: 'application/json' },
      cache: 'no-store'
    })
      .then(function (response) {
        var type = response.headers.get('content-type') || '';
        if (type.indexOf('application/json') === -1) {
          throw new Error('Session expired — sign in to OpenAlgo and reload.');
        }
        return response.json().then(function (data) {
          if (!response.ok) throw new Error(data.message || 'HTTP ' + response.status);
          return data;
        });
      })
      .then(function (data) {
        var rows = Array.isArray(data.signals) ? data.signals : [];
        if (!rows.length) {
          showMessage(data.message || 'No signal yet. Start the AI strategy to populate the radar.');
        } else {
          board.replaceChildren();
          rows.forEach(function (row) {
            board.appendChild(renderSignal(row));
          });
        }
        board.setAttribute('aria-busy', 'false');
        if (checked) checked.textContent = 'Checked ' + new Date().toLocaleTimeString('en-IN');
      })
      .catch(function (error) {
        showMessage(error.message || 'Could not reach the AI signal endpoint.', 'error');
      })
      .then(function () {
        busy = false;
        if (refreshBtn) refreshBtn.disabled = false;
      });
  }

  if (refreshBtn) refreshBtn.addEventListener('click', load);

  document.addEventListener('visibilitychange', function () {
    if (document.visibilityState === 'visible') load();
  });

  load();
  window.setInterval(load, refreshMs);
})();
