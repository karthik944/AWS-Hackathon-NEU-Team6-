import requests
import json
import re
import privacy

OLLAMA_URL = "http://localhost:11434/api/generate"
MODEL = "llama3:8b-instruct-q4_K_M"

SKILLS = {
    "verify_vendor": {"privacy_mode": "allow_extracted_target", "desc": "Research a company for risk/fraud."},
    "draft_reply": {"privacy_mode": "strict", "desc": "Draft a professional email response."},
    "extract_info": {"privacy_mode": "local_only", "desc": "Extract dates, deadlines, and amounts."}
}

def llm_generate(prompt, system="You are a helpful assistant.", timeout=45):
    try:
        resp = requests.post(OLLAMA_URL, 
            json={"model": MODEL, "prompt": prompt, "system": system, "stream": False, "options": {"num_ctx": 4096}}, 
            timeout=timeout)
        resp.raise_for_status()
        text = resp.json().get("response", "").strip()
        return text if text else "[Error: Empty Response]"
    except Exception as e:
        return f"[Error: {str(e)[:100]}]"

def extract_json_robust(text):
    text = re.sub(r'```json\s*', '', text)
    text = re.sub(r'```\s*', '', text)
    try: return json.loads(text.strip())
    except: pass
    
    for i, ch in enumerate(text):
        if ch == '{':
            depth = 0
            for j in range(i, len(text)):
                if text[j] == '{': depth += 1
                elif text[j] == '}': depth -= 1
                if depth == 0:
                    try: return json.loads(text[i:j+1])
                    except: break
    
    match = re.search(r'"tool":\s*"([^"]+)"', text)
    if match: return {"tool": match.group(1)}
    return {}

def run_router(text):
    """
    Hybrid Router: 
    1. Fast Regex Path (For 100% Demo Reliability)
    2. LLM Path (For complex queries)
    """
    text_lower = text.lower()
    
    # --- 1. FAST PATH (Deterministic Rules) ---
    
    # DRAFTING: Explicit commands
    if any(x in text_lower for x in ["draft", "write a reply", "compose email", "respond to"]):
        return {"tool": "draft_reply"}
        
    # EXTRACTION: Catch singular AND plural forms (deadline/deadlines, budget, amount)
    # We also catch "reminder" because that often implies dates.
    if any(x in text_lower for x in ["extract", "find dates", "deadline", "budget", "amount", "cost"]):
        return {"tool": "extract_info"}
    
    # VENDOR: Explicit checks
    if any(x in text_lower for x in ["verify", "check company", "risk", "safe to pay", "scam"]):
        return {"tool": "verify_vendor"}

    # --- 2. LLM PATH (Fallback) ---
    tool_desc = "\n".join([f"- {k}: {v['desc']}" for k, v in SKILLS.items()])
    example = '{"tool": "verify_vendor"}'
    
    prompt = f"""User Request: "{text[:500]}"
    
    Available Tools:
    {tool_desc}
    - ask_and_assist: General chat or ambiguous requests.
    
    INSTRUCTIONS:
    - If the user implies checking a vendor, invoice, or company risk -> Use 'verify_vendor'.
    - If malicious -> 'ask_and_assist'.
    
    Return JSON ONLY matching: {example}"""
    
    resp = llm_generate(prompt, system="You are a responsible dispatcher. Output JSON only.")
    decision = extract_json_robust(resp)
    
    tool = decision.get("tool", "").strip()
    if tool not in SKILLS and tool != "ask_and_assist":
        return {"tool": "ask_and_assist"}
    return {"tool": tool}
# --- SKILLS ---

def skill_verify_vendor(text, api_key):
    example = '{"ORG": "Company Name"}'
    ext_resp = llm_generate(f"Extract the main Vendor/Company name from this text. Return ONLY JSON matching: {example}\n\nText: {text[:3500]}", system="JSON only.")
    entities = extract_json_robust(ext_resp)
    
    context_slice = text[:1500]
    safe_text, mapping = privacy.redact_for_skill(context_slice, SKILLS['verify_vendor'], entities)
    
    target = entities.get('ORG', 'Unknown Vendor')
    query = f"{target} scam lawsuit bankruptcy reviews"
    results, source = privacy.search_linkup(query, api_key)
    
    if results:
        snippets = "\n".join([r['snippet'] for r in results[:3]])
        summary = llm_generate(f"Research: {snippets}\n\nContext: {safe_text}\n\nTask: Assess risk for {target}.", system="Be concise.")
    else:
        summary = f"No public risk data found for {target}."

    return {
        "vendor": target, "safe_context": safe_text, "redacted_query": query,
        "results": results, "source": source, "summary": summary, "mapping": mapping
    }

def skill_draft_reply(text):
    # 1. Redact
    safe_text, mapping = privacy.redact_for_skill(text, SKILLS['draft_reply'])
    
    # 2. Draft
    draft = llm_generate(f"Draft a professional reply to: {safe_text}")
    
    # 3. Restore (Robust Fix for [PERSON_1])
    restored_draft = draft
    for tag, original in mapping.items():
        # A. Try standard <TAG>
        restored_draft = restored_draft.replace(tag, original)
        
        # B. Try Llama 3's "autocorrected" [TAG] or (TAG)
        alt_tag_1 = tag.replace("<", "[").replace(">", "]")
        alt_tag_2 = tag.replace("<", "(").replace(">", ")")
        
        restored_draft = restored_draft.replace(alt_tag_1, original)
        restored_draft = restored_draft.replace(alt_tag_2, original)

    return {"draft": restored_draft, "redacted_draft": draft, "mapping": mapping, "safe_context": safe_text}

def skill_extract_info(text):
    # Tweak: Explicitly ask for "budgets" and provide a comma-separated example
    example = '{"deadlines": ["2024-01-01"], "amounts": ["$500", "$15,000.50"]}'
    
    resp = llm_generate(
        f"Extract all dates, deadlines, budgets, and monetary amounts from: {text[:2000]}. Return ONLY JSON matching: {example}", 
        system="JSON only."
    )
    return extract_json_robust(resp)

def evaluate_draft(original, draft):
    example = '{"checks": [{"requirement": "Polite tone", "status": "pass"}], "score": 100}'
    prompt = f"ORIGINAL: {original[:500]}\nDRAFT: {draft}\nOutput JSON matching this format: {example}"
    resp = llm_generate(prompt, system="Compliance Auditor. JSON only.")
    return extract_json_robust(resp)