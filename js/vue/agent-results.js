import { state } from '../ghost/core/state.js';

function formatDecisionContent(event) {
    if (!event || typeof event !== 'object') return '';
    return event.status === 'rejected' ? `动作未执行：${event.reason || ''}` : (event.text || '');
}

export function appendLiveAgentDecision(payload, beforeMessage = null) {
    const event = payload?.event || payload;
    if (!event?.id) return null;
    const content = formatDecisionContent(event);
    if (!content) return null;
    const existing = state.chatHistory.find(message => message.messageId === event.id);
    if (existing) return existing;
    const entry = {
        role: 'assistant',
        speaker: event.npc_name || '人物',
        content,
        timestamp: Date.now(),
        isDialogue: state.currentDialogueNPC?.id === event.actor_id,
        canonicalDecision: true,
        messageId: event.id,
        liveTurnId: payload?.turn_id || event.turn_id || null,
        isLiveDecision: true,
        rewriteCandidates: [],
        isStreaming: false
    };
    if (beforeMessage) {
        const index = state.chatHistory.indexOf(beforeMessage);
        if (index !== -1) {
            state.chatHistory.splice(index, 0, entry);
            return entry;
        }
    }
    return state.addChatMessage(entry);
}

export function removeLiveAgentDecisions(turnId) {
    if (!turnId) return;
    for (let i = state.chatHistory.length - 1; i >= 0; i -= 1) {
        const msg = state.chatHistory[i];
        if (msg?.isLiveDecision && msg.liveTurnId === turnId) {
            state.chatHistory.splice(i, 1);
        }
    }
}

export function appendAgentDecisions(result) {
    for (const event of result?.agent_events || []) {
        const content = formatDecisionContent(event);
        if (!content) continue;
        const saved = result.conversation?.agents?.find(message => message.message_id === event.id);
        const existing = state.chatHistory.find(message => message.messageId === event.id);
        if (existing) {
            existing.content = content;
            existing.isLiveDecision = false;
            existing.liveTurnId = null;
            if (saved && existing.conversationIndex == null) {
                existing.conversationIndex = saved.message_index;
            }
            continue;
        }
        state.addChatMessage({
            role: 'assistant',
            speaker: event.npc_name,
            content,
            timestamp: Date.now(),
            isDialogue: state.currentDialogueNPC?.id === event.actor_id,
            canonicalDecision: true,
            messageId: event.id,
            conversationIndex: saved?.message_index,
            rewriteCandidates: [],
            isStreaming: false
        });
    }
}
