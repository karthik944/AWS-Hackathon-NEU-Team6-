import requests
import streamlit as st
import re

# --- CONFIGURATION ---
# In a real production app, these would be in a DB. 
# For the hackathon, this dictionary acts as our "Emergency Offline Database".
MOCK_CACHE = {
    "apex": [
        {"title": "Apex Logistics - BBB Complaint History", "snippet": "Alert: F-Rating. 14 unresolved complaints regarding lost freight, billing fraud, and non-delivery.", "url": "https://www.bbb.org/us/apex-logistics/complaints"},
        {"title": "Apex Logistics Review - Scam Detector", "snippet": "Avoid. Several reports of holding goods hostage for extra payment. Class action lawsuit pending.", "url": "https://scam-detector.com/validator/apex-logistics"}
    ],
    "acme": [
        {"title": "Acme Corp - Investor Relations", "snippet": "Acme Corp reports 20% growth in Q3. CEO announces new sustainable logistics partnership.", "url": "https://bloomberg.com/acme/financials"}
    ]
}

@st.cache_resource
def load_analyzers():
    """Load Presidio with explicit configuration for speed & reliability."""
    try:
        from presidio_analyzer import AnalyzerEngine
        from presidio_analyzer.nlp_engine import NlpEngineProvider
        from presidio_anonymizer import AnonymizerEngine

        # Use the small, fast model for local desktop agents
        configuration = {
            "nlp_engine_name": "spacy",
            "models": [{"lang_code": "en", "model_name": "en_core_web_sm"}]
        }
        
        provider = NlpEngineProvider(nlp_configuration=configuration)
        nlp_engine = provider.create_engine()
        analyzer = AnalyzerEngine(nlp_engine=nlp_engine)
        anonymizer = AnonymizerEngine()

        # Smoke Test to ensure model loaded correctly
        test_results = analyzer.analyze(text="My name is John", language="en")
        if not any(r.entity_type == "PERSON" for r in test_results):
            print("⚠️ Presidio Loaded but failed Smoke Test.")
            return None, None, False

        print("✅ Presidio NLP Engine Loaded Successfully.")
        return analyzer, anonymizer, True

    except Exception as e:
        print(f"❌ Presidio Load Failed: {e}. Fallback to Regex.")
        return None, None, False

analyzer, anonymizer, nlp_active = load_analyzers()

def regex_redact_fallback(text):
    """Deterministic fallback if NLP model fails."""
    entity_map = {}
    patterns = {
        "EMAIL": r'\b[\w.-]+@[\w.-]+\.\w+\b',
        "PHONE": r'\b(\+\d{1,2}\s?)?\(?\d{3}\)?[\s.-]?\d{3}[\s.-]?\d{4}\b', # Improved Phone Regex
        "SSN": r'\b\d{3}-\d{2}-\d{4}\b'
    }
    
    for label, pattern in patterns.items():
        for i, match in enumerate(re.finditer(pattern, text), 1):
            placeholder = f"<{label}_{i}>"
            if match.group() not in entity_map.values():
                 entity_map[placeholder] = match.group()
                 text = text.replace(match.group(), placeholder)
    return text, entity_map

def redact_for_skill(text, skill_config, extracted_entities=None):
    if extracted_entities is None: extracted_entities = {}
    
    # Path A: NLP Engine (Preferred)
    if nlp_active and analyzer:
        results = analyzer.analyze(text=text, language="en", 
            entities=["PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER", "US_SSN", "CREDIT_CARD", "LOCATION"])
        
        entity_map = {}
        counter = {} 
        redacted_text = text
        
        # Sort reverse to preserve indices during replacement
        for result in sorted(results, key=lambda r: r.start, reverse=True):
            original = text[result.start:result.end]
            etype = result.entity_type
            
            # Whitelist Logic: Allow the "Target Company" to remain visible for research
            target = extracted_entities.get("ORG")
            if skill_config.get("privacy_mode") == "allow_extracted_target" and target and target in original:
                continue

            counter[etype] = counter.get(etype, 0) + 1
            placeholder = f"<{etype}_{counter[etype]}>"
            entity_map[placeholder] = original
            redacted_text = redacted_text[:result.start] + placeholder + redacted_text[result.end:]
            
    # Path B: Regex Fallback
    else:
        redacted_text, entity_map = regex_redact_fallback(text)

    # Strict Mode Override (for "Drafting" skill)
    target = extracted_entities.get("ORG")
    if skill_config.get("privacy_mode") == "strict" and target and target in redacted_text:
        redacted_text = redacted_text.replace(target, "<ORG_TARGET>")
        entity_map["<ORG_TARGET>"] = target
        
    return redacted_text, entity_map

def _normalize(sources, answer=""):
    """Normalizes Linkup API response to our internal format."""
    return [{
        "title": s.get("name", s.get("title", "Source")),
        "snippet": s.get("content", s.get("snippet", answer[:200] if answer else "No summary.")),
        "url": s.get("url", "#")
    } for s in sources]

@st.cache_data(show_spinner=False, ttl=3600)
def search_linkup(query, api_key=None):
    """
    Executes a search. 
    Priority 1: Live Linkup API (if key exists).
    Priority 2: Local Mock Cache (if key missing or API fails).
    """
    # 1. LIVE PATH
    if api_key:
        try:
            response = requests.post(
                "https://api.linkup.so/v1/search",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "q": query, 
                    "depth": "standard", # 'standard' is faster, 'deep' is more thorough
                    "outputType": "sourcedAnswer"
                },
                timeout=10
            )
            response.raise_for_status()
            data = response.json()
            return _normalize(data.get("sources", []), data.get("answer", "")), "Linkup API (Live)"
        except Exception as e:
            print(f"⚠️ Linkup API Failed: {e}. Falling back to local cache.")

    # 2. OFFLINE PATH (Fallback)
    query_lower = query.lower()
    for key in MOCK_CACHE:
        if key in query_lower:
            return MOCK_CACHE[key], "Local Mock (Offline)"
            
    return [], "No Results (Offline)"