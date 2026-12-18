// Nettoyage des anciens service workers (Workbox/PWA d'anciens déploiements), AVANT le code de l'application.
// Le service worker hors ligne actuel (sw-schoolflow.js) et ses caches sont conservés : les effacer à chaque
// chargement relançait une installation par page et pouvait bloquer la navigation (démo, 2026-12-18).
(function () {
  if (!('serviceWorker' in navigator)) return;
  var OURS = '/sw-schoolflow.js';
  var isOurs = function (reg) {
    var w = reg.active || reg.waiting || reg.installing;
    return !!w && new URL(w.scriptURL).pathname === OURS;
  };
  navigator.serviceWorker.getRegistrations().then(function (regs) {
    var legacy = regs.filter(function (reg) { return !isOurs(reg); });
    legacy.forEach(function (reg) { reg.unregister(); });
    // Caches : seuls ceux de l'ancien service worker partent, et seulement s'il en restait un.
    if (legacy.length && window.caches) {
      caches.keys().then(function (names) {
        return Promise.all(names.filter(function (n) { return !/^schoolflow-(offline|shell)-/.test(n); })
          .map(function (n) { return caches.delete(n).catch(function () {}); }));
      }).catch(function () {});
    }
  }).catch(function () {});
})();
