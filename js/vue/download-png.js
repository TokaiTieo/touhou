// The host owns the destination picker. It can decline a download without notifying the page.
export const PNG_REVOKE_DELAY_MS = 60000;

const pendingBlobUrls = new Map();
let pagehideRegistered = false;

export function revokePendingPngUrls() {
    for (const [url, timerId] of pendingBlobUrls.entries()) {
        clearTimeout(timerId);
        URL.revokeObjectURL(url);
    }
    pendingBlobUrls.clear();
}

function ensurePagehideCleanup() {
    if (pagehideRegistered) return;
    if (typeof window !== 'undefined' && typeof window.addEventListener === 'function') {
        window.addEventListener('pagehide', revokePendingPngUrls);
        pagehideRegistered = true;
    }
}

export function requestPng(blob, name) {
    ensurePagehideCleanup();
    const url = URL.createObjectURL(blob);
    try {
        const link = document.createElement('a');
        link.href = url;
        link.download = name.replace(/[\\/:*?"<>|]/g, '_') + '.png';
        link.click();
    } finally {
        // Keep the temporary URL alive long enough for native Save-As dialogs,
        // while revoking cleanly on timeout or page unload.
        const timerId = setTimeout(() => {
            pendingBlobUrls.delete(url);
            URL.revokeObjectURL(url);
        }, PNG_REVOKE_DELAY_MS);
        pendingBlobUrls.set(url, timerId);
    }
}
