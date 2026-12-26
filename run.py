
"""Entry point:  python run.py   ->  http://127.0.0.1:5000"""
from jarvis import create_app

app = create_app()

if __name__ == "__main__":
    # Bound to localhost on purpose: desktop automation must only be reachable from this machine.
    app.run(host="127.0.0.1", port=5000, debug=False, threaded=True)
