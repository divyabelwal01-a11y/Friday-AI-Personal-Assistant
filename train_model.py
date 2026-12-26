
# =====================================================================
"""Train the intent model from jarvis/nlp/data/intents.json.
   python train_model.py            -> train with the current dataset
   python train_model.py --rebuild  -> regenerate the dataset from templates first"""
import argparse
import json

from jarvis.nlp.build_dataset import build
from jarvis.nlp.engine import MODEL_FILE, train

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--rebuild", action="store_true", help="regenerate intents.json from templates")
    args = ap.parse_args()
    if args.rebuild:
        build()
    metrics = train()
    print(json.dumps(metrics, indent=2))
    print("Model saved to", MODEL_FILE)
