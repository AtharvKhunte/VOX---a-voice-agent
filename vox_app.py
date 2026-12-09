import webview
import threading
import time
import json
from voice_utils import speak, listen
import requests

MAX_HISTORY_PAIRS = 10
messages = [
    {"role": "system", "content": "You are a concise voice assistant. Limit all responses to 1-2 short sentences maximum."}
]

def trim_history():
    system_msg = messages[0]
    conversation = messages[1:]
    max_messages = MAX_HISTORY_PAIRS * 2
    if len(conversation) > max_messages:
        conversation = conversation[-max_messages:]
    messages[:] = [system_msg] + conversation

def ask_ollama(user_text: str) -> str:
    messages.append({"role": "user", "content": user_text})
    trim_history()
    start = time.time()
    try:
        response = requests.post(
            "http://localhost:11434/api/chat",
            json={"model": "llama3.2", "messages": messages, "stream": False},
            timeout=90
        )
        print(f"[DEBUG] request completed in {time.time()-start:.2f}s")
        response.raise_for_status()
        reply = response.json()["message"]["content"]
        messages.append({"role": "assistant", "content": reply})
        return reply
    except requests.exceptions.Timeout:
        print(f"[DEBUG] TIMED OUT after {time.time()-start:.2f}s")
        return "Sorry, that took too long. Please try again."
    except requests.exceptions.ConnectionError:
        print(f"[DEBUG] CONNECTION ERROR after {time.time()-start:.2f}s")
        return "I can't reach the local AI server right now."
    except requests.exceptions.RequestException as e:
        print(f"[DEBUG] RequestException after {time.time()-start:.2f}s: {e}")
        return "Something went wrong talking to the AI."
    except (KeyError, ValueError) as e:
        print(f"[DEBUG] Bad response format: {e}")
        return "I got a strange response, please try again."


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
            print("[DEBUG] about to listen")
            user_text = listen()
            print(f"[DEBUG] listen returned: {user_text}")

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
            print("[DEBUG] about to call ask_ollama")
            reply = ask_ollama(user_text)
            print(f"[DEBUG] ask_ollama returned: {reply}")
            self._js(f"addLine({json.dumps(reply)}, 'agent')")
            self._js("setState('speaking')")
            speak(" ".join(reply.split()))

        self._js("resetToIdle()")


api = Api()
window = webview.create_window("Vox", "vox_ui.html", js_api=api, width=480, height=700)
webview.start()