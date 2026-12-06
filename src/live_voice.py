"""Self-contained HTML/JS Gemini Live API continuous voice component with live cost tracking."""

import json


def build_live_voice_html(
    api_key: str,
    system_prompt: str,
    model_name: str = "models/gemini-3.8-live",
    voice_name: str = "Puck",
) -> str:
    """Return an HTML/JS widget that streams mic audio to Gemini Live API over WebSocket."""
    safe_key = json.dumps(api_key)
    safe_prompt = json.dumps(system_prompt)
    safe_model = json.dumps(model_name)
    safe_voice = json.dumps(voice_name)

    return f"""<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8" />
<style>
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
    margin: 0;
    padding: 12px;
    background: #0e1117;
    color: #fafafa;
  }}
  .panel {{
    border: 1px solid #262730;
    border-radius: 10px;
    padding: 16px;
    background: #161a24;
  }}
  .controls {{
    display: flex;
    gap: 10px;
    align-items: center;
    flex-wrap: wrap;
    margin-bottom: 12px;
  }}
  button {{
    padding: 9px 16px;
    border-radius: 8px;
    border: none;
    font-weight: 600;
    cursor: pointer;
    font-size: 14px;
  }}
  #startBtn {{ background: #22c55e; color: #052e16; }}
  #startBtn:disabled {{ opacity: 0.5; cursor: not-allowed; }}
  #stopBtn {{ background: #ef4444; color: #fff; }}
  #stopBtn:disabled {{ opacity: 0.5; cursor: not-allowed; }}
  #copyBtn {{ background: #3b82f6; color: #fff; }}
  .status {{
    font-size: 13px;
    color: #9ca3af;
    margin-left: auto;
  }}
  .cost-badge {{
    font-size: 12px;
    background: #1f2937;
    color: #fde68a;
    padding: 4px 10px;
    border-radius: 999px;
    border: 1px solid #374151;
  }}
  .transcript {{
    height: 290px;
    overflow-y: auto;
    border: 1px solid #262730;
    border-radius: 8px;
    padding: 12px;
    background: #0e1117;
    font-size: 14px;
    line-height: 1.5;
  }}
  .msg {{ margin-bottom: 10px; }}
  .ai {{ color: #93c5fd; }}
  .user {{ color: #86efac; }}
  .sys {{ color: #9ca3af; font-style: italic; font-size: 12px; }}
</style>
</head>
<body>
<div class="panel">
  <div class="controls">
    <button id="startBtn">Start Live Audio</button>
    <button id="stopBtn" disabled>Stop Call</button>
    <button id="copyBtn">Copy Transcript</button>
    <span class="cost-badge" id="costBadge">Est. Cost: $0.0000</span>
    <span class="status" id="status">Idle — click Start Live Audio</span>
  </div>
  <div class="transcript" id="transcript">
    <div class="sys">Ready. Allow microphone access when prompted. You can interrupt the interviewer naturally while speaking.</div>
  </div>
</div>

<script>
const API_KEY = {safe_key};
const SYSTEM_PROMPT = {safe_prompt};
const MODEL_NAME = {safe_model};
const VOICE_NAME = {safe_voice};

let ws = null;
let audioCtx = null;
let mediaStream = null;
let processor = null;
let playCtx = null;
let nextPlayTime = 0;
let activeSources = [];
const transcriptLines = [];
let totalLiveCostUsd = 0.0;

const startBtn = document.getElementById("startBtn");
const stopBtn = document.getElementById("stopBtn");
const copyBtn = document.getElementById("copyBtn");
const statusEl = document.getElementById("status");
const costBadge = document.getElementById("costBadge");
const transcriptEl = document.getElementById("transcript");

function addLine(role, text) {{
  if (!text || !text.trim()) return;
  const div = document.createElement("div");
  div.className = "msg " + (role === "Interviewer" ? "ai" : role === "Candidate" ? "user" : "sys");
  div.textContent = role + ": " + text.trim();
  transcriptEl.appendChild(div);
  transcriptEl.scrollTop = transcriptEl.scrollHeight;
  if (role === "Interviewer" || role === "Candidate") {{
    transcriptLines.push(role.toUpperCase() + ": " + text.trim());
  }}
}}

function accumulateUsage(u) {{
  if (!u) return;
  let audioIn = 0, textIn = 0, audioOut = 0, textOut = 0;
  (u.promptTokensDetails || []).forEach(d => {{
    if ((d.modality || "").toUpperCase().includes("AUDIO")) audioIn += (d.tokenCount || 0);
    else textIn += (d.tokenCount || 0);
  }});
  (u.responseTokensDetails || []).forEach(d => {{
    if ((d.modality || "").toUpperCase().includes("AUDIO")) audioOut += (d.tokenCount || 0);
    else textOut += (d.tokenCount || 0);
  }});
  if (!audioIn && !textIn && u.promptTokenCount) textIn = u.promptTokenCount;
  if (!audioOut && !textOut && u.responseTokenCount) audioOut = u.responseTokenCount;

  // Gemini 3.8 Live published rates: $3/1M audio in, $0.75/1M text in, $12/1M audio out, $4.50/1M text out
  const turnCost = (audioIn / 1e6) * 3.0 + (textIn / 1e6) * 0.75 + (audioOut / 1e6) * 12.0 + (textOut / 1e6) * 4.50;
  totalLiveCostUsd += turnCost;
  costBadge.textContent = "Est. Cost: $" + totalLiveCostUsd.toFixed(4);
}}

function floatTo16BitPCM(float32Array) {{
  const buffer = new ArrayBuffer(float32Array.length * 2);
  const view = new DataView(buffer);
  for (let i = 0; i < float32Array.length; i++) {{
    let s = Math.max(-1, Math.min(1, float32Array[i]));
    view.setInt16(i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }}
  return buffer;
}}

function arrayBufferToBase64(buffer) {{
  let binary = "";
  const bytes = new Uint8Array(buffer);
  for (let i = 0; i < bytes.byteLength; i++) {{
    binary += String.fromCharCode(bytes[i]);
  }}
  return btoa(binary);
}}

function stopAudioPlayback() {{
  activeSources.forEach(src => {{
    try {{ src.stop(); }} catch (e) {{}}
  }});
  activeSources = [];
  if (playCtx) nextPlayTime = playCtx.currentTime;
}}

function playPCM24k(base64Data) {{
  if (!playCtx) {{
    playCtx = new (window.AudioContext || window.webkitAudioContext)({{ sampleRate: 24000 }});
    nextPlayTime = playCtx.currentTime;
  }}
  const binary = atob(base64Data);
  const len = binary.length / 2;
  const float32 = new Float32Array(len);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  const view = new DataView(bytes.buffer);
  for (let i = 0; i < len; i++) {{
    float32[i] = view.getInt16(i * 2, true) / 32768.0;
  }}
  const audioBuffer = playCtx.createBuffer(1, len, 24000);
  audioBuffer.getChannelData(0).set(float32);
  const src = playCtx.createBufferSource();
  src.buffer = audioBuffer;
  src.connect(playCtx.destination);
  const startAt = Math.max(playCtx.currentTime, nextPlayTime);
  src.start(startAt);
  nextPlayTime = startAt + audioBuffer.duration;
  activeSources.push(src);
}}

let currentAiText = "";
let currentUserText = "";

startBtn.onclick = async () => {{
  try {{
    statusEl.textContent = "Connecting to Gemini Live...";
    startBtn.disabled = true;
    totalLiveCostUsd = 0.0;
    costBadge.textContent = "Est. Cost: $0.0000";
    const url = "wss://generativelanguage.googleapis.com/ws/google.ai.generativelanguage.v1beta.GenerativeService.BidiGenerateContent?key=" + encodeURIComponent(API_KEY);
    ws = new WebSocket(url);

    ws.onopen = async () => {{
      const setupMsg = {{
        setup: {{
          model: MODEL_NAME,
          generationConfig: {{
            responseModalities: ["AUDIO"],
            speechConfig: {{
              voiceConfig: {{ prebuiltVoiceConfig: {{ voiceName: VOICE_NAME }} }}
            }}
          }},
          inputAudioTranscription: {{}},
          outputAudioTranscription: {{}},
          systemInstruction: {{
            parts: [{{ text: SYSTEM_PROMPT }}]
          }}
        }}
      }};
      ws.send(JSON.stringify(setupMsg));

      mediaStream = await navigator.mediaDevices.getUserMedia({{ audio: true }});
      audioCtx = new (window.AudioContext || window.webkitAudioContext)({{ sampleRate: 16000 }});
      const source = audioCtx.createMediaStreamSource(mediaStream);
      processor = audioCtx.createScriptProcessor(4096, 1, 1);
      processor.onaudioprocess = (e) => {{
        if (!ws || ws.readyState !== WebSocket.OPEN) return;
        const pcm = floatTo16BitPCM(e.inputBuffer.getChannelData(0));
        ws.send(JSON.stringify({{
          realtimeInput: {{
            mediaChunks: [{{
              mimeType: "audio/pcm;rate=16000",
              data: arrayBufferToBase64(pcm)
            }}]
          }}
        }}));
      }};
      source.connect(processor);
      processor.connect(audioCtx.destination);

      stopBtn.disabled = false;
      statusEl.textContent = "Live — speak anytime";
      addLine("System", "Connected. Say 'Hello, I am ready' if the interviewer waits.");
    }};

    ws.onmessage = async (event) => {{
      let raw = event.data;
      if (raw instanceof Blob) raw = await raw.text();
      const data = JSON.parse(raw);

      if (data.usageMetadata) {{
        accumulateUsage(data.usageMetadata);
      }}

      if (data.serverContent) {{
        const sc = data.serverContent;
        if (sc.interrupted) {{
          stopAudioPlayback();
        }}
        if (sc.inputTranscription && sc.inputTranscription.text) {{
          currentUserText += sc.inputTranscription.text;
        }}
        if (sc.outputTranscription && sc.outputTranscription.text) {{
          currentAiText += sc.outputTranscription.text;
        }}
        if (sc.modelTurn && sc.modelTurn.parts) {{
          for (const p of sc.modelTurn.parts) {{
            if (p.inlineData && p.inlineData.data) {{
              playPCM24k(p.inlineData.data);
            }}
          }}
        }}
        if (sc.turnComplete) {{
          if (currentUserText.trim()) {{
            addLine("Candidate", currentUserText);
            currentUserText = "";
          }}
          if (currentAiText.trim()) {{
            addLine("Interviewer", currentAiText);
            currentAiText = "";
          }}
        }}
      }}
    }};

    ws.onerror = () => {{
      statusEl.textContent = "WebSocket error — check API key or model name";
    }};
    ws.onclose = () => {{
      statusEl.textContent = "Disconnected";
      startBtn.disabled = false;
      stopBtn.disabled = true;
    }};
  }} catch (err) {{
    statusEl.textContent = "Mic/Connection error: " + err.message;
    startBtn.disabled = false;
  }}
}};

stopBtn.onclick = () => {{
  if (processor) processor.disconnect();
  if (mediaStream) mediaStream.getTracks().forEach(t => t.stop());
  if (audioCtx) audioCtx.close();
  stopAudioPlayback();
  if (ws) ws.close();
  statusEl.textContent = "Stopped — click Copy Transcript and paste below to grade";
}};

copyBtn.onclick = async () => {{
  const text = transcriptLines.join("\\n") + "\\n\\nESTIMATED_LIVE_COST_USD: $" + totalLiveCostUsd.toFixed(4);
  if (!transcriptLines.length) {{
    statusEl.textContent = "No transcript recorded yet";
    return;
  }}
  await navigator.clipboard.writeText(text);
  statusEl.textContent = "Transcript & cost copied! Paste below to generate your /10 scorecard.";
}};
</script>
</body>
</html>
"""
