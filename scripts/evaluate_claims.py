
import json
import csv
from pathlib import Path

from sklearn.metrics import (
    accuracy_score,
    precision_score,
    recall_score,
    f1_score,
    confusion_matrix,
    classification_report
)

from greencheck.claims import (
    load_models,
    detect_claim_batch,
    keyword_baseline
)


# Project folders
PROJECT_ROOT = Path(__file__).resolve().parents[1]

DATA_FILE = PROJECT_ROOT / "data" / "environmental_claims_test.json"

RESULTS_DIR = PROJECT_ROOT / "analysis_results"

RESULTS_DIR.mkdir(exist_ok=True)


# Load expert-labelled test data
with open(DATA_FILE, "r", encoding="utf-8") as file:
    dataset = json.load(file)

texts = [item["text"] for item in dataset]
true_labels = [int(item["label"]) for item in dataset]

print("TEST SENTENCES:", len(texts))


# Load ClimateBERT models
print("\n--LOADING MODELS--")

_, claim_model, _ = load_models()


# ClimateBERT predictions
print("\n--RUNNING CLIMATEBERT--")

claim_results = detect_claim_batch(
    texts,
    claim_model,
    batch_size=16
)

climatebert_predictions = [
    1 if is_claim else 0
    for is_claim, score in claim_results
]


# Keyword baseline predictions
print("\n--RUNNING KEYWORD BASELINE--")

baseline_predictions = [
    1 if keyword_baseline(text) else 0
    for text in texts
]


# Calculate evaluation metrics
def evaluate_model(name, predictions):

    results = {
        "model": name,
        "accuracy": accuracy_score(true_labels, predictions),
        "precision": precision_score(
            true_labels, predictions, zero_division=0
        ),
        "recall": recall_score(
            true_labels, predictions, zero_division=0
        ),
        "f1_score": f1_score(
            true_labels, predictions, zero_division=0
        )
    }

    print("\n", name)
    print("----")
    print("ACCURACY:", round(results["accuracy"], 4))
    print("PRECISION:", round(results["precision"], 4))
    print("RECALL:", round(results["recall"], 4))
    print("F1-SCORE:", round(results["f1_score"], 4))

    print("\nCONFUSION MATRIX:")
    print(confusion_matrix(true_labels, predictions))

    print("\nCLASSIFICATION REPORT:")
    print(
        classification_report(
            true_labels,
            predictions,
            labels=[0, 1],
            target_names=["No claim", "Claim"],
            zero_division=0
        )
    )

    return results


# Evaluate both approaches
climatebert_results = evaluate_model(
    "ClimateBERT",
    climatebert_predictions
)

baseline_results = evaluate_model(
    "Keyword Baseline",
    baseline_predictions
)


# Save metrics to CSV
results = [
    climatebert_results,
    baseline_results
]

csv_file = RESULTS_DIR / "claims_evaluation.csv"

with open(csv_file, "w", newline="", encoding="utf-8") as file:
    writer = csv.DictWriter(
        file,
        fieldnames=[
            "model",
            "accuracy",
            "precision",
            "recall",
            "f1_score"
        ]
    )

    writer.writeheader()
    writer.writerows(results)


# Save detailed predictions
predictions_file = RESULTS_DIR / "claims_test_predictions.csv"

with open(predictions_file, "w", newline="", encoding="utf-8") as file:
    writer = csv.writer(file)

    writer.writerow([
        "text",
        "expert_label",
        "climatebert_prediction",
        "keyword_baseline_prediction"
    ])

    for text, true_label, model_pred, baseline_pred in zip(
        texts,
        true_labels,
        climatebert_predictions,
        baseline_predictions
    ):
        writer.writerow([
            text,
            true_label,
            model_pred,
            baseline_pred
        ])


print("\nEVALUATION COMPLETED SUCCESSFULLY.")
print("METRICS SAVED:", csv_file)
print("PREDICTIONS SAVED:", predictions_file)
