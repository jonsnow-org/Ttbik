// Read-only public creator directory and shareable collection pages for Palmyra Launch.
(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var app = $('creatorApp');
  if (!app) return;

  var params = new URLSearchParams(location.search);
  var badges = {};   // creators who also hold Athar days or the official coin
  var requestedAddress = (params.get('address') || '').trim();
  var creators = [];
  var searchText = '';
  var tg = window.Telegram && window.Telegram.WebApp;

  function node(tag, className, value) {
    var n = document.createElement(tag);
    if (className) n.className = className;
    if (value != null) n.textContent = String(value);
    return n;
  }
  function shortAddress(value) {
    var s = String(value || '');
    return s.length > 20 ? s.slice(0, 10) + '…' + s.slice(-8) : s;
  }
  function amount(raw, decimals) {
    try {
      var n = BigInt(String(raw || '0'));
      var base = 10n ** BigInt(decimals || 9);
      var whole = n / base;
      var fraction = (n % base).toString().padStart(decimals || 9, '0').slice(0, 2);
      return whole.toString().replace(/\B(?=(\d{3})+(?!\d))/g, ',') + '.' + fraction;
    } catch (_) { return '0.00'; }
  }
  function link(url, label, cls) {
    var a = node('a', cls || 'btn', label);
    a.href = url;
    return a;
  }
  function stat(label, value) {
    var box = node('div', 'creator-metric');
    box.append(node('b', '', value), node('span', '', label));
    return box;
  }
  function metrics(c) {
    var wrap = node('div', 'creator-metrics');
    wrap.append(
      stat('Coins launched · العملات المطلقة', c.coins.length),
      stat('Graduated · متخرّجة', c.graduated),
      stat('Still on curve · على المنحنى', c.active),
      stat('Raised on curves · GRAM · المجمّع على المنحنيات', amount(c.raised.toString(), 9))
    );
    return wrap;
  }
  function share(url, text) {
    var target = 'https://t.me/share/url?url=' + encodeURIComponent(url) + '&text=' + encodeURIComponent(text);
    if (tg && typeof tg.openTelegramLink === 'function') tg.openTelegramLink(target);
    else window.open(target, '_blank', 'noopener,noreferrer');
  }
  async function copy(value) {
    try {
      if (navigator.clipboard && navigator.clipboard.writeText) await navigator.clipboard.writeText(value);
      else {
        var field = node('textarea');
        field.value = value;
        field.style.position = 'fixed';
        field.style.opacity = '0';
        document.body.appendChild(field);
        field.select();
        var ok = document.execCommand('copy');
        field.remove();
        if (!ok) throw new Error('Copy unavailable');
      }
      $('creatorMessage').textContent = 'Copied. · تم النسخ.';
    } catch (_) {
      $('creatorMessage').textContent = 'Copy is unavailable in this browser. Select the profile URL from the address bar.';
    }
  }
  function profileUrl(address) {
    return location.origin + '/zenobia/creators.html?address=' + encodeURIComponent(address);
  }
  function score(address) { var b = badges[address]; return b ? (b.athar > 0 ? 1 : 0) + (b.holder ? 1 : 0) : 0; }
  function badgeRow(address) {
    var b = badges[address];
    if (!b) return null;
    var row = node('div', 'creator-actions');
    if (b.athar > 0) row.append(node('span', 'chip', '📅 Athar holder'));
    if (b.holder) row.append(node('span', 'chip', '👑 ZNBt holder'));
    return row;
  }
  function loadBadges() {
    fetch('/api/zenobia/network?badges=1').then(function (r) { return r.json(); }).then(function (j) {
      badges = j.badges || {};
      if (!Object.keys(badges).length) return;
      creators.sort(function (a, b) { return b.graduated - a.graduated || b.coins.length - a.coins.length || score(b.address) - score(a.address); });
      if (!requestedAddress) renderDirectory();
      else renderProfile(creators.find(function (c) { return c.address.toLowerCase() === requestedAddress.toLowerCase(); }) || null);
    }).catch(function () {});
  }
  function buildCreators(rows) {
    var map = new Map();
    rows.forEach(function (coin) {
      var address = String(coin && coin.creator || '').trim();
      if (!address) return;
      var c = map.get(address);
      if (!c) {
        c = { address: address, coins: [], graduated: 0, active: 0, raised: 0n };
        map.set(address, c);
      }
      c.coins.push(coin);
      var state = Number(coin.state || 0);
      if (state >= 2) c.graduated += 1;
      if (state === 1) c.active += 1;
      try { c.raised += BigInt(String(coin.raisedNano || '0')); } catch (_) {}
    });
    return Array.from(map.values()).sort(function (a, b) {
      return b.graduated - a.graduated || b.coins.length - a.coins.length || score(b.address) - score(a.address) ||
        (a.raised === b.raised ? a.address.localeCompare(b.address) : (a.raised > b.raised ? -1 : 1));
    });
  }
  function renderStats(rows) {
    var totalRaised = rows.reduce(function (n, c) { return n + c.raised; }, 0n);
    var box = $('creatorStats');
    box.replaceChildren();
    box.append(
      stat('Creators indexed · صنّاع مفهرسون', rows.length),
      stat('Coins indexed · عملات مفهرسة', rows.reduce(function (n, c) { return n + c.coins.length; }, 0)),
      stat('Graduated coins · عملات متخرّجة', rows.reduce(function (n, c) { return n + c.graduated; }, 0)),
      stat('Curve capital · GRAM · سيولة المنحنيات', amount(totalRaised.toString(), 9))
    );
  }
  function coinCard(coin) {
    var row = node('div', 'creator-coin');
    var copy = node('div', 'coin-copy');
    var title = (coin.name || 'Unnamed coin') + (coin.symbol ? ' · ' + coin.symbol : '');
    copy.append(node('b', '', title));
    var stage = Number(coin.state || 0) >= 2 ? 'Graduated · متخرّجة' : (Number(coin.state || 0) === 1 ? 'On curve · على المنحنى' : 'Status unavailable · الحالة غير متاحة');
    copy.append(node('span', '', stage + ' · ' + amount(coin.raisedNano || '0', 9) + ' GRAM raised on curve'));
    row.append(copy, link('/zenobia/trade.html?c=' + encodeURIComponent(coin.curve || ''), 'Open coin', 'btn alt'));
    return row;
  }
  function renderProfile(c) {
    var box = $('creatorProfile');
    box.replaceChildren();
    $('creatorDirectory').style.display = 'none';
    $('creatorSearch').parentElement.style.display = 'none';
    $('creatorStats').style.display = 'none';
    if (!c) {
      $('creatorTitle').textContent = 'Creator profile not found · لم يُعثر على صفحة الصانع';
      $('creatorIntro').textContent = 'This address has no launch in the current public index. Check the address or return to the creator directory.';
      box.style.display = '';
      box.append(node('p', 'creator-empty', 'No indexed collection was found for this address. · لا توجد مجموعة مفهرسة لهذا العنوان.'), link('/zenobia/creators.html', 'Back to creators · العودة إلى الصنّاع', 'btn'));
      return;
    }
    document.title = shortAddress(c.address) + ' · Palmyra creator';
    $('creatorTitle').textContent = 'Creator collection';
    $('creatorIntro').textContent = 'Public launches linked to this creator wallet.';
    box.style.display = '';
    box.append(node('h2', '', 'Creator wallet · محفظة الصانع'), node('div', 'creator-address', c.address), metrics(c));
    var tags = badgeRow(c.address); if (tags) box.append(tags);
    var actions = node('div', 'creator-actions');
    var copyAddress = node('button', 'alt', 'Copy wallet · نسخ المحفظة');
    copyAddress.type = 'button';
    copyAddress.onclick = function () { void copy(c.address); };
    var shareProfile = node('button', '', 'Share collection · مشاركة المجموعة');
    shareProfile.type = 'button';
    shareProfile.onclick = function () { share(profileUrl(c.address), 'Explore this creator’s public coin collection on Palmyra Launch.'); };
    var copyProfile = node('button', 'alt', 'Copy profile link · نسخ رابط الصفحة');
    copyProfile.type = 'button';
    copyProfile.onclick = function () { void copy(profileUrl(c.address)); };
    actions.append(copyAddress, shareProfile, copyProfile);
    box.append(actions, node('h2', '', 'Coins in this collection · عملات هذه المجموعة'));
    c.coins.slice().sort(function (a, b) { return Number(b.createdAt || 0) - Number(a.createdAt || 0); }).forEach(function (coin) { box.append(coinCard(coin)); });
  }
  function renderDirectory() {
    var box = $('creatorDirectory');
    box.replaceChildren();
    var q = searchText.toLowerCase();
    var selected = creators.filter(function (c) {
      if (!q) return true;
      if (c.address.toLowerCase().includes(q)) return true;
      return c.coins.some(function (coin) {
        return String(coin.name || '').toLowerCase().includes(q) || String(coin.symbol || '').toLowerCase().includes(q);
      });
    });
    if (!selected.length) {
      box.append(node('div', 'creator-card creator-empty', 'No matching creator. Try a wallet address, coin name or symbol. · لم نجد صانعاً مطابقاً؛ جرّب عنوان المحفظة أو اسم العملة أو رمزها.'));
      return;
    }
    selected.slice(0, 100).forEach(function (c, index) {
      var card = node('article', 'creator-card');
      card.append(node('div', 'creator-note', 'CREATOR COLLECTION · مجموعة الصانع · ' + (index + 1)));
      card.append(node('h2', '', shortAddress(c.address)));
      card.append(node('div', 'creator-address', c.address));
      var tags = badgeRow(c.address); if (tags) card.append(tags);
      card.append(metrics(c));
      var actions = node('div', 'creator-actions');
      actions.append(link('/zenobia/creators.html?address=' + encodeURIComponent(c.address), 'View collection · عرض المجموعة', 'btn'));
      var shareButton = node('button', 'alt', 'Share · مشاركة');
      shareButton.type = 'button';
      shareButton.onclick = function () { share(profileUrl(c.address), 'Explore this creator’s public coin collection on Palmyra Launch.'); };
      actions.append(shareButton);
      card.append(actions);
      box.append(card);
    });
    if (selected.length > 100) box.append(node('p', 'creator-note', 'Showing the first 100 matching creator collections. Search to narrow the list.'));
  }
  async function init() {
    try {
      var response = await fetch('/api/zenobia/coins/index', { cache: 'no-store' });
      if (!response.ok) throw new Error('Index request failed (' + response.status + ')');
      var data = await response.json();
      var rows = Array.isArray(data.coins) ? data.coins : [];
      creators = buildCreators(rows);
      renderStats(creators);
      if (data.stale) $('creatorMessage').textContent = 'The public coin index may be out of date. Figures can be incomplete until it refreshes. Raised on curves is not creator income.';
      else $('creatorMessage').textContent = 'Raised on curves is trading activity, not creator earnings, profit or a promise of returns.';
      if (requestedAddress) {
        var selected = creators.find(function (c) { return c.address.toLowerCase() === requestedAddress.toLowerCase(); });
        renderProfile(selected || null);
      } else {
        $('creatorSearch').addEventListener('input', function (event) { searchText = event.target.value.trim(); renderDirectory(); });
        renderDirectory();
      }
      loadBadges();
    } catch (error) {
      $('creatorDirectory').replaceChildren(node('div', 'creator-card creator-empty', 'Creator data is temporarily unavailable. Please try again later. · بيانات الصنّاع غير متاحة حالياً؛ حاول لاحقاً.'));
      $('creatorMessage').textContent = 'Could not read the public coin index. No wallet connection or transaction is required on this page.';
      console.error('[palmyra-creators]', error);
    }
  }
  void init();
})();
