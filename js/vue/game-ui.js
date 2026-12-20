import { nextTick, reactive } from '../vendor/vue.esm-browser.prod.js';

export const gameUi = reactive({
    active: false,
    recovery: null,
    inputDisabled: false,
    allowCancel: false,
    actionDraft: '',
    speechDraft: '',
    sidebarTab: 'encounter',
    lifeData: null,
    completedOpen: false,
    mobileSidebarOpen: false,
    relationshipPulse: false,
    quickPaletteOpen: false,
    focusNonce: 0,
    scrollNonce: 0
});

let relationshipPulseTimer = null;

export function pulseRelationshipsUi(durationMs = 5000) {
    gameUi.relationshipPulse = true;
    clearTimeout(relationshipPulseTimer);
    relationshipPulseTimer = setTimeout(() => {
        gameUi.relationshipPulse = false;
    }, durationMs);
}

// A draft belongs to this tab and the timeline the player wrote it on.
// Re-entering the same timeline for an offline action should not disturb it.
const drafts = new Map();
let composerOwner = '';

export function activateGameUi({ characterId, timelineEpoch }) {
    const key = JSON.stringify([characterId, timelineEpoch || '']);
    if (composerOwner !== key) {
        deactivateGameUi();
        composerOwner = key;
        const draft = drafts.get(key);
        if (draft) {
            gameUi.actionDraft = draft.action;
            gameUi.speechDraft = draft.speech;
            drafts.delete(key);
        }
    }
    gameUi.active = true;
}

export function deactivateGameUi() {
    if (composerOwner && (gameUi.actionDraft || gameUi.speechDraft)) {
        drafts.set(composerOwner, { action: gameUi.actionDraft, speech: gameUi.speechDraft });
        if (drafts.size > 12) drafts.delete(drafts.keys().next().value);
    }
    composerOwner = '';
    clearTimeout(relationshipPulseTimer);
    gameUi.active = false;
    gameUi.inputDisabled = false;
    gameUi.allowCancel = false;
    clearComposer();
    gameUi.mobileSidebarOpen = false;
    gameUi.relationshipPulse = false;
    gameUi.quickPaletteOpen = false;
    gameUi.lifeData = null;
}

export function refreshGameUi() {
    // Reactive state updates render automatically. This remains a narrow
    // compatibility hook for older game logic while that logic is extracted.
}

export function setComposerDisabled(disabled, allowCancel = false) {
    gameUi.inputDisabled = disabled;
    gameUi.allowCancel = allowCancel;
}

export function fillComposer(action = '', speech = '') {
    gameUi.actionDraft = action;
    gameUi.speechDraft = speech;
    gameUi.focusNonce += 1;
}

export function clearComposer() {
    gameUi.actionDraft = '';
    gameUi.speechDraft = '';
}

export function scrollGameChatToBottom() {
    nextTick(() => {
        gameUi.scrollNonce += 1;
    });
}
