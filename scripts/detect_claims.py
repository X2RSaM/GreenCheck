
from datetime import datetime, timezone

from greencheck.db import get_db
from greencheck.claims import (
    contains_climate_keyword,
    split_into_sentences,
    keyword_baseline,
    load_models,
    detect_climate_batch,
    detect_claim_batch,
    detect_target_type_batch
)


# Number of paragraphs or sentences processed in one batch
BATCH_SIZE = 32


# Model versions used in this project
MODEL_VERSIONS = {
    "climate_detector": "climatebert/distilroberta-base-climate-detector",
    "environmental_claims": "climatebert/environmental-claims",
    "netzero_reduction": "climatebert/netzero-reduction"
}


def process_paragraph_batch(
    paragraph_batch,
    climate_model,
    claim_model,
    target_model,
    claims_collection,
    counts
):
    """
    Process a batch of paragraphs and store sentence-level predictions.
    """

    climate_candidates = []

    # Count paragraphs and apply the keyword filter
    for paragraph in paragraph_batch:

        paragraph_text = paragraph.get("text", "")

        if not paragraph_text:
            counts["skipped"] += 1
            continue

        counts["processed"] += 1

        if contains_climate_keyword(paragraph_text):
            climate_candidates.append(paragraph)

    # Stop if no paragraphs contain climate keywords
    if not climate_candidates:
        return

    # Check which paragraphs are climate-related
    climate_texts = []

    for paragraph in climate_candidates:
        climate_texts.append(paragraph["text"])

    climate_results = detect_climate_batch(
        climate_texts,
        climate_model,
        BATCH_SIZE
    )

    climate_paragraphs = []

    for paragraph, is_climate in zip(
        climate_candidates,
        climate_results
    ):

        if is_climate:
            climate_paragraphs.append(paragraph)
            counts["climate"] += 1

    # Split climate paragraphs into sentences
    sentence_records = []

    for paragraph in climate_paragraphs:

        sentences = split_into_sentences(paragraph["text"])

        for sentence in sentences:

            sentence_record = {
                "paragraph": paragraph,
                "text": sentence
            }

            sentence_records.append(sentence_record)

    if not sentence_records:
        return

    counts["sentences"] += len(sentence_records)

    # Predict whether each sentence contains a claim
    sentence_texts = []

    for record in sentence_records:
        sentence_texts.append(record["text"])

    claim_results = detect_claim_batch(
        sentence_texts,
        claim_model,
        BATCH_SIZE
    )

    # Collect sentences predicted to be claims
    claim_texts = []
    claim_positions = []

    for position in range(len(claim_results)):

        is_claim, score = claim_results[position]

        if is_claim:
            claim_texts.append(sentence_texts[position])
            claim_positions.append(position)

            counts["claims"] += 1

    # Classify target type only for predicted claims
    target_results = []

    if claim_texts:

        target_results = detect_target_type_batch(
            claim_texts,
            target_model,
            BATCH_SIZE
        )

    # Store all climate sentences and their predictions
    for position in range(len(sentence_records)):

        record = sentence_records[position]
        paragraph = record["paragraph"]
        sentence = record["text"]

        is_claim, claim_score = claim_results[position]

        target_type = "none"

        # Find the target type for sentences predicted as claims
        if is_claim:

            claim_position = claim_positions.index(position)
            target_type = target_results[claim_position]

        baseline_is_claim = keyword_baseline(sentence)

        claim_document = {
            "cik": paragraph["cik"],
            "year": paragraph["year"],
            "accession_number": paragraph["accession_number"],
            "paragraph_index": paragraph["paragraph_number"],
            "text": sentence,
            "is_climate": True,
            "is_claim": is_claim,
            "claim_score": claim_score,
            "target_type": target_type,
            "baseline_is_claim": baseline_is_claim,
            "model_versions": MODEL_VERSIONS,
            "created_at": datetime.now(timezone.utc).isoformat()
        }

        claims_collection.update_one(
            {
                "accession_number": paragraph["accession_number"],
                "paragraph_index": paragraph["paragraph_number"],
                "text": sentence
            },
            {"$setOnInsert": claim_document},
            upsert=True
        )


def main():

    # Connect to MongoDB
    db = get_db()

    # Select the input and output collections
    paragraphs_collection = db["filing_paragraphs"]
    claims_collection = db["claims"]

    # Create an index to prevent duplicate claim sentences
    claims_collection.create_index(
        [
            ("accession_number", 1),
            ("paragraph_index", 1),
            ("text", 1)
        ],
        unique=True
    )

    # Load the ClimateBERT models
    climate_model, claim_model, target_model = load_models()

    print("CLAIM DETECTION PIPELINE STARTED.")

    print(
        "PARAGRAPHS AVAILABLE:",
        paragraphs_collection.count_documents({})
    )

    # Keep track of processing results
    counts = {
        "processed": 0,
        "climate": 0,
        "sentences": 0,
        "claims": 0,
        "skipped": 0,
        "failed": 0
    }

    # Read at first 32 paragraphs from MongoDB
    #paragraphs = paragraphs_collection.find().limit(32)

    paragraphs = paragraphs_collection.find(
    {
        "text": {
            "$regex": "climate|emission|greenhouse|ghg|carbon|net zero|renewable|co2|decarbon|scope 1|scope 2|scope 3",
            "$options": "i"
        }
    }
)
    paragraph_batch = []

    for paragraph in paragraphs:

        paragraph_batch.append(paragraph)

        # Process a batch when it reaches 32 paragraphs
        if len(paragraph_batch) == BATCH_SIZE:

            try:
                process_paragraph_batch(
                    paragraph_batch,
                    climate_model,
                    claim_model,
                    target_model,
                    claims_collection,
                    counts
                )

            except Exception as error:

                counts["failed"] += len(paragraph_batch)

                print("ERROR PROCESSING BATCH:", error)

            paragraph_batch = []

    # Process any remaining paragraphs
    if paragraph_batch:

        try:
            process_paragraph_batch(
                paragraph_batch,
                climate_model,
                claim_model,
                target_model,
                claims_collection,
                counts
            )

        except Exception as error:

            counts["failed"] += len(paragraph_batch)

            print("ERROR PROCESSING FINAL BATCH:", error)

    # Display the final summary
    print("\n---- CLAIM DETECTION SUMMARY ----")

    print("PARAGRAPHS PROCESSED:", counts["processed"])
    print("CLIMATE PARAGRAPHS:", counts["climate"])
    print("SENTENCES PROCESSED:", counts["sentences"])
    print("CLAIMS FOUND:", counts["claims"])
    print("PARAGRAPHS SKIPPED:", counts["skipped"])
    print("PARAGRAPHS FAILED:", counts["failed"])

    print("-----")
    print("CLAIM DETECTION COMPLETED.")


if __name__ == "__main__":
    main()


