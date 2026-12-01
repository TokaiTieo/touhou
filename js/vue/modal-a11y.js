import { nextTick, onBeforeUnmount, onMounted, watch } from '../vendor/vue.esm-browser.prod.js';

const FOCUSABLE_SELECTOR = [
    'a[href]',
    'button:not([disabled])',
    'input:not([disabled]):not([type="hidden"])',
    'select:not([disabled])',
    'textarea:not([disabled])',
    '[tabindex]:not([tabindex="-1"])'
].join(', ');

function getFocusableElements(container) {
    if (!container || typeof container.querySelectorAll !== 'function') return [];
    return Array.from(container.querySelectorAll(FOCUSABLE_SELECTOR)).filter(el => {
        if (el.getAttribute('aria-hidden') === 'true') return false;
        const style = window.getComputedStyle ? window.getComputedStyle(el) : null;
        if (style && (style.display === 'none' || style.visibility === 'hidden')) return false;
        return true;
    });
}

function attachModalA11y(getContainer, onClose) {
    let previousFocus = typeof document !== 'undefined' ? document.activeElement : null;
    let active = true;

    function focusInitial() {
        if (!active) return;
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

    function onKeydown(event) {
        if (!active) return;
        if (event.isComposing || event.keyCode === 229) return;
        const container = getContainer();
        if (!container) return;

        if (event.key === 'Escape') {
            event.preventDefault();
            event.stopPropagation();
            if (typeof onClose === 'function') onClose();
            return;
        }

        if (event.key !== 'Tab') return;
        const focusables = getFocusableElements(container);
        if (!focusables.length) {
            event.preventDefault();
            container.focus?.();
            return;
        }
        const first = focusables[0];
        const last = focusables[focusables.length - 1];
        const current = document.activeElement;
        if (event.shiftKey) {
            if (current === first || !container.contains(current)) {
                event.preventDefault();
                last.focus();
            }
        } else if (current === last || !container.contains(current)) {
            event.preventDefault();
            first.focus();
        }
    }

    window.addEventListener('keydown', onKeydown, true);
    nextTick(focusInitial);

    return function detach() {
        if (!active) return;
        active = false;
        window.removeEventListener('keydown', onKeydown, true);
        if (previousFocus && typeof previousFocus.focus === 'function' && previousFocus.isConnected) {
            try {
                previousFocus.focus({ preventScroll: true });
            } catch {
                previousFocus.focus();
            }
        }
        previousFocus = null;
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
