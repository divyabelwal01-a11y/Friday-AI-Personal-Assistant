
"""Server-side voice using Python: pyttsx3 (text-to-speech) and SpeechRecognition (microphone).
The browser also has its own Web Speech engine (see static/js/voice.js)."""
import threading

_speak_lock = threading.Lock()


def tts_available():
    try:
        import pyttsx3  # noqa: F401
        return True
    except ImportError:
        return False


def stt_available():
    try:
        import speech_recognition  # noqa: F401
        import pyaudio  # noqa: F401
        return True
    except ImportError:
        return False


def list_voices():
    import pyttsx3
    engine = pyttsx3.init()
    try:
        return [{"id": v.id, "name": v.name} for v in engine.getProperty("voices")]
    finally:
        try:
            engine.stop()
        except Exception:
            pass


def speak(text, rate=1.0, volume=1.0, voice_id=None):
    """Speak in a background thread so the HTTP request returns immediately."""
    import pyttsx3

    def run():
        with _speak_lock:
            try:
                engine = pyttsx3.init()
                engine.setProperty("rate", int(190 * max(0.5, min(2.0, rate))))
                engine.setProperty("volume", max(0.0, min(1.0, volume)))
                if voice_id:
                    engine.setProperty("voice", voice_id)
                engine.say(text[:1500])
                engine.runAndWait()
            except Exception:
                pass

    threading.Thread(target=run, daemon=True).start()


def listen(language="en-US", timeout=6, phrase_limit=12):
    """Record one phrase from the server's microphone. Returns (text, error)."""
    try:
        import speech_recognition as sr
    except ImportError:
        return None, "SpeechRecognition is not installed."
    rec = sr.Recognizer()
    try:
        with sr.Microphone() as source:
            rec.adjust_for_ambient_noise(source, duration=0.4)
            audio = rec.listen(source, timeout=timeout, phrase_time_limit=phrase_limit)
    except sr.WaitTimeoutError:
        return None, "I didn't hear anything."
    except (AttributeError, OSError):
        return None, "No microphone available. Install PyAudio and check your microphone."
    try:
        return rec.recognize_google(audio, language=language), None
    except sr.UnknownValueError:
        return None, "I couldn't understand that."
    except sr.RequestError:
        return None, "The speech recognition service is unreachable."
