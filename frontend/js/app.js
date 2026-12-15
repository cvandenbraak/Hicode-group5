// Global voice-related variables and functions
let recognition = null;
let isListening = false;
let synth = window.speechSynthesis;
let isSpeaking = false;

let voiceDraftPrefix = '';

/**
 * Toggle speech recognition
 */
function toggleSpeechRecognition() {
    if (!recognition) return;
    if (isListening) {
        recognition.stop();
    } else {
        const inputEl = document.querySelector('.chat-input textarea');
        voiceDraftPrefix = inputEl ? inputEl.value.trim() : '';
        recognition.start();
    }
}

let speakTextQueue = [];

let activeSpeakButton = null;

/**
 * Clean markdown & raw URLs so TTS sounds natural.
 * @param {string} text
 * @returns {string}
 */
function cleanTextForSpeech(text) {
    return String(text || '')
        .replace(/<[^>]*>?/gm, '')
        .replace(/```[\s\S]*?```/g, ' ')
        .replace(/`([^`]+)`/g, '$1')
        .replace(/\*\*(.*?)\*\*/g, '$1')
        .replace(/\*(.*?)\*/g, '$1')
        .replace(/https?:\/\/(?:www\.)?([^/\s]+)\S*/gi, '$1')
        .replace(/[•▪◦]/g, '. ')
        .replace(/\n+/g, '. ')
        .replace(/\s+/g, ' ')
        .trim();
}

function resetSpeakButtonState() {
    if (activeSpeakButton) {
        activeSpeakButton.classList.remove('is-speaking');
        activeSpeakButton.setAttribute('aria-label', 'Read message aloud');
        activeSpeakButton.title = 'Read aloud';
        activeSpeakButton.innerHTML = '<i class="fa-solid fa-volume-high"></i>';
        activeSpeakButton = null;
    }
}

/**
 * Speak text using text-to-speech
 * @param {string} text - Text to be spoken
 * @param {{ force?: boolean, button?: HTMLElement|null }} [options]
 */
function speakText(text, options = {}) {
    const force = Boolean(options && options.force);
    const button = (options && options.button) || null;

    if (!synth) return;

    if (force) {
        const wasSameButton = button && activeSpeakButton === button && isSpeaking;
        speakTextQueue = [];
        synth.cancel();
        isSpeaking = false;
        resetSpeakButtonState();
        if (wasSameButton) return;
    } else {
        // Get checkbox state directly from DOM
        const autoReadCheckbox = document.getElementById('autoReadResponses');
        if (!autoReadCheckbox || !autoReadCheckbox.checked) return;

        if (isSpeaking) {
            speakTextQueue.push(text);
            return;
        }
        synth.cancel();
    }

    const cleanText = cleanTextForSpeech(text);
    if (!cleanText) return;

    isSpeaking = true;
    if (button) {
        activeSpeakButton = button;
        button.classList.add('is-speaking');
        button.setAttribute('aria-label', 'Stop reading aloud');
        button.title = 'Stop reading';
        button.innerHTML = '<i class="fa-solid fa-stop"></i>';
    }

    // Create a new utterance
    const utterance = new SpeechSynthesisUtterance(cleanText);
    
    // Try to get a more natural voice
    let voices = synth.getVoices();
    let preferredVoice = voices.find(voice => 
        voice.name.includes('Samantha') || 
        voice.name.includes('Google') || 
        voice.name.includes('Natural') ||
        (voice.name.includes('US') && voice.name.includes('Female'))
    );
    
    if (preferredVoice) {
        utterance.voice = preferredVoice;
    }
    
    utterance.lang = 'en-US';
    utterance.rate = 0.9; // Slightly slower rate for more natural sound
    utterance.pitch = 1.0;
    utterance.volume = 1.0;
    
    utterance.onstart = () => {
        console.log('Speaking with voice:', utterance.voice ? utterance.voice.name : 'Default voice');
    };
    
    utterance.onend = () => {
        isSpeaking = false;
        resetSpeakButtonState();

        if (speakTextQueue.length > 0) {
            const nextText = speakTextQueue.shift();
            speakText(nextText);
        }
    };
    
    utterance.onerror = (event) => {
        console.error('Speech synthesis error', event);
        isSpeaking = false;
        resetSpeakButtonState();
    };
    
    // Speak the text
    synth.speak(utterance);
}

// Make the functions available globally
window.toggleSpeechRecognition = toggleSpeechRecognition;
window.speakText = speakText;

document.addEventListener('DOMContentLoaded', () => {
    // Check if required dependencies are loaded
    if (!window.DB) {
        console.error('DB not initialized. Please check db.js is loaded correctly.');
        alert('Application failed to initialize database. Please refresh the page or contact support.');
        return;
    }

    // DOM Elements
    const chatContainer = document.getElementById('chatContainer');
    const chatMessages = document.querySelector('.chat-messages');
    const chatInput = document.querySelector('.chat-input textarea');
    const sendButton = document.querySelector('.send-button');
    const micButton = document.querySelector('.mic-button');
    const attachButton = document.getElementById('attachButton');
    const imageFileInput = document.getElementById('imageFileInput');
    const attachmentPreview = document.getElementById('attachmentPreview');
    const attachmentThumb = document.getElementById('attachmentThumb');
    const attachmentName = document.getElementById('attachmentName');
    const attachmentRemove = document.getElementById('attachmentRemove');
    const dropOverlay = document.getElementById('dropOverlay');
    const imageLightbox = document.getElementById('imageLightbox');
    const lightboxImage = document.getElementById('lightboxImage');
    const lightboxClose = document.getElementById('lightboxClose');
    const voiceIndicator = document.querySelector('.voice-indicator');
    const clearButton = document.querySelector('.btn-clear');
    const exportButton = document.querySelector('.btn-export');
    const exportTxtButton = document.querySelector('.btn-export-txt');
    const connectionBadge = document.getElementById('connectionBadge');
    const multimodalBadge = document.getElementById('multimodalBadge');
    const chatSuggestions = document.getElementById('chatSuggestions');
    const suggestionsLabel = document.getElementById('suggestionsLabel');

    const DEFAULT_STARTER_SUGGESTIONS = [
        { title: "Explain 'aanslag gemeentelijke belastingen'", payload: "What does 'aanslag gemeentelijke belastingen' mean?" },
        { title: 'Is waste tax the same?', payload: 'Is waste tax the same for everyone?' },
        { title: 'Permit & registration', payload: 'Moving to the NL, do I need a permit?' },
        { title: 'Reporting a move / DigiD', payload: 'Do I need DigiD to report a move?' },
        { title: 'Housing issue', payload: 'Where can I report an employer housing or landlord issue?' }
    ];

    // State
    let isTyping = false;
    let isSending = false;
    let pendingImageFile = null;
    let pendingImageDataUrl = null;
    let dragDepth = 0;
    let lightboxTriggerEl = null;
    const SESSION_STORAGE_KEY = 'settlenl_session_id';

    function generateSessionId() {
        if (window.crypto && typeof window.crypto.randomUUID === 'function') {
            return window.crypto.randomUUID();
        }
        return 'sess_' + Date.now() + '_' + Math.random().toString(36).slice(2, 10);
    }

    function getOrCreateSessionId() {
        let id = localStorage.getItem(SESSION_STORAGE_KEY);
        if (!id) {
            id = generateSessionId();
            localStorage.setItem(SESSION_STORAGE_KEY, id);
        }
        return id;
    }

    let sessionId = getOrCreateSessionId();
    let conversationContext = { session_id: sessionId };

    // Initialize
    chatInput.focus();
    scrollToBottom();
    initChatbot();

    // Event Listeners
    chatInput.addEventListener('input', autoResizeTextarea);
    chatInput.addEventListener('keydown', handleInputKeydown);
    sendButton.addEventListener('click', sendMessage);
    clearButton.addEventListener('click', clearChat);
    if (exportButton) {
        const params = new URLSearchParams(window.location.search);
        if (params.get('research') === '1') {
            exportButton.style.display = 'inline-flex';
        }
        exportButton.addEventListener('click', exportTranscript);
    }
    if (exportTxtButton) {
        exportTxtButton.addEventListener('click', exportReadableNotes);
    }

    // Screenshot upload, clipboard paste, drag-and-drop & lightbox
    if (attachButton && imageFileInput) {
        attachButton.addEventListener('click', () => imageFileInput.click());
        imageFileInput.addEventListener('change', (e) => {
            const file = e.target.files && e.target.files[0];
            if (file) {
                stageImageFile(file);
            }
            imageFileInput.value = '';
        });
    }
    if (attachmentRemove) {
        attachmentRemove.addEventListener('click', clearPendingImage);
    }
    document.addEventListener('paste', (e) => {
        const items = e.clipboardData && e.clipboardData.items;
        if (!items) return;
        for (const item of items) {
            if (item.type && item.type.startsWith('image/')) {
                const file = item.getAsFile();
                if (file) {
                    e.preventDefault();
                    stageImageFile(file, 'pasted-screenshot.png');
                    chatInput.focus();
                    break;
                }
            }
        }
    });
    if (chatContainer && dropOverlay) {
        chatContainer.addEventListener('dragenter', (e) => {
            if (e.dataTransfer && Array.from(e.dataTransfer.types || []).includes('Files')) {
                e.preventDefault();
                dragDepth++;
                dropOverlay.classList.add('active');
            }
        });
        chatContainer.addEventListener('dragover', (e) => {
            if (e.dataTransfer && Array.from(e.dataTransfer.types || []).includes('Files')) {
                e.preventDefault();
            }
        });
        chatContainer.addEventListener('dragleave', () => {
            dragDepth = Math.max(0, dragDepth - 1);
            if (dragDepth === 0) {
                dropOverlay.classList.remove('active');
            }
        });
        chatContainer.addEventListener('drop', (e) => {
            e.preventDefault();
            dragDepth = 0;
            dropOverlay.classList.remove('active');
            const files = e.dataTransfer && e.dataTransfer.files;
            if (files && files.length > 0) {
                const imageFile = Array.from(files).find(f => f.type && f.type.startsWith('image/'));
                if (imageFile) {
                    stageImageFile(imageFile);
                    chatInput.focus();
                } else {
                    alert('Please drop an image file (PNG, JPG, WEBP, etc.).');
                }
            }
        });
    }
    if (imageLightbox && lightboxClose) {
        lightboxClose.addEventListener('click', closeLightbox);
        imageLightbox.addEventListener('click', (e) => {
            if (e.target === imageLightbox) closeLightbox();
        });
        document.addEventListener('keydown', (e) => {
            if (e.key === 'Escape' && imageLightbox.style.display !== 'none') {
                closeLightbox();
            }
        });
    }

    function openLightbox(src, triggerEl) {
        if (!imageLightbox || !lightboxImage || !src) return;
        lightboxTriggerEl = triggerEl || document.activeElement;
        lightboxImage.src = src;
        imageLightbox.style.display = 'flex';
        if (lightboxClose) {
            lightboxClose.focus();
        }
    }

    function closeLightbox() {
        if (!imageLightbox || !lightboxImage) return;
        imageLightbox.style.display = 'none';
        lightboxImage.src = '';
        if (lightboxTriggerEl && typeof lightboxTriggerEl.focus === 'function') {
            lightboxTriggerEl.focus();
            lightboxTriggerEl = null;
        }
    }

    function createThumbnailDataUrl(file, maxDim = 720) {
        return new Promise((resolve, reject) => {
            const reader = new FileReader();
            reader.onload = () => {
                const img = new Image();
                img.onload = () => {
                    const scale = Math.min(1, maxDim / Math.max(img.width, img.height));
                    const w = Math.max(1, Math.round(img.width * scale));
                    const h = Math.max(1, Math.round(img.height * scale));
                    const canvas = document.createElement('canvas');
                    canvas.width = w;
                    canvas.height = h;
                    const ctx = canvas.getContext('2d');
                    ctx.drawImage(img, 0, 0, w, h);
                    resolve(canvas.toDataURL('image/jpeg', 0.82));
                };
                img.onerror = () => resolve(reader.result);
                img.src = reader.result;
            };
            reader.onerror = reject;
            reader.readAsDataURL(file);
        });
    }

    async function stageImageFile(file, fallbackName) {
        if (!file.type || !file.type.startsWith('image/')) {
            alert('Please choose an image file (PNG, JPG, WEBP, GIF).');
            return;
        }
        if (file.size > 10 * 1024 * 1024) {
            alert('Image is larger than 10 MB. Please upload a smaller screenshot.');
            return;
        }
        pendingImageFile = file;
        try {
            pendingImageDataUrl = await createThumbnailDataUrl(file);
        } catch (err) {
            console.error('Failed to preview image:', err);
            pendingImageDataUrl = null;
        }

        if (attachmentPreview && attachmentThumb && attachmentName) {
            attachmentThumb.src = pendingImageDataUrl || '';
            const kb = Math.max(1, Math.round(file.size / 1024));
            const displayName = file.name || fallbackName || 'screenshot.png';
            attachmentName.textContent = `${displayName} (${kb} KB)`;
            attachmentPreview.style.display = 'flex';
        }
        if (attachButton) {
            attachButton.classList.add('has-attachment');
        }
    }

    function clearPendingImage() {
        pendingImageFile = null;
        pendingImageDataUrl = null;
        if (attachmentPreview) attachmentPreview.style.display = 'none';
        if (attachmentThumb) attachmentThumb.src = '';
        if (attachmentName) attachmentName.textContent = '';
        if (attachButton) attachButton.classList.remove('has-attachment');
    }
    function isStarterSet(buttons) {
        if (!Array.isArray(buttons) || buttons.length !== DEFAULT_STARTER_SUGGESTIONS.length) {
            return false;
        }
        return buttons.every((btn, i) => btn.payload === DEFAULT_STARTER_SUGGESTIONS[i].payload);
    }

    function setSuggestionsDisabled(disabled) {
        if (!chatSuggestions) return;
        chatSuggestions.querySelectorAll('.suggestion-chip').forEach((chip) => {
            chip.disabled = disabled;
        });
    }

    function renderSuggestions(buttons, { contextual = false, showUploadAction = false } = {}) {
        if (!chatSuggestions) return;
        const list = Array.isArray(buttons) && buttons.length > 0 ? buttons : DEFAULT_STARTER_SUGGESTIONS;
        const isContextual = Boolean(contextual && !isStarterSet(list));

        if (suggestionsLabel) {
            suggestionsLabel.textContent = isContextual ? 'Suggested replies:' : 'Try asking:';
        }

        chatSuggestions.innerHTML = '';

        list.forEach((btn) => {
            const title = String(btn.title || btn.payload || '').trim();
            const payload = String(btn.payload || btn.title || '').trim();
            if (!title || !payload) return;

            const chip = document.createElement('button');
            chip.type = 'button';
            chip.classList.add('suggestion-chip');
            if (isContextual) {
                chip.classList.add('suggestion-chip--contextual');
            }
            if (title.toLowerCase() === 'cancel') {
                chip.classList.add('suggestion-chip--cancel');
            }
            chip.textContent = title;
            chip.disabled = isTyping;
            chip.addEventListener('click', () => {
                if (isTyping) return;
                chatInput.value = payload;
                sendMessage();
            });
            chatSuggestions.appendChild(chip);
        });

        if (showUploadAction && imageFileInput) {
            const uploadChip = document.createElement('button');
            uploadChip.type = 'button';
            uploadChip.classList.add('suggestion-chip', 'suggestion-chip--action');
            uploadChip.innerHTML = '<i class="fa-solid fa-image"></i> Upload screenshot';
            uploadChip.disabled = isTyping;
            uploadChip.addEventListener('click', () => {
                if (isTyping) return;
                imageFileInput.click();
            });
            chatSuggestions.appendChild(uploadChip);
        }
    }

    function extractSuggestionsFromResponse(response) {
        if (response && Array.isArray(response.suggestions) && response.suggestions.length > 0) {
            return response.suggestions;
        }
        const messages = Array.isArray(response) ? response : (response && response.messages) || [];
        for (let i = messages.length - 1; i >= 0; i--) {
            if (Array.isArray(messages[i].buttons) && messages[i].buttons.length > 0) {
                return messages[i].buttons;
            }
        }
        return [];
    }

    function shouldOfferUploadChip(messages) {
        const list = Array.isArray(messages) ? messages : [];
        if (list.length === 0) return false;
        const lastText = String(list[list.length - 1].text || '').toLowerCase();
        return (
            lastText.includes('paste the text') ||
            lastText.includes('share a letter') ||
            lastText.includes('share your letter') ||
            lastText.includes('paste part of the letter') ||
            lastText.includes('letter or screenshot')
        );
    }

    // Initialize the voices as soon as possible
    function initVoices() {
        if (!synth || typeof synth.getVoices !== 'function') {
            return Promise.resolve([]);
        }
        return new Promise((resolve) => {
            if (synth.getVoices().length > 0) {
                resolve(synth.getVoices());
                return;
            }
            
            synth.onvoiceschanged = () => {
                resolve(synth.getVoices());
            };
        });
    }
    
    // Initialize voices
    initVoices();
    
    // Initialize speech recognition if supported
    if ('SpeechRecognition' in window || 'webkitSpeechRecognition' in window) {
        const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
        recognition = new SpeechRecognition();
        recognition.continuous = false;
        recognition.interimResults = true;
        recognition.lang = 'en-US';

        recognition.onstart = () => {
            isListening = true;
            micButton.classList.add('listening');
            micButton.setAttribute('aria-pressed', 'true');
            voiceIndicator.style.display = 'block';
        };

        recognition.onresult = (event) => {
            const transcript = Array.from(event.results)
                .map(result => result[0])
                .map(result => result.transcript)
                .join('')
                .trim();
            chatInput.value = voiceDraftPrefix ? `${voiceDraftPrefix} ${transcript}`.trim() : transcript;
            autoResizeTextarea();
        };

        recognition.onend = () => {
            isListening = false;
            micButton.classList.remove('listening');
            micButton.setAttribute('aria-pressed', 'false');
            voiceIndicator.style.display = 'none';
            // Keep recognized text in the input so the user can review/edit before sending
            if (chatInput.value.trim()) {
                chatInput.focus();
            }
        };

        recognition.onerror = (event) => {
            console.error('Speech recognition error', event.error);
            isListening = false;
            micButton.classList.remove('listening');
            micButton.setAttribute('aria-pressed', 'false');
            voiceIndicator.style.display = 'none';
        };

        // Add event listener for the mic button
        micButton.addEventListener('click', toggleSpeechRecognition);
    } else {
        // Hide mic button if speech recognition is not supported
        if (micButton) micButton.style.display = 'none';
        if (voiceIndicator) voiceIndicator.style.display = 'none';
        console.warn('Speech recognition not supported in this browser');
    }

    /**
     * Initialize Chatbot and its services
     */
    async function initChatbot() {
        try {
            console.log('Initializing Chatbot...');
            updateConnectionBadge();
            setInterval(updateConnectionBadge, 30000);

            // Load previous conversations for context
            const conversations = await loadRecentConversations();
            if (conversations && conversations.length > 0) {
                let lastButtons = null;
                let lastBotText = '';
                conversations.forEach((conversation) => {
                    addMessageToChat(
                        conversation.sender,
                        conversation.message,
                        Date.parse(conversation.timestamp),
                        false,
                        {
                            imageDataUrl: conversation.imageDataUrl,
                            multimodal: conversation.multimodal
                        }
                    );
                    if (conversation.sender === 'bot') {
                        lastBotText = conversation.message || '';
                        lastButtons = (Array.isArray(conversation.buttons) && conversation.buttons.length > 0)
                            ? conversation.buttons
                            : null;
                    }
                });
                if (lastButtons) {
                    renderSuggestions(lastButtons, {
                        contextual: true,
                        showUploadAction: shouldOfferUploadChip([{ text: lastBotText }])
                    });
                } else {
                    renderSuggestions(DEFAULT_STARTER_SUGGESTIONS, { contextual: false });
                }
            } else {
                showWelcomeMessage();
            }

            console.log('Chatbot initialization complete');
        } catch (error) {
            console.error('Error initializing Chatbot:', error);
        }
    }

    function showWelcomeMessage() {
        addMessageToChat(
            'bot',
            "Hi! I'm **SettleNL**. Ask me in your own words, **upload or paste (`Ctrl+V` / `Cmd+V`) a screenshot**, or pick a topic below about:\n" +
            "• **Dutch letters & official terms** (paste text or attach a photo/screenshot of a letter)\n" +
            "• **Local taxes & allowances** (waste, sewage, property, water board, remission, toeslagen)\n" +
            "• **Moving to the Netherlands** (permits & BRP/RNI registration)\n" +
            "• **Reporting a move & DigiD** (without ever sharing your login info)\n" +
            "• **Housing & landlord issues** (where to report safely)",
            new Date(),
            false
        );
        renderSuggestions(DEFAULT_STARTER_SUGGESTIONS, { contextual: false });
    }

    async function updateConnectionBadge() {
        if (!connectionBadge || !window.rasaAPI) return;
        const ok = await window.rasaAPI.checkAvailability();
        connectionBadge.textContent = ok ? 'Rasa online' : 'Rasa offline';
        connectionBadge.classList.toggle('online', ok);
        connectionBadge.classList.toggle('offline', !ok);

        if (multimodalBadge) {
            const mm = window.rasaAPI.multimodalStatus;
            if (mm && mm.available && mm.label) {
                multimodalBadge.textContent = mm.label;
                multimodalBadge.style.display = 'inline-block';
                multimodalBadge.classList.toggle('vision-llm', mm.mode === 'vision_llm');
                multimodalBadge.classList.toggle('local-ocr', mm.mode === 'local_ocr');
            } else {
                multimodalBadge.style.display = 'none';
            }
        }
    }

    function stripMarkdownForNotes(text) {
        return String(text || '')
            .replace(/```([\s\S]*?)```/g, '$1')
            .replace(/`([^`]+)`/g, '$1')
            .replace(/\*\*(.*?)\*\*/g, '$1')
            .replace(/\*(.*?)\*/g, '$1')
            .trim();
    }

    async function exportTranscript() {
        try {
            const conversations = (await loadRecentConversations()) || [];
            if (conversations.length === 0) {
                alert('There are no messages in this session to export yet.');
                return;
            }
            const payload = {
                source: 'user_session_export',
                session_id: sessionId,
                exported_at: new Date().toISOString(),
                messages: conversations.map((c) => ({
                    sender: c.sender,
                    text: c.message,
                    timestamp: c.timestamp
                }))
            };
            const blob = new Blob([JSON.stringify(payload, null, 2)], { type: 'application/json' });
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = `settlenl-transcript-${sessionId.slice(0, 8)}.json`;
            document.body.appendChild(a);
            a.click();
            a.remove();
            URL.revokeObjectURL(url);
        } catch (error) {
            console.error('Error exporting transcript:', error);
        }
    }

    async function exportReadableNotes() {
        try {
            const conversations = (await loadRecentConversations()) || [];
            if (conversations.length === 0) {
                alert('There are no messages in this session to export yet.');
                return;
            }
            const lines = [
                'SettleNL — Conversation Notes',
                `Exported: ${new Date().toLocaleString()}`,
                'Note: SettleNL provides general guidance, not legal advice.',
                '------------------------------------------------------------',
                ''
            ];
            conversations.forEach((c) => {
                const who = c.sender === 'user' ? 'You' : 'SettleNL';
                const when = c.timestamp ? formatTimestamp(c.timestamp) : '';
                lines.push(`[${when}] ${who}:`);
                lines.push(stripMarkdownForNotes(c.message));
                lines.push('');
            });
            const blob = new Blob([lines.join('\n')], { type: 'text/plain;charset=utf-8' });
            const url = URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = `settlenl-notes-${sessionId.slice(0, 8)}.txt`;
            document.body.appendChild(a);
            a.click();
            a.remove();
            URL.revokeObjectURL(url);
        } catch (error) {
            console.error('Error exporting readable notes:', error);
        }
    }

    /**
     * Load conversations for the active session from the database for UI display only.
     * Session state lives in Rasa's tracker store keyed by sessionId.
     */
    async function loadRecentConversations() {
        try {
            const conversations = (await window.DB.getConversations(sessionId))
                .sort((a, b) => new Date(a.timestamp) - new Date(b.timestamp));

            return conversations;
        } catch (error) {
            console.error('Error loading conversations:', error);
            return [];
        }
    }

    /**
     * Auto-resize textarea as user types
     */
    function autoResizeTextarea() {
        chatInput.style.height = 'auto';
        chatInput.style.height = chatInput.scrollHeight + 'px';
    }

    /**
     * Handle keydown in the textarea (e.g., Enter to send)
     */
    function handleInputKeydown(e) {
        if (e.key === 'Enter' && !e.shiftKey) {
            e.preventDefault();
            sendMessage();
        }
    }

    /**
     * Send user message (and optional attached screenshot) and get bot response
     */
    function sendMessage() {
        if (isSending) return;
        const message = chatInput.value.trim();
        const imageFile = pendingImageFile;
        const imageDataUrl = pendingImageDataUrl;
        if (!message && !imageFile) return;

        isSending = true;
        if (sendButton) sendButton.disabled = true;
        const requestSessionId = sessionId;

        // Current timestamp
        const timestamp = new Date();
        const displayMessage = message || (imageFile ? 'Explain this screenshot' : '');

        // Add user message to chat (with image thumbnail in live DOM only; never persisted to IndexedDB)
        addMessageToChat('user', displayMessage, timestamp, true, { imageDataUrl });

        // Save text-only user message scoped to this session
        window.DB.saveConversation({
            sessionId: requestSessionId,
            sender: 'user',
            message: displayMessage,
            context: { session_id: requestSessionId },
            timestamp: timestamp.toISOString()
        });

        // Clear input and staged screenshot
        chatInput.value = '';
        chatInput.style.height = 'auto';
        clearPendingImage();

        // Show typing indicator
        showTypingIndicator();

        const requestPromise = imageFile
            ? window.rasaAPI.sendMultimodal(imageFile, message, conversationContext, { senderId: requestSessionId })
            : window.rasaAPI.sendMessage(message, conversationContext, { senderId: requestSessionId });

        requestPromise
            .then(data => {
                if (requestSessionId !== sessionId) return; // Ignore stale response after Clear Chat
                const responseTimestamp = new Date();
                hideTypingIndicator();
                handleRasaResponse(data, responseTimestamp, requestSessionId);
            })
            .catch(error => {
                if (requestSessionId !== sessionId) return;
                const errorTimestamp = new Date();
                console.error('Error getting response:', error);
                hideTypingIndicator();
                addMessageToChat('bot', 'Sorry, I encountered a network error. Please try again later.', errorTimestamp);
            })
            .finally(() => {
                isSending = false;
                if (sendButton) sendButton.disabled = false;
            });
    }

    /**
     * Handle Rasa response and render messages & contextual quick-reply suggestions
     * @param {Object} response - Response from Rasa backend
     * @param {Date} timestamp - Timestamp when response was received
     * @param {string} activeSessionId - Session ID owning this request
     */
    function handleRasaResponse(response, timestamp, activeSessionId = sessionId) {
        const normalized = Array.isArray(response) ? { messages: response } : (response || {});
        const messages = Array.isArray(normalized.messages) ? normalized.messages : [];
        const suggestions = extractSuggestionsFromResponse(normalized);

        if (messages.length > 0) {
            const lastTextIdx = messages.reduce((acc, m, idx) => (m.text ? idx : acc), -1);
            // Persist only non-sensitive multimodal provider label (never raw OCR extracted_text)
            const persistedMultimodal = normalized.multimodal && normalized.multimodal.label
                ? { label: normalized.multimodal.label, mode: normalized.multimodal.mode }
                : undefined;
            messages.forEach((message, idx) => {
                if (message.text) {
                    const extras = idx === 0 && normalized.multimodal ? { multimodal: normalized.multimodal } : {};
                    addMessageToChat('bot', message.text, timestamp, true, extras);

                    window.DB.saveConversation({
                        sessionId: activeSessionId,
                        sender: 'bot',
                        message: message.text,
                        buttons: idx === lastTextIdx && suggestions.length > 0 ? suggestions : undefined,
                        multimodal: idx === 0 ? persistedMultimodal : undefined,
                        context: { session_id: activeSessionId },
                        timestamp: timestamp.toISOString()
                    });
                }
            });
        }

        if (suggestions.length > 0) {
            renderSuggestions(suggestions, {
                contextual: true,
                showUploadAction: shouldOfferUploadChip(messages)
            });
        } else {
            renderSuggestions(DEFAULT_STARTER_SUGGESTIONS, { contextual: false });
        }

        if (normalized.context) {
            conversationContext = {
                ...conversationContext,
                ...normalized.context,
                session_id: activeSessionId
            };
        }

        if (messages.length === 0) {
            addMessageToChat('bot', "I'm processing your request. Please give me a moment.", timestamp);
        }
    }

    /**
     * Format timestamp to human-readable string
     * @param {Date} timestamp - The timestamp to format
     * @returns {string} - Formatted timestamp string
     */
    function formatTimestamp(timestamp) {
        // If it's not a Date object, try to convert it
        if (!(timestamp instanceof Date)) {
            timestamp = new Date(timestamp);
        }

        // Check if timestamp is today
        const now = new Date();
        const isToday = timestamp.toDateString() === now.toDateString();

        // Format options
        const timeOptions = { hour: '2-digit', minute: '2-digit' };
        const dateTimeOptions = {
            month: 'short',
            day: 'numeric',
            hour: '2-digit',
            minute: '2-digit'
        };

        // If it's today, just show the time, otherwise show date and time
        return timestamp.toLocaleString(undefined, isToday ? timeOptions : dateTimeOptions);
    }

    /**
     * Add a message to the chat
     */
    function addMessageToChat(sender, text, timestamp = new Date(), newMessage = true, extras = {}) {
        const messageDiv = document.createElement('div');
        messageDiv.classList.add('message');
        messageDiv.classList.add(sender === 'user' ? 'user-message' : 'bot-message');

        const avatarDiv = document.createElement('div');
        avatarDiv.classList.add('message-avatar');

        const avatarIcon = document.createElement('i');
        avatarIcon.classList.add('fa-solid');
        avatarIcon.classList.add(sender === 'user' ? 'fa-user' : 'fa-robot');

        avatarDiv.appendChild(avatarIcon);
        messageDiv.appendChild(avatarDiv);

        const contentDiv = document.createElement('div');
        contentDiv.classList.add('message-content');

        const textDiv = document.createElement('div');
        textDiv.classList.add('message-text');

        if (extras && extras.imageDataUrl) {
            const imgWrap = document.createElement('div');
            imgWrap.classList.add('message-image-wrap');
            const img = document.createElement('img');
            img.src = extras.imageDataUrl;
            img.alt = 'Uploaded screenshot (click or press Enter to view full size)';
            img.classList.add('message-image');
            img.title = 'Click to view full size';
            img.setAttribute('role', 'button');
            img.setAttribute('tabindex', '0');
            img.addEventListener('click', () => openLightbox(extras.imageDataUrl, img));
            img.addEventListener('keydown', (e) => {
                if (e.key === 'Enter' || e.key === ' ') {
                    e.preventDefault();
                    openLightbox(extras.imageDataUrl, img);
                }
            });
            imgWrap.appendChild(img);
            textDiv.appendChild(imgWrap);
        }

        // Escape HTML first to prevent XSS and preserve pasted <...> text, then apply inline markdown,
        // convert newlines, and linkify both https:// URLs and whitelisted bare official domains in one pass.
        const escaped = String(text || '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
        const LINK_RE = /(https?:\/\/[^\s<]+)|(\b(?:www\.)?(?:[a-z0-9-]+\.)?(?:digid|ind|toeslagen|belastingdienst|rijksoverheid|mijnoverheid|juridischloket|huurcommissie|nlarbeidsinspectie|netherlandsworldwide|wozwaardeloket|veiligthuis|politie|113|rdw|cbr|uwv|svb|duo|hetcak|werk|kamernet|funda|pararius|room|nibud|government|huurwoningen|entree)\.(?:nl|com|nu)\b(?:\/[^\s<.,);:!?]*)?)/gi;
        const formattedText = escaped
            .replace(/```([\s\S]*?)```/g, '<pre><code>$1</code></pre>')
            .replace(/`([^`\n]+)`/g, '<code>$1</code>')
            .replace(/\*\*([^\n*]+?)\*\*/g, '<strong>$1</strong>')
            .replace(/\*([^\n*]+?)\*/g, '<em>$1</em>')
            .replace(/\n/g, '<br>')
            .replace(LINK_RE, (match, fullUrl, bareDomain) => {
                const raw = fullUrl || bareDomain;
                const cleanUrl = raw.replace(/[.,);:!?]+$/, '');
                const trailing = raw.slice(cleanUrl.length);
                const href = fullUrl ? cleanUrl : `https://${cleanUrl}`;
                return `<a href="${href}" target="_blank" rel="noopener noreferrer" class="chat-link">${cleanUrl}</a>${trailing}`;
            });

        if (formattedText) {
            const bodySpan = document.createElement('div');
            bodySpan.classList.add('message-body-text');
            bodySpan.innerHTML = formattedText;
            textDiv.appendChild(bodySpan);
        }

        if (sender === 'bot' && extras && extras.multimodal) {
            const mm = extras.multimodal;
            const metaDiv = document.createElement('div');
            metaDiv.classList.add('multimodal-meta');

            if (mm.label) {
                const pill = document.createElement('span');
                pill.classList.add('multimodal-pill');
                pill.textContent = `Analyzed via ${mm.label}`;
                metaDiv.appendChild(pill);
            }

            if (mm.extracted_text) {
                const details = document.createElement('details');
                details.classList.add('ocr-details');
                const summary = document.createElement('summary');
                summary.textContent = 'View text read from screenshot';
                const pre = document.createElement('pre');
                pre.textContent = mm.extracted_text;
                details.appendChild(summary);
                details.appendChild(pre);
                metaDiv.appendChild(details);
            }

            textDiv.appendChild(metaDiv);
        }

        const metaRow = document.createElement('div');
        metaRow.classList.add('message-meta');

        const timeDiv = document.createElement('div');
        timeDiv.classList.add('message-time');
        timeDiv.textContent = formatTimestamp(timestamp);
        metaRow.appendChild(timeDiv);

        if (sender === 'bot' && 'speechSynthesis' in window && text) {
            const speakBtn = document.createElement('button');
            speakBtn.type = 'button';
            speakBtn.classList.add('message-speak-btn');
            speakBtn.setAttribute('aria-label', 'Read message aloud');
            speakBtn.title = 'Read aloud';
            speakBtn.innerHTML = '<i class="fa-solid fa-volume-high"></i>';
            speakBtn.addEventListener('click', () => {
                window.speakText(text, { force: true, button: speakBtn });
            });
            metaRow.appendChild(speakBtn);
        }

        contentDiv.appendChild(textDiv);
        contentDiv.appendChild(metaRow);
        messageDiv.appendChild(contentDiv);

        chatMessages.appendChild(messageDiv);
        scrollToBottom();

        // If it's a bot message, read it out loud
        if (sender === 'bot' && newMessage) {
            window.speakText(text);
        }
    }

    /**
     * Show typing indicator
     */
    function showTypingIndicator() {
        if (isTyping) return;

        isTyping = true;
        setSuggestionsDisabled(true);
        const typingDiv = document.createElement('div');
        typingDiv.classList.add('message', 'bot-message', 'typing-message');

        const avatarDiv = document.createElement('div');
        avatarDiv.classList.add('message-avatar');

        const avatarIcon = document.createElement('i');
        avatarIcon.classList.add('fa-solid', 'fa-robot');

        avatarDiv.appendChild(avatarIcon);
        typingDiv.appendChild(avatarDiv);

        const contentDiv = document.createElement('div');
        contentDiv.classList.add('message-content');

        const textDiv = document.createElement('div');
        textDiv.classList.add('message-text');

        const typingIndicator = document.createElement('div');
        typingIndicator.classList.add('typing-indicator');

        for (let i = 0; i < 3; i++) {
            const dot = document.createElement('div');
            dot.classList.add('typing-dot');
            typingIndicator.appendChild(dot);
        }

        textDiv.appendChild(typingIndicator);
        contentDiv.appendChild(textDiv);
        typingDiv.appendChild(contentDiv);

        chatMessages.appendChild(typingDiv);
        scrollToBottom();
    }

    /**
     * Hide typing indicator
     */
    function hideTypingIndicator() {
        const typingMessage = document.querySelector('.typing-message');
        if (typingMessage) {
            typingMessage.remove();
        }
        isTyping = false;
        setSuggestionsDisabled(false);
    }

    /**
     * Clear chat messages with confirmation
     */
    function clearChat() {
        // Show a confirmation dialog
        const confirmClear = confirm("Are you sure you want to clear the chat history? This action cannot be undone.");

        if (confirmClear) {
            const messages = Array.from(document.querySelectorAll('.message'));
            messages.forEach(msg => msg.remove());

            // Clear active session conversations from database and rotate session ID atomically
            const oldSessionId = sessionId;
            clearConversationsFromDB(oldSessionId);

            sessionId = generateSessionId();
            localStorage.setItem(SESSION_STORAGE_KEY, sessionId);
            conversationContext = { session_id: sessionId };
            hideTypingIndicator();
            isSending = false;
            if (sendButton) sendButton.disabled = false;
            showWelcomeMessage();

            // Notify backend to restart the old session without overwriting our new client sessionId
            fetch('/api/reset_session', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ sender_id: oldSessionId })
            }).catch(err => console.warn('Could not notify backend of session reset:', err));
        }
    }

    /**
     * Clear conversations for a session from the database
     */
    async function clearConversationsFromDB(targetSessionId) {
        try {
            if (typeof window.DB.clearSession === 'function') {
                await window.DB.clearSession(targetSessionId);
            } else if (window.DB.db) {
                await window.DB.db.conversations.clear();
            }
        } catch (error) {
            console.error('Error clearing conversations from database:', error);
        }
    }

    /**
     * Scroll to bottom of chat messages
     */
    function scrollToBottom() {
        chatMessages.scrollTop = chatMessages.scrollHeight;
    }

    // Expose safe helper inside DOMContentLoaded scope
    window.sendToRasa = function (message) {
        if (!message) return;
        chatInput.value = message;
        sendMessage();
    };
});