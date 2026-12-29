'use strict';
const $ = s => document.querySelector(s);
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const link = u => /^https:\/\//.test(u) ? esc(u) : '#';
const pct = x => x == null ? '–' : (x > 0 ? '+' : x < 0 ? '−' : '') + Math.abs(x).toFixed(1).replace('.', ',') + ' %';
const cls = x => x < 0 ? 'down' : 'up';
const price = x => x.toLocaleString('fr-FR', {maximumSignificantDigits: x >= 1000 ? 6 : 4}) + ' $';
const usd = x => x.toLocaleString('fr-FR', {notation: 'compact', maximumFractionDigits: 1}) + ' $';
const ago = t => { const m = Math.max(0, Math.round((Date.now() - t) / 6e4)); return m < 1 ? "à l'instant" : m < 60 ? `il y a ${m} min` : m < 1440 ? `il y a ${Math.round(m / 60)} h` : `il y a ${Math.round(m / 1440)} j`; };
const when = t => new Date(t).toLocaleString('fr-FR', {weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit'});
// Sur GitHub Pages, les données viennent de la branche « data » du même dépôt
const gh = location.hostname.match(/^(.+)\.github\.io$/);
const BASE = gh ? `https://raw.githubusercontent.com/${gh[1]}/${location.pathname.split('/')[1]}/data/` : '../data/';
let D = null, alerts = [], tab = 'baisses', period = 'h24', failed = false;

const logo = c => c.id ? `<img src="https://s2.coinmarketcap.com/static/img/coins/64x64/${+c.id}.png" alt="" loading="lazy">` : '<span class="ph"></span>';
function path(v, w, h, p = 3) {
  const lo = Math.min(...v), r = Math.max(...v) - lo || 1;
  return v.map((y, i) => `${i ? 'L' : 'M'}${(i / (v.length - 1) * w).toFixed(1)} ${(p + (h - 2 * p) * (1 - (y - lo) / r)).toFixed(1)}`).join('');
}
const spark = v => v ? `<svg viewBox="0 0 64 28" aria-hidden="true"><path d="${path(v, 64, 28)}" fill="none" stroke="var(--down)" stroke-width="1.6"/></svg>` : '<span></span>';
const line = e => !e ? '' : e.usual ? 'Variation habituelle' : e.causes.length && e.causes[0].score >= 25 ? e.causes[0].label : 'Cause non identifiée';
const row = (c, e, v, sub, i) => `<li><button class="row" data-i="${i}">${logo(c)}<span><b>${esc(c.name)}</b><small>${esc(sub)}</small></span>${spark(e?.spark)}<span class="pc num ${cls(v)}">${pct(v)}</span></button></li>`;

let shown = [];
function render() {
  document.querySelectorAll('nav button').forEach(b => b.dataset.tab === tab ? b.setAttribute('aria-current', 'page') : b.removeAttribute('aria-current'));
  $('#title').textContent = {baisses: 'Baisses', alertes: 'Alertes', aide: 'Réglages'}[tab];
  const st = $('#status'), old = D && Date.now() - D.t > 90 * 6e4;
  st.textContent = !D ? (failed ? 'Données inaccessibles. Vérifiez la connexion.' : 'Chargement…') : `Top 100 : ${D.source}, ${ago(D.t)}` + (failed ? '. Hors connexion.' : old ? '. Données anciennes.' : '');
  st.classList.toggle('warn', failed || !!old);
  const m = $('#main');
  if (tab === 'aide') { m.innerHTML = help(); return; }
  if (!D) { m.innerHTML = ''; return; }
  if (tab === 'alertes') {
    shown = alerts;
    m.innerHTML = alerts.length ? `<ul class="list" style="margin-top:14px">${alerts.map((e, i) => row(e, e, Math.abs(e.h1) >= 4 && e.h1 < 0 ? e.h1 : e.h24, `${when(e.t)} · ${line(e)}`, i)).join('')}</ul>` : '<p class="empty">Aucune alerte pour le moment. Elles apparaîtront ici dès qu’une crypto du top 100 chutera anormalement.</p>';
    return;
  }
  const by = Object.fromEntries(D.events.map(e => [e.symbol + e.name, e])), k = D.market;
  shown = D.coins.filter(c => c[period] < 0 && !c.stable || c.h24 <= -1).sort((a, b) => a[period] - b[period]).slice(0, 30).map(c => by[c.symbol + c.name] || c);
  m.innerHTML = `<section class="market"><p><b>${k.down} cryptos sur ${k.total}</b> en baisse sur 24 h. Bitcoin <span class="num ${cls(k.btc24)}">${pct(k.btc24)}</span>.</p>${D.fear != null ? `<p class="mute">Indice peur et avidité : ${+D.fear} sur 100</p>` : ''}</section>
  <div class="seg" role="group" aria-label="Période">${[['h1', '1 h'], ['h24', '24 h'], ['d7', '7 j']].map(([a, b]) => `<button data-p="${a}" aria-pressed="${a === period}">${b}</button>`).join('')}</div>
  ${shown.length ? `<ul class="list">${shown.map((c, i) => row(c, c.causes && c, c[period], c.causes ? line(c) : `${c.symbol} · n° ${c.rank}`, i)).join('')}</ul>` : '<p class="empty">Aucune baisse sur cette période.</p>'}`;
}

function chart(e) {
  if (!e.spark) return '';
  const v = e.spark, w = 340, h = 150, end = Math.floor(e.t / 36e5) * 36e5;
  const x = e.start ? Math.max(0, (1 - (end - e.start) / 36e5 / (v.length - 1)) * w) : w;
  return `<svg class="chart" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" role="img" aria-label="Prix sur 48 heures, de ${price(v[0])} à ${price(v.at(-1))}"><rect x="${x}" width="${w - x}" height="${h}" fill="var(--shade)"/><path d="${path(v, w, h, 8)}" fill="none" stroke="var(--down)" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>
  <div class="axis mute"><span>48 h avant</span><span>${e.start ? 'Teinté : la baisse' : ''}</span><span>${ago(e.t)}</span></div>`;
}
function sheet(e) {
  const L = D?.learned?.[e.causes?.[0]?.key], full = !!e.causes;
  const miss = full ? Object.entries(e.measured).filter(([, v]) => !v).map(([k]) => k) : [];
  $('#sheet').innerHTML = `<div class="in"><div class="top"><div><h2 id="sheet-title">${esc(e.name)}</h2><p class="mute">${esc(e.symbol)}, n° ${+e.rank} · <span class="num">${price(e.price)}</span></p></div><button class="close">Fermer</button></div>
  <div class="three num">${[['1 h', e.h1], ['24 h', e.h24], ['7 j', e.d7]].map(([a, v]) => `<div><span>${a}</span><b class="${cls(v)}">${pct(v)}</b></div>`).join('')}</div>
  ${!full ? '<p>Baisse trop faible pour déclencher une analyse détaillée.</p>' : `
  <section class="verdict"><p>${esc(e.summary)}</p><p class="mute">Confiance ${esc(e.confidence)}${e.rarer_than != null ? `. Baisse plus forte que ${e.rarer_than} % des journées récentes de cette crypto` : ''}.</p></section>
  ${chart(e)}
  ${e.causes.length ? `<h2>Causes probables</h2>${e.causes.map(c => `<div class="cause"><div><span>${esc(c.label)}</span><span class="num">${+c.score}/100</span></div><div class="bar"><i style="width:${+c.score}%"></i></div><ul>${c.evidence.map(x => `<li>${esc(x)}</li>`).join('')}</ul></div>`).join('')}` : ''}
  ${L ? `<h2>Après des chutes similaires</h2><p>Sur ${L.n} alertes de même cause, le prix a varié de ${pct(L.median)} en médiane 24 h plus tard (${L.up} % en hausse). Constat passé, pas une prévision.</p>` : ''}
  ${e.deposits.length ? `<h2>Gros transferts vers des exchanges</h2><ul class="links">${e.deposits.map(d => `<li><a href="${link(d.url)}" target="_blank" rel="noopener">${usd(d.usd)} vers ${esc(d.exchange)}</a><small>${when(d.t)}</small></li>`).join('')}</ul>` : ''}
  ${e.orders.length ? `<h2>Plus gros ordres de vente</h2><ul class="links">${e.orders.map(d => `<li class="num">${usd(d.usd)}<small>${when(d.t)}, Binance, minutes les plus vendeuses</small></li>`).join('')}</ul>` : ''}
  ${e.news.length ? `<h2>Actualités</h2><ul class="links">${e.news.map(n => `<li><a href="${link(n.url)}" target="_blank" rel="noopener">${esc(n.title)}</a><small>${esc(n.source)}, ${when(n.t)}${n.cause ? ` · ${esc(n.cause)}` : ''}</small></li>`).join('')}</ul>` : ''}
  ${miss.length ? `<p class="mute" style="margin-top:20px">Non mesuré pour cette crypto : ${miss.map(esc).join(', ')}.</p>` : ''}`}
  ${e.slug ? `<p style="margin-top:20px"><a href="https://coinmarketcap.com/currencies/${encodeURIComponent(e.slug)}/" target="_blank" rel="noopener">Voir sur CoinMarketCap</a></p>` : ''}</div>`;
  if (!$('#sheet').open) $('#sheet').showModal();
  $('#sheet').scrollTop = 0;
}
const help = () => `<h2>Mettre l’application sur l’écran d’accueil</h2><ol><li>Ouvrez cette page dans Safari.</li><li>Touchez Partager, puis « Sur l’écran d’accueil ».</li></ol>
<h2>Recevoir les alertes</h2><p>Les alertes arrivent par ntfy, une application gratuite de Philipp Heckel.</p><a class="btn" href="https://apps.apple.com/app/id1625396347" target="_blank" rel="noopener">Télécharger ntfy sur l’App Store</a><ol><li>Installez ntfy avec le bouton ci-dessus.</li><li>Dans ntfy, touchez +, puis entrez votre nom de canal privé.</li><li>Autorisez les notifications.</li></ol><p class="mute">Le nom du canal sert de mot de passe : ne le partagez pas.</p>
<h2>Quand une alerte part</h2><p>Quand une crypto du top 100 perd au moins 4 % en 1 h ou 9 % en 24 h et que cette baisse sort de ses variations habituelles. Pour un stablecoin, dès 2 %.</p>
<h2>Limites</h2><p>Les causes sont des probabilités calculées à partir de données publiques, pas des certitudes. Ceci n’est pas un conseil en investissement.</p>`;

async function load() {
  try {
    const f = n => fetch(BASE + n + '?t=' + Math.floor(Date.now() / 6e4)).then(r => { if (!r.ok) throw Error(r.status); return r.json(); });
    [D, alerts] = await Promise.all([f('latest.json'), f('alerts.json')]);
    failed = false;
    try { localStorage.setItem('cache', JSON.stringify([D, alerts])); } catch {}
  } catch { failed = true; }
  render();
}
function openHash() {
  const s = decodeURIComponent(location.hash.slice(1)); if (!s || !D) return;
  const e = D.events.find(x => x.symbol === s) || alerts.find(x => x.symbol === s) || D.coins.find(x => x.symbol === s);
  if (e) sheet(e);
}
document.addEventListener('click', ev => {
  const b = ev.target.closest('button'); if (!b) return;
  if (b.dataset.tab) { tab = b.dataset.tab; render(); scrollTo(0, 0); }
  else if (b.dataset.p) { period = b.dataset.p; render(); }
  else if (b.dataset.i) sheet(shown[+b.dataset.i]);
  else if (b.classList.contains('close')) $('#sheet').close();
});
$('#sheet').addEventListener('close', () => history.replaceState(null, '', location.pathname));
addEventListener('hashchange', openHash);
document.addEventListener('visibilitychange', () => { if (!document.hidden) load(); });
setInterval(() => { if (!document.hidden) load(); }, 3e5);
try { [D, alerts] = JSON.parse(localStorage.getItem('cache')) || [null, []]; } catch {}
render(); load().then(openHash);
if ('serviceWorker' in navigator && gh) navigator.serviceWorker.register('sw.js');
