// The host owns the destination picker. It can decline a download without notifying the page.
export function requestPng(blob, name) {
    const url = URL.createObjectURL(blob);
    try {
        const link = document.createElement('a');
        link.href = url;
        link.download = name.replace(/[\\/:*?"<>|]/g, '_') + '.png';
        link.click();
    } finally {
        // Let the system webview acquire the blob before releasing the temporary URL.
        setTimeout(() => URL.revokeObjectURL(url), 4000);
    }
}
