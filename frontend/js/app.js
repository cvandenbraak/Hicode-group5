// Global voice-related variables and functions
let recognition = null;
let isListening = false;
let synth = window.speechSynthesis;
let isSpeaking = false;

/**
 * Toggle speech recognition
 */
function toggleSpeechRecognition() {
    if (isListening) {
        recognition.stop();
    } else {
        // Clear any existing text
        document.querySelector('.chat-input textarea').value = '';
        recognition.start();
    }
}

speakTextQueue = [];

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
    const voiceControls = document.querySelector('.voice-controls');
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
        { title: 'Reporting a move / DigiD', payload: "I'm moving to Nijmegen. Do I need DigiD to report it?" },
        { title: 'Housing issue', payload: 'Where can I report an employer housing or landlord issue?' }
    ];

    // State
    let isTyping = false;
    let pendingImageFile = null;
    let pendingImageDataUrl = null;
    let dragDepth = 0;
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

    function openLightbox(src) {
        if (!imageLightbox || !lightboxImage || !src) return;
        lightboxImage.src = src;
        imageLightbox.style.display = 'flex';
    }

    function closeLightbox() {
        if (!imageLightbox || !lightboxImage) return;
        imageLightbox.style.display = 'none';
        lightboxImage.src = '';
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
    initVoices().then(voices => {
        console.log('Available voices:', voices.map(v => v.name).join(', '));
    });
    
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
            voiceIndicator.style.display = 'block';
        };

        recognition.onresult = (event) => {
            const transcript = Array.from(event.results)
                .map(result => result[0])
                .map(result => result.transcript)
                .join('');
            
            chatInput.value = transcript;
            autoResizeTextarea();
        };

        recognition.onend = () => {
            isListening = false;
            micButton.classList.remove('listening');
            voiceIndicator.style.display = 'none';
            
            // If we have content, send after a short delay to allow user to see what was recognized
            if (chatInput.value.trim()) {
                setTimeout(() => {
                    sendMessage();
                }, 1000);
            }
        };

        recognition.onerror = (event) => {
            console.error('Speech recognition error', event.error);
            isListening = false;
            micButton.classList.remove('listening');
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
                        if (Array.isArray(conversation.buttons) && conversation.buttons.length > 0) {
                            lastButtons = conversation.buttons;
                        }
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
            "Hi! I'm **SettleNL**. Ask me in your own words, **upload or paste (`Cmd+V`) a screenshot**, or click a starter topic below about:\n" +
            "• **Dutch letters & official terms** (paste text or attach a photo/screenshot of a letter)\n" +
            "• **Local taxes** (waste, sewage, property, water board, remission)\n" +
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

    async function exportTranscript() {
        try {
            const conversations = (await loadRecentConversations()) || [];
            const payload = {
                source: 'pilot_user_study',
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
                lines.push(String(c.message || '').trim());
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
     * Load recent conversations from the database for UI display only.
     * Session state lives in Rasa's tracker store keyed by sessionId.
     */
    async function loadRecentConversations() {
        try {
            const conversations = (await window.DB.getConversations())
                .sort((a, b) => new Date(a.timestamp) - new Date(b.timestamp));

            return conversations;
        } catch (error) {
            console.error('Error loading conversations:', error);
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
        const message = chatInput.value.trim();
        const imageFile = pendingImageFile;
        const imageDataUrl = pendingImageDataUrl;
        if (!message && !imageFile) return;

        // Current timestamp
        const timestamp = new Date();
        const displayMessage = message || (imageFile ? 'Explain this screenshot' : '');

        // Add user message to chat (with image thumbnail if attached)
        addMessageToChat('user', displayMessage, timestamp, true, { imageDataUrl });

        // Save user message to database
        window.DB.saveConversation({
            sender: 'user',
            message: displayMessage,
            imageDataUrl: imageDataUrl || undefined,
            context: conversationContext,
            timestamp: timestamp.toISOString()
        });

        // Clear input and staged screenshot
        chatInput.value = '';
        chatInput.style.height = 'auto';
        clearPendingImage();

        // Show typing indicator
        showTypingIndicator();

        // Route to multimodal endpoint if a screenshot is attached, otherwise standard Rasa text endpoint
        let requestPromise;
        if (imageFile) {
            requestPromise = window.rasaAPI
                ? window.rasaAPI.sendMultimodal(imageFile, message, conversationContext, { senderId: sessionId })
                : (() => {
                    const formData = new FormData();
                    formData.append('image', imageFile, imageFile.name || 'screenshot.png');
                    formData.append('message', message);
                    formData.append('sender_id', sessionId);
                    formData.append('context', JSON.stringify(conversationContext));
                    return fetch('/api/send_multimodal', { method: 'POST', body: formData }).then(r => r.json());
                })();
        } else {
            requestPromise = window.rasaAPI
                ? window.rasaAPI.sendMessage(message, conversationContext, { senderId: sessionId })
                : fetch('/api/send_message', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        sender_id: sessionId,
                        message: message,
                        context: conversationContext
                    })
                }).then(response => {
                    if (!response.ok) {
                        throw new Error(`Server responded with ${response.status}: ${response.statusText}`);
                    }
                    return response.json();
                });
        }

        requestPromise
            .then(data => {
                console.log("Response from backend:", data);
                const responseTimestamp = new Date();
                hideTypingIndicator();

                if (data.fallback_response) {
                    addMessageToChat('bot', data.fallback_response[0].text, responseTimestamp);
                    return;
                }

                handleRasaResponse(data, responseTimestamp);
            })
            .catch(error => {
                const errorTimestamp = new Date();
                console.error('Error getting response:', error);
                hideTypingIndicator();
                addMessageToChat('bot', 'Sorry, I encountered a network error. Please try again later.', errorTimestamp);
            });
    }

    /**
     * Handle Rasa response and perform actions based on it
     * @param {Object} response - Response from Rasa backend
     * @param {Date} timestamp - Timestamp when response was received
     */
    function handleRasaResponse(response, timestamp) {
        console.log("Processing response:", response);
        
        // Check if response is an array (direct messages)
        if (Array.isArray(response)) {
            const suggestions = extractSuggestionsFromResponse(response);
            response.forEach((message, idx) => {
                if (message.text) {
                    addMessageToChat('bot', message.text, timestamp);

                    // Save bot response to database
                    window.DB.saveConversation({
                        sender: 'bot',
                        message: message.text,
                        buttons: idx === response.length - 1 && suggestions.length > 0 ? suggestions : undefined,
                        context: conversationContext,
                        timestamp: timestamp.toISOString()
                    });
                }
            });
            if (suggestions.length > 0) {
                renderSuggestions(suggestions, {
                    contextual: true,
                    showUploadAction: shouldOfferUploadChip(response)
                });
            } else {
                renderSuggestions(DEFAULT_STARTER_SUGGESTIONS, { contextual: false });
            }
            return;
        }
        
        const suggestions = extractSuggestionsFromResponse(response);

        // Handle messages
        if (response.messages && response.messages.length > 0) {
            const lastTextIdx = response.messages.reduce((acc, m, idx) => (m.text ? idx : acc), -1);
            response.messages.forEach((message, idx) => {
                if (message.text) {
                    const extras = idx === 0 && response.multimodal ? { multimodal: response.multimodal } : {};
                    addMessageToChat('bot', message.text, timestamp, true, extras);

                    // Save bot response to database
                    window.DB.saveConversation({
                        sender: 'bot',
                        message: message.text,
                        buttons: idx === lastTextIdx && suggestions.length > 0 ? suggestions : undefined,
                        multimodal: extras.multimodal || undefined,
                        context: response.context || conversationContext,
                        timestamp: timestamp.toISOString()
                    });
                }
            });
        }

        if (suggestions.length > 0) {
            renderSuggestions(suggestions, {
                contextual: true,
                showUploadAction: shouldOfferUploadChip(response.messages)
            });
        } else {
            renderSuggestions(DEFAULT_STARTER_SUGGESTIONS, { contextual: false });
        }

        // Process actions from Rasa
        if (response.actions && response.actions.length > 0) {
            response.actions.forEach(action => {
                executeAction(action, response.context);
            });
        }

        // Update conversation context
        if (response.context) {
            conversationContext = {
                ...conversationContext,
                ...response.context
            };
        }
        
        // If no response was processed, show a fallback message
        if ((!response.messages || response.messages.length === 0) && 
            (!response.actions || response.actions.length === 0)) {
            addMessageToChat('bot', "I'm processing your request. Please give me a moment.", timestamp);
        }
    }

    /**
     * Execute actions received from Rasa
     * @param {Object} action - Action to execute
     * @param {Object} context - Context for the action
     */
    function executeAction(action, context) {
        switch (action.name) {
            default:
                console.log('Unknown action:', action.name);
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
            img.alt = 'Uploaded screenshot';
            img.classList.add('message-image');
            img.title = 'Click to view full size';
            img.addEventListener('click', () => openLightbox(extras.imageDataUrl));
            imgWrap.appendChild(img);
            textDiv.appendChild(imgWrap);
        }

        // Escape HTML first to prevent XSS and preserve pasted <...> text, then apply markdown
        const escaped = String(text || '')
            .replace(/&/g, '&amp;')
            .replace(/</g, '&lt;')
            .replace(/>/g, '&gt;')
            .replace(/"/g, '&quot;');
        const formattedText = escaped
            .replace(/\n/g, '<br>')
            .replace(/\*\*(.*?)\*\*/g, '<strong>$1</strong>')
            .replace(/\*(.*?)\*/g, '<em>$1</em>')
            .replace(/```([\s\S]*?)```/g, '<pre><code>$1</code></pre>')
            .replace(/`(.*?)`/g, '<code>$1</code>')
            .replace(/(https?:\/\/[^\s<]+)/g, (match) => {
                const cleanUrl = match.replace(/[.,);:!?]+$/, '');
                const trailing = match.slice(cleanUrl.length);
                return `<a href="${cleanUrl}" target="_blank" rel="noopener noreferrer" class="chat-link">${cleanUrl}</a>${trailing}`;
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

            // Clear conversations from database
            clearConversationsFromDB();

            // Reset Rasa session and rotate session ID
            const oldSessionId = sessionId;
            sessionId = generateSessionId();
            localStorage.setItem(SESSION_STORAGE_KEY, sessionId);
            conversationContext = { session_id: sessionId };
            showWelcomeMessage();

            fetch('/api/reset_session', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ sender_id: oldSessionId })
            })
                .then(res => res.ok ? res.json() : null)
                .then(data => {
                    if (data && data.sender_id) {
                        sessionId = data.sender_id;
                        localStorage.setItem(SESSION_STORAGE_KEY, sessionId);
                        conversationContext = { session_id: sessionId };
                    }
                })
                .catch(err => console.warn('Could not notify backend of session reset:', err));
        }
    }

    /**
     * Clear conversations from the database
     */
    async function clearConversationsFromDB() {
        try {
            await window.DB.db.conversations.clear();
            console.log('Deleted all conversations from database');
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


// Make the function available globally
window.speakText = speakText;