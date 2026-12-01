import { nextTick, onBeforeUnmount, onMounted, watch } from '../vendor/vue.esm-browser.prod.js';

const FOCUSABLE_SELECTOR = [
    'a[href]',
    'button:not([disabled])',
    'input:not([disabled]):not([type="hidden"])',
    'select:not([disabled])',
    'textarea:not([disabled])',
    '[tabindex]:not([tabindex="-1"])'
].join(', ');

const modalStack = [];
let globalKeydownBound = false;

function getFocusableElements(container) {
    if (!container || typeof container.querySelectorAll !== 'function') return [];
    return Array.from(container.querySelectorAll(FOCUSABLE_SELECTOR)).filter(el => {
        if (el.getAttribute('aria-hidden') === 'true') return false;
        const style = window.getComputedStyle ? window.getComputedStyle(el) : null;
        if (style && (style.display === 'none' || style.visibility === 'hidden')) return false;
        return true;
    });
}

function onGlobalModalKeydown(event) {
    if (!modalStack.length) return;
    if (event.isComposing || event.keyCode === 229) return;
    const top = modalStack[modalStack.length - 1];
    if (!top || !top.active) return;
    const container = top.getContainer();
    if (!container) return;

    if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        event.stopImmediatePropagation();
        if (typeof top.onClose === 'function') top.onClose();
        return;
    }

    if (event.key !== 'Tab') return;
    const focusables = getFocusableElements(container);
    if (!focusables.length) {
        event.preventDefault();
        event.stopPropagation();
        event.stopImmediatePropagation();
        container.focus?.();
        return;
    }
    const first = focusables[0];
    const last = focusables[focusables.length - 1];
    const current = document.activeElement;
    if (event.shiftKey) {
        if (current === first || !container.contains(current)) {
            event.preventDefault();
            event.stopPropagation();
            event.stopImmediatePropagation();
            last.focus();
        }
    } else if (current === last || !container.contains(current)) {
        event.preventDefault();
        event.stopPropagation();
        event.stopImmediatePropagation();
        first.focus();
    }
}

function syncGlobalListener() {
    if (typeof window === 'undefined') return;
    if (modalStack.length > 0 && !globalKeydownBound) {
        window.addEventListener('keydown', onGlobalModalKeydown, true);
        globalKeydownBound = true;
    } else if (modalStack.length === 0 && globalKeydownBound) {
        window.removeEventListener('keydown', onGlobalModalKeydown, true);
        globalKeydownBound = false;
    }
}

/**
 * Return true when any modal managed by modal-a11y is currently open.
 */
export function hasOpenModal() {
    return modalStack.length > 0;
}

function attachModalA11y(getContainer, onClose) {
    const entry = {
        active: true,
        getContainer,
        onClose,
        previousFocus: typeof document !== 'undefined' ? document.activeElement : null
    };
    modalStack.push(entry);
    syncGlobalListener();

    function focusInitial() {
        if (!entry.active) return;
        const container = getContainer();
        if (!container) return;
        if (!container.hasAttribute('tabindex')) {
            container.setAttribute('tabindex', '-1');
        }
        const focusables = getFocusableElements(container);
        const target = focusables[0] || container;
        if (target && typeof target.focus === 'function') {
            try {
                target.focus({ preventScroll: true });
            } catch {
                target.focus();
            }
        }
    }

    nextTick(focusInitial);

    return function detach() {
        if (!entry.active) return;
        entry.active = false;
        const idx = modalStack.lastIndexOf(entry);
        if (idx >= 0) modalStack.splice(idx, 1);
        syncGlobalListener();
        const prev = entry.previousFocus;
        entry.previousFocus = null;
        if (prev && typeof prev.focus === 'function' && prev.isConnected) {
            try {
                prev.focus({ preventScroll: true });
            } catch {
                prev.focus();
            }
        }
    };
}

/**
 * Bind Escape-to-close, Tab focus trap, and focus restoration for a mounted dialog component.
 */
export function useModalA11y(dialogRef, onClose) {
    let detach = null;
    onMounted(() => {
        detach = attachModalA11y(() => dialogRef.value, onClose);
    });
    onBeforeUnmount(() => {
        if (detach) {
            detach();
            detach = null;
        }
    });
}

/**
 * Bind Escape-to-close, Tab focus trap, and focus restoration for a conditionally shown dialog (v-if).
 */
export function useConditionalModalA11y(isOpenGetter, dialogRef, onClose) {
    let detach = null;
    const stop = watch(
        isOpenGetter,
        open => {
            if (detach) {
                detach();
                detach = null;
            }
            if (open) {
                detach = attachModalA11y(() => dialogRef.value, onClose);
            }
        },
        { immediate: true }
    );
    onBeforeUnmount(() => {
        stop();
        if (detach) {
            detach();
            detach = null;
        }
    });
}
