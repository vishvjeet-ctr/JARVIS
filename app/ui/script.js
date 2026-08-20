// Theme configuration mapping
const themeColors = {
    "amber": { hex: "#FF9100", rgb: "255,145,0" },
    "cyan": { hex: "#00E5FF", rgb: "0,229,255" },
    "blue": { hex: "#0088FF", rgb: "0,136,255" },
    "purple": { hex: "#9D00FF", rgb: "157,0,255" },
    "green": { hex: "#00E676", rgb: "0,230,118" }
};

// Python bridge exposes methods via `window.pywebview.api`
let pyApi = null;

window.addEventListener('pywebviewready', function() {
    pyApi = window.pywebview.api;
    // Tell python UI is ready
    pyApi.on_ui_ready();
    refreshMemoryPanel();
});

async function refreshMemoryPanel() {
    if (!pyApi || !pyApi.get_recent_activity) return;
    const list = document.getElementById('memory-events');
    if (!list) return;
    try {
        const events = await pyApi.get_recent_activity();
        list.replaceChildren();
        if (!events || events.length === 0) {
            const empty = document.createElement('li');
            empty.innerText = 'No recorded activity yet.';
            list.appendChild(empty);
            return;
        }
        events.slice(0, 5).forEach(event => {
            const row = document.createElement('li');
            const type = (event.type || 'ACTIVITY').replaceAll('_', ' ');
            row.innerText = `${type} — ${event.title || 'Activity'}`;
            list.appendChild(row);
        });
    } catch (_) {
        // The voice workflow remains fully functional if the visual feed fails.
    }
}

// Voice-first user experience: hide type/send UI in normal operation.
function setVoiceMode(enabled) {
    const row = document.getElementById('voice-input-row');
    if (!row) return;
    row.style.display = enabled ? 'none' : 'none';
    row.setAttribute('aria-hidden', 'true');
}

// Update state from Python
function updateState(status, text, detail) {
    document.getElementById('status-text').innerText = status;
    document.getElementById('subtitles').innerText = text;
    setVoiceMode(true);

    if (detail) {
        document.getElementById('task-panel').style.display = 'block';
        document.getElementById('task-desc').innerText = detail;
    } else if (status !== 'EXECUTING') {
        document.getElementById('task-panel').style.display = 'none';
    }

    // Apply state class to core for animations
    const core = document.getElementById('ai-core');
    core.className = 'core-container state-' + status.toLowerCase();
}

// Set UI Theme Colors
function setTheme(colorName) {
    const color = themeColors[colorName] || themeColors['amber'];
    document.documentElement.style.setProperty('--accent', color.hex);
    document.documentElement.style.setProperty('--accent-glow', `rgba(${color.rgb}, 0.6)`);
}

// Audio amplitude reactivity
function updateAmplitude(amplitude) {
    // Amplitude is 0.0 to 1.0
    const scale = 1 + (amplitude * 0.5);
    const opacity = Math.min(1.0, amplitude * 2);
    
    const wf = document.getElementById('waveform');
    wf.style.transform = `scale(${scale})`;
    wf.style.opacity = opacity;
    
    // Also slightly pulse energy sphere
    if (amplitude > 0.1) {
        document.getElementById('energy-sphere').style.transform = `scale(${1 + (amplitude*0.2)})`;
    } else {
        document.getElementById('energy-sphere').style.transform = '';
    }
}

// Handle User Input Submission
function sendCommand() {
    const input = document.getElementById('command-input');
    const cmd = input.value.trim();
    if (cmd && pyApi) {
        document.getElementById('subtitles').innerText = cmd;
        pyApi.submit_command(cmd);
        input.value = '';
    }
}

document.getElementById('command-input').addEventListener('keypress', function(e) {
    if (e.key === 'Enter') sendCommand();
});
