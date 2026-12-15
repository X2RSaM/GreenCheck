
import re
from transformers import pipeline

# Keywords used to identify paragraphs that may discuss climate topics
CLIMATE_KEYWORDS = [
    "climate",
    "emission",
    "greenhouse",
    "ghg",
    "carbon",
    "net zero",
    "renewable",
    "co2",
    "decarbon",
    "scope 1",
    "scope 2",
    "scope 3"
]


# Keywords used for the simple climate-claim baseline
BASELINE_KEYWORDS = [
    "net zero",
    "carbon neutral",
    "reduce emissions",
    "reduction in emissions",
    "emissions reduction",
    "lower emissions",
    "reduced greenhouse gas emissions",
    "reduce greenhouse gas emissions",
    "reduce carbon emissions",
    "sustainable",
    "greenhouse gas reduction",
    "renewable energy"
]

# ClimateBERT model names
CLIMATE_MODEL = "climatebert/distilroberta-base-climate-detector"

CLAIM_MODEL = "climatebert/environmental-claims"

TARGET_MODEL = "climatebert/netzero-reduction"

TARGET_TOKENIZER = "climatebert/distilroberta-base-climate-f"

def contains_climate_keyword(text):
    
    #Check whether a paragraph contains a climate-related keyword.
    

    text = text.lower()

    for keyword in CLIMATE_KEYWORDS:

        if keyword in text:
            return True

    return False


def split_into_sentences(paragraph):
    
    #Split a paragraph into individual sentences.
    

    paragraph = paragraph.strip()

    if not paragraph:
        return []

    sentences = re.split(r"(?<=[.!?])\s+", paragraph)

    cleaned_sentences = []

    for sentence in sentences:

        sentence = sentence.strip()

        if sentence:
            cleaned_sentences.append(sentence)

    return cleaned_sentences


def keyword_baseline(text):
    
    #Identify possible climate claims using simple keywords.

    #Returns True if a claim-related keyword is found.
    

    text = text.lower()

    for keyword in BASELINE_KEYWORDS:

        if keyword in text:
            return True

    return False


def load_models():

    #Load the three ClimateBERT models using CPU.
    

    print("LOADING CLIMATE DETECTION MODEL...")

    climate_model = pipeline(
        "text-classification",
        model=CLIMATE_MODEL,
        device=-1
    )

    print("LOADING ENVIRONMENTAL CLAIM MODEL...")

    claim_model = pipeline(
        "text-classification",
        model=CLAIM_MODEL,
        device=-1
    )

    print("LOADING NET ZERO AND REDUCTION MODEL...")

    target_model = pipeline(
        "text-classification",
        model=TARGET_MODEL,
        tokenizer=TARGET_TOKENIZER,
        device=-1
    )
    print("ALL MODELS LOADED SUCCESSFULLY.")
    
    return climate_model, claim_model, target_model
    

def detect_climate(text, climate_model):
    
    #Check whether a paragraph is climate-related.
    

    result = climate_model(
        text,
        truncation=True,
        max_length=512
    )

    label = result[0]["label"].lower()

    if label in ["yes", "climate"]:
        return True

    return False


def detect_claim(text, claim_model):
    
    #Predict whether a sentence contains an environmental claim.
    #Return the prediction and confidence score.
    

    result = claim_model(
        text,
        truncation=True,
        max_length=512
    )

    label = result[0]["label"].lower()
    score = result[0]["score"]

    is_claim = label in ["claim", "yes"]

    return is_claim, score


def detect_target_type(text, target_model):
    
    #Classify a sentence as net-zero, reduction, or none.
    

    result = target_model(
        text,
        truncation=True,
        max_length=512
    )

    label = result[0]["label"].lower()

    if "net" in label:
        return "net_zero"

    if "reduction" in label:
        return "reduction"

    return "none"


def detect_climate_batch(texts, climate_model, batch_size=32):
    
    #Check which paragraphs are climate-related.

    #Takes a list of paragraphs and returns a list of True/False results.
    

    results = climate_model(
        texts,
        batch_size=batch_size,
        truncation=True,
        max_length=512
    )

    climate_results = []

    for result in results:

        label = result["label"].lower()

        if label in ["yes", "climate"]:
            climate_results.append(True)
        else:
            climate_results.append(False)

    return climate_results


def detect_claim_batch(texts, claim_model, batch_size=32):
    
    #Predict whether each sentence contains an environmental claim.

    #eturns the prediction and confidence score for each sentence.
    

    results = claim_model(
        texts,
        batch_size=batch_size,
        truncation=True,
        max_length=512
    )

    claim_results = []

    for result in results:

        label = result["label"].lower()
        score = result["score"]

        is_claim = label in ["claim", "yes"]

        claim_results.append((is_claim, score))

    return claim_results


def detect_target_type_batch(texts, target_model, batch_size=32):
    
    #Classify each sentence as net-zero, reduction, or none.
    
    results = target_model(
        texts,
        batch_size=batch_size,
        truncation=True,
        max_length=512
    )

    target_results = []

    for result in results:

        label = result["label"].lower()

        if "net" in label:
            target_results.append("net_zero")

        elif "reduction" in label:
            target_results.append("reduction")

        else:
            target_results.append("none")

    return target_results

    