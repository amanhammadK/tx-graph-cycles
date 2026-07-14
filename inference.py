import torch
from transformers import pipeline

class RealPredictor:
    def __init__(self):
        print(f"Downloading real small model from HuggingFace for {name}...")
        # Using a fast, real model
        self.classifier = pipeline("sentiment-analysis", model="distilbert-base-uncased-finetuned-sst-2-english")

    def predict(self, text):
        return self.classifier(text)

if __name__ == "__main__":
    model = RealPredictor()
    print(model.predict("This is an amazing and incredibly valuable enterprise product!"))