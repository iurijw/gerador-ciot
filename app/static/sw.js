// Service worker do Gerador de CIOT.
// A tela sempre vem do programa (rede primeiro), para nunca mostrar uma versão velha depois de atualizar.
// O cache só é usado quando o GeradorCIOT.exe está fechado: aí aparece o aviso para abri-lo.
const CACHE = "ciot-v1";
const OFFLINE = "/static/offline.html";
const ARQUIVOS = [OFFLINE, "/static/icones/icone-192.png"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(CACHE).then((c) => c.addAll(ARQUIVOS)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(
    caches.keys()
      .then((nomes) => Promise.all(nomes.filter((n) => n !== CACHE).map((n) => caches.delete(n))))
      .then(() => self.clients.claim())
  );
});

self.addEventListener("fetch", (e) => {
  // Só a navegação (abrir a tela) ganha o aviso; chamadas da API falham normalmente.
  if (e.request.mode !== "navigate") return;
  e.respondWith(fetch(e.request).catch(() => caches.match(OFFLINE)));
});
