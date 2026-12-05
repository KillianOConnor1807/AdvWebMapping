// ------------------------------------------------------------
// progressive web app
// ------------------------------------------------------------

// pwa glue, loaded on every page: registers the service worker, powers the "install app"
// button and shows a banner while the device is offline.
// wrapped in a function that runs straight away so its variables don't leak into the page
(() => {
    // catch common mistakes as errors
    'use strict';

    // ------------------------------------------------------------
    // 1. service worker
    // ------------------------------------------------------------

    // served from /sw.js so that it covers the whole site; registered once the page has loaded
    if ('serviceWorker' in navigator) {
        window.addEventListener('load', () => {
            navigator.serviceWorker.register('/sw.js').catch((error) => {
                console.warn('Service worker registration failed:', error);
            });
        });
    }

    // ------------------------------------------------------------
    // 2. install button
    // ------------------------------------------------------------

    // browsers fire beforeinstallprompt when the app is installable
    const installButton = document.getElementById('install-btn');
    let installPrompt = null;
    window.addEventListener('beforeinstallprompt', (event) => {
        event.preventDefault();               // hold the prompt until the user clicks our button
        installPrompt = event;
        if (installButton) installButton.hidden = false;
    });
    // clicking the button shows the browser's install prompt, then hides the button
    if (installButton) {
        installButton.addEventListener('click', async () => {
            if (!installPrompt) return;
            installPrompt.prompt();
            await installPrompt.userChoice;
            installPrompt = null;
            installButton.hidden = true;
        });
    }
    // once installed there's nothing left to offer
    window.addEventListener('appinstalled', () => { if (installButton) installButton.hidden = true; });

    // ------------------------------------------------------------
    // 3. offline banner
    // ------------------------------------------------------------

    // a strip at the top of the page, shown only while there's no connection
    const banner = document.createElement('div');
    banner.className = 'offline-banner';
    banner.setAttribute('role', 'status');
    banner.textContent = "You're offline. Showing saved data where available.";
    banner.hidden = navigator.onLine;
    document.body.prepend(banner);
    // show and hide it as the connection drops and comes back
    window.addEventListener('offline', () => { banner.hidden = false; });
    window.addEventListener('online', () => { banner.hidden = true; });
})();
