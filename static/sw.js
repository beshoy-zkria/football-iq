/* FOOTBALL IQ — service worker بسيط: مفيش كاش، كل حاجة من الشبكة.
   موجود بس عشان المتصفح يعتبر الموقع قابل للتثبيت (Android/Chrome)،
   ومش بيغيّر أي سلوك أو بيانات. */
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));
self.addEventListener("fetch", () => {
  /* pass-through: من غير respondWith المتصفح بيتعامل مع الطلب عادي */
});
