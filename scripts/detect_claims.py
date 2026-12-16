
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



BATCH_SIZE = 32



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

    if not climate_candidates:
        return

    climate_texts = []

    for paragraph in climate_candidates:
        climate_texts.append(paragraph["text"])

    climate_results = detect_climate_batch(
        climate_texts,
        climate_model,
        BATCH_SIZE
    )
    if len(climate_results) != len(climate_candidates):
        raise ValueError("Climate prediction count does not match candidate paragraph count")
    climate_paragraphs = []

    for paragraph, is_climate in zip(
        climate_candidates,
        climate_results
    ):

        if is_climate:
            climate_paragraphs.append(paragraph)
            counts["climate"] += 1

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

    sentence_texts = []

    for record in sentence_records:
        sentence_texts.append(record["text"])

    claim_results = detect_claim_batch(
        sentence_texts,
        claim_model,
        BATCH_SIZE
    )
    if len(claim_results) != len(sentence_records):
        raise ValueError("Claim prediction count does not match sentence count")

    claim_texts = []
    claim_positions = []

    for position in range(len(claim_results)):

        is_claim, score = claim_results[position]

        if is_claim:
            claim_texts.append(sentence_texts[position])
            claim_positions.append(position)

            counts["predicted_claims"] += 1

    target_results = []

    if claim_texts:

        target_results = detect_target_type_batch(
            claim_texts,
            target_model,
            BATCH_SIZE
        )
    if len(target_results) != len(claim_texts):
        raise ValueError("Target prediction count does not match claim count")

    target_by_position = dict(zip(claim_positions, target_results))
    for position in range(len(sentence_records)):

        record = sentence_records[position]
        paragraph = record["paragraph"]
        sentence = record["text"]

        is_claim, claim_score = claim_results[position]

        target_type = "none"

        if is_claim:
            target_type = target_by_position[position]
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

    db = get_db()

    paragraphs_collection = db["filing_paragraphs"]
    claims_collection = db["claims"]

    claims_collection.create_index(
        [
            ("accession_number", 1),
            ("paragraph_index", 1),
            ("text", 1)
        ],
        unique=True
    )

    climate_model, claim_model, target_model = load_models()

    print("CLAIM DETECTION PIPELINE STARTED.")

    print(
        "PARAGRAPHS AVAILABLE:",
        paragraphs_collection.count_documents({})
    )
    counts = {
        "processed": 0,
        "climate": 0,
        "sentences": 0,
        "predicted_claims": 0,
        "skipped": 0,
        "failed": 0
    }

    search_filter = {
        "text": {
        "$regex": "climate|emission|greenhouse|ghg|carbon|net zero|renewable|co2|decarbon|scope 1|scope 2|scope 3",
        "$options": "i"
        }
    }

    print("STARTING BATCH PROCESSING...")

    last_id = None

    batch_number = 0

    while True:
        current_filter = search_filter.copy()
        if last_id is not None:
            current_filter["_id"] = {"$gt": last_id}

        paragraph_batch = list(
            paragraphs_collection.find(current_filter)
            .sort("_id", 1)
            .limit(BATCH_SIZE)
        )
        if not paragraph_batch:
            break

        batch_number += 1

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
            raise

        last_id = paragraph_batch[-1]["_id"]

        if batch_number % 100 == 0:

            print(
                "BATCHES PROCESSED:", batch_number,
                "| PARAGRAPHS PROCESSED:", counts["processed"],
                "| PREDICTED CLAIMS FOUND:", counts["predicted_claims"]
            )
    print("\n---- CLAIM DETECTION SUMMARY ----")

    print("PARAGRAPHS PROCESSED:", counts["processed"])
    print("CLIMATE PARAGRAPHS:", counts["climate"])
    print("SENTENCES PROCESSED:", counts["sentences"])
    print("PREDICTED CLAIMS FOUND:", counts["predicted_claims"])
    print("PARAGRAPHS SKIPPED:", counts["skipped"])
    print("PARAGRAPHS FAILED:", counts["failed"])

    print("-----")
    print("CLAIM DETECTION COMPLETED.")

if __name__ == "__main__":
    main()


