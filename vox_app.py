import webview
import threading
import time
import json
import re
import queue
from voice_utils import speak, listen
import requests

MAX_HISTORY_PAIRS = 10
messages = [
    {"role": "system", "content": "You are a concise voice assistant. Limit all responses to 1-2 short sentences maximum."}
]

SENTENCE_END = re.compile(r'(?<=[.!?])\s+')

def trim_history():
    system_msg = messages[0]
    conversation = messages[1:]
    max_messages = MAX_HISTORY_PAIRS * 2
    if len(conversation) > max_messages:
        conversation = conversation[-max_messages:]
    messages[:] = [system_msg] + conversation

def _tts_worker(sentence_q: queue.Queue):
    """Runs in its own thread: speaks completed sentences as they arrive,
    independent of how fast the model is still streaming the rest."""
    while True:
        sentence = sentence_q.get()
        if sentence is None:  # sentinel = stream done
            break
        speak(" ".join(sentence.split()))

def ask_ollama_stream(user_text: str, on_chunk, sentence_q: queue.Queue) -> str:
    """Streams the reply from Ollama. Calls on_chunk(text_piece) as tokens
    arrive for live UI updates, and pushes completed sentences onto
    sentence_q so the TTS worker can speak them while generation continues."""
    messages.append({"role": "user", "content": user_text})
    trim_history()
    full_reply = ""
    pending = ""
    start = time.time()
    try:
        with requests.post(
            "http://localhost:11434/api/chat",
            json={"model": "llama3.2", "messages": messages, "stream": True},
            timeout=90,
            stream=True
        ) as response:
            response.raise_for_status()
            for line in response.iter_lines():
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except json.JSONDecodeError:
                    continue
                piece = data.get("message", {}).get("content", "")
                if piece:
                    full_reply += piece
                    pending += piece
                    on_chunk(piece)

                    parts = SENTENCE_END.split(pending)
                    if len(parts) > 1:
                        for complete in parts[:-1]:
                            if complete.strip():
                                sentence_q.put(complete.strip())
                        pending = parts[-1]
                if data.get("done"):
                    break

        if pending.strip():
            sentence_q.put(pending.strip())

        print(f"[DEBUG] stream completed in {time.time()-start:.2f}s")
        messages.append({"role": "assistant", "content": full_reply})
        return full_reply

    except requests.exceptions.Timeout:
        msg = "Sorry, that took too long. Please try again."
        on_chunk(msg)
        sentence_q.put(msg)
        return msg
    except requests.exceptions.ConnectionError:
        msg = "I can't reach the local AI server right now."
        on_chunk(msg)
        sentence_q.put(msg)
        return msg
    except requests.exceptions.RequestException as e:
        print(f"[DEBUG] RequestException: {e}")
        msg = "Something went wrong talking to the AI."
        on_chunk(msg)
        sentence_q.put(msg)
        return msg


class Api:
    def __init__(self):
        self.running = False
        self.thread = None

    def start_pipeline(self):
        if self.running or (self.thread and self.thread.is_alive()):
            return
        self.running = True
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def stop_pipeline(self):
        self.running = False

    def _js(self, code: str):
        window.evaluate_js(code)

    def _loop(self):
        self._js("setState('speaking')")
        self._js("addLine('Vox initialized!', 'agent')")
        speak("Vox initialized!")

        while self.running:
            self._js("setState('listening')")
            user_text = listen()

            if not self.running:
                break
            if user_text is None:
                continue

            self._js(f"addLine({json.dumps(user_text)}, 'user')")

            if user_text.strip().lower() in ("exit", "bye"):
                self._js("addLine('Goodbye!', 'agent')")
                self._js("setState('speaking')")
                speak("Goodbye!")
                self.running = False
                self._js("resetToIdle()")
                return

            self._js("setState('thinking')")

            sentence_q = queue.Queue()
            tts_thread = threading.Thread(target=_tts_worker, args=(sentence_q,), daemon=True)
            tts_thread.start()

            self._js("addLine('', 'agent')")
            first_chunk = True

            def on_chunk(piece):
                nonlocal first_chunk
                if first_chunk:
                    self._js("setState('speaking')")
                    first_chunk = False
                self._js(f"appendToLastAgentLine({json.dumps(piece)})")

            ask_ollama_stream(user_text, on_chunk, sentence_q)

            sentence_q.put(None)  # tell TTS worker the stream is done
            tts_thread.join()     # wait for queued speech to finish before listening again

        self._js("resetToIdle()")


api = Api()
window = webview.create_window("Vox", "vox_ui.html", js_api=api, width=480, height=700)
webview.start()