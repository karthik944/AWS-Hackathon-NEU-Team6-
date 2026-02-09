import requests
import streamlit as st
import re

# --- MOCK DATA ---
MOCK_CACHE = {
    "apex": [{"title": "Apex Logistics BBB Profile", "snippet": "F-Rating. 14 unresolved complaints regarding lost freight and billing fraud.", "url": "bbb.org/apex"}],
    "acme": [{"title": "Acme Corp Financials", "snippet": "Revenue up 20% in Q3. CEO announces new logistics partnership.", "url": "bloomberg.com/acme"}]
}

@st.cache_resource
def load_analyzers():
    try:
        from presidio_analyzer import AnalyzerEngine
        from presidio_analyzer.nlp_engine import NlpEngineProvider
        from presidio_anonymizer import AnonymizerEngine

        configuration = {
            "nlp_engine_name": "spacy",
            "models": [{"lang_code": "en", "model_name": "en_core_web_sm"}]
        }
        
        provider = NlpEngineProvider(nlp_configuration=configuration)
        nlp_engine = provider.create_engine()
        analyzer = AnalyzerEngine(nlp_engine=nlp_engine)
        anonymizer = AnonymizerEngine()

        # Smoke Test
        test_results = analyzer.analyze(text="John Smith lives in New York", language="en")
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
    entity_map = {}
    patterns = {
        "EMAIL": r'\b[\w.-]+@[\w.-]+\.\w+\b',
        "PHONE": r'\b\d{3}[-.]?\d{3}[-.]?\d{4}\b',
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
    
    if nlp_active and analyzer:
        results = analyzer.analyze(text=text, language="en", 
            entities=["PERSON", "EMAIL_ADDRESS", "PHONE_NUMBER", "US_SSN", "CREDIT_CARD", "LOCATION"])
        
        entity_map = {}
        counter = {} 
        redacted_text = text
        
        for result in sorted(results, key=lambda r: r.start, reverse=True):
            original = text[result.start:result.end]
            etype = result.entity_type
            
            target = extracted_entities.get("ORG")
            if skill_config.get("privacy_mode") == "allow_extracted_target" and target and target in original:
                continue

            counter[etype] = counter.get(etype, 0) + 1
            placeholder = f"<{etype}_{counter[etype]}>"
            entity_map[placeholder] = original
            redacted_text = redacted_text[:result.start] + placeholder + redacted_text[result.end:]
            
    else:
        redacted_text, entity_map = regex_redact_fallback(text)

    target = extracted_entities.get("ORG")
    if skill_config.get("privacy_mode") == "strict" and target and target in redacted_text:
        redacted_text = redacted_text.replace(target, "<ORG_TARGET>")
        entity_map["<ORG_TARGET>"] = target
        
    return redacted_text, entity_map

def _normalize(sources, answer=""):
    return [{
        "title": s.get("name", s.get("title", "Unknown Source")),
        "snippet": s.get("snippet", answer[:200] if answer else "No summary available."),
        "url": s.get("url", "#")
    } for s in sources]

@st.cache_data(show_spinner=False, ttl=3600)
def search_linkup(query, api_key=None):
    if api_key:
        try:
            response = requests.post(
                "https://api.linkup.so/v1/search",
                headers={"Authorization": f"Bearer {api_key}"},
                json={"q": query, "depth": "deep", "outputType": "sourcedAnswer"},
                timeout=8
            )
            response.raise_for_status()
            data = response.json()
            return _normalize(data.get("sources", []), data.get("answer", "")), "Linkup API (Live)"
        except Exception as e:
            print(f"Linkup Error: {e}")

    query_lower = query.lower()
    for key in MOCK_CACHE:
        if key in query_lower:
            return MOCK_CACHE[key], "Local Mock (Offline)"
            
    return [], "No Results"