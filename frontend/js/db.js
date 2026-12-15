(function () {
    const memoryStore = [];
    let db = null;

    if (typeof window.Dexie !== 'undefined') {
        db = new window.Dexie('chatbot');
        db.version(1).stores({
            conversations: '++id, timestamp, sender, message, context',
        });
    } else {
        console.warn('Dexie CDN unavailable; using in-memory session history fallback.');
    }

    async function saveConversation(conversationData) {
        const record = {
            ...conversationData,
            timestamp: conversationData.timestamp || new Date().toISOString(),
        };
        if (!db) {
            record.id = memoryStore.length + 1;
            memoryStore.push(record);
            return record.id;
        }
        try {
            return await db.conversations.add(record);
        } catch (error) {
            console.error('Error saving conversation:', error);
            record.id = memoryStore.length + 1;
            memoryStore.push(record);
            return record.id;
        }
    }

    async function getConversations(sessionId) {
        let rows = [];
        if (!db) {
            rows = memoryStore.slice();
        } else {
            try {
                rows = await db.conversations.toArray();
            } catch (error) {
                console.error('Error fetching conversations:', error);
                rows = memoryStore.slice();
            }
        }
        if (!sessionId) {
            return rows;
        }
        return rows.filter(
            (r) => r.sessionId === sessionId || (r.context && r.context.session_id === sessionId)
        );
    }

    async function clearSession(sessionId) {
        if (!db) {
            if (!sessionId) {
                memoryStore.length = 0;
            } else {
                for (let i = memoryStore.length - 1; i >= 0; i--) {
                    const r = memoryStore[i];
                    if (r.sessionId === sessionId || (r.context && r.context.session_id === sessionId)) {
                        memoryStore.splice(i, 1);
                    }
                }
            }
            return;
        }
        try {
            if (!sessionId) {
                await db.conversations.clear();
                return;
            }
            const toDelete = await getConversations(sessionId);
            const ids = toDelete.map((r) => r.id).filter((id) => id !== undefined);
            if (ids.length > 0) {
                await db.conversations.bulkDelete(ids);
            }
        } catch (error) {
            console.error('Error clearing session conversations:', error);
        }
    }

    async function clearAll() {
        memoryStore.length = 0;
        if (db) {
            try {
                await db.conversations.clear();
            } catch (error) {
                console.error('Error clearing database:', error);
            }
        }
    }

    window.DB = {
        saveConversation,
        getConversations,
        clearSession,
        clearAll,
        db,
    };
})();
