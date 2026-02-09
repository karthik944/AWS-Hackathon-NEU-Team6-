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

# Change the default timeout from 45 to 180
def llm_generate(prompt, system="You are a helpful assistant.", timeout=180):
    try:
        resp = requests.post(OLLAMA_URL, 
            json={
                "model": MODEL, 
                "prompt": prompt, 
                "system": system, 
                "stream": False, 
                "options": {
                    "num_ctx": 4096  # Llama 3 context window
                }
            }, 
            timeout=timeout) # This uses the new 180s limit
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
    Semantic Router: Uses LLM reasoning to determine intent.
    Prioritizes verbs (actions) over nouns (context).
    """
    
    # 1. Define the Tools clearly
    tool_desc = """
    - verify_vendor: User wants to check legitimacy, fraud risk, or credit rating of a company. 
      (Keywords: check, verify, safe, scam, legit, risk)
    - draft_reply: User wants to WRITE, COMPOSE, or DRAFT a communication (email, letter, response).
      (Keywords: draft, write, reply, respond, compose, send)
    - extract_info: User wants structured data (dates, money) extracted from text.
      (Keywords: extract, find deadlines, budget, amount, table of data)
    - ask_and_assist: General chat, summaries, explanations, or requests that don't fit the above.
      (Keywords: summarize, analyze, explain, what is this, chat)
    """
    
    # 2. Few-Shot Prompting (Explicitly teaching "Analyze" = "Chat")
    examples = """
    EXAMPLES:
    User: "Check if Apex is a scam." -> {"tool": "verify_vendor"}
    User: "Draft a reply to Apex." -> {"tool": "draft_reply"}
    User: "Extract the deadlines from this file." -> {"tool": "extract_info"}
    
    User: "Analyze this file." -> {"tool": "ask_and_assist"} 
    (Reason: "Analyze" without specific targets usually means "Summarize/Explain", which is a general task.)
    
    User: "Summarize this PDF." -> {"tool": "ask_and_assist"}
    User: "What is this document about?" -> {"tool": "ask_and_assist"}
    """
    
    # 3. The Actual Prompt
    prompt = f"""
    SYSTEM: You are an intent classification agent.
    
    AVAILABLE TOOLS:
    {tool_desc}
    
    {examples}
    
    CURRENT REQUEST: "{text[:500]}"
    
    INSTRUCTION:
    1. Identify the PRIMARY ACTION.
    2. If the user asks to "Analyze" or "Summarize" a document without asking for specific fields (money/dates), use 'ask_and_assist'.
    3. Return JSON ONLY: {{"tool": "..."}}
    """
    
    # 4. Execute
    resp = llm_generate(prompt, system="Output JSON only.")
    decision = extract_json_robust(resp)
    
    tool = decision.get("tool", "").strip()
    if tool not in SKILLS and tool != "ask_and_assist":
        return {"tool": "ask_and_assist"}
    return {"tool": tool}
# --- SKILLS ---

def skill_verify_vendor(text, api_key):
    # 1. Extract Target
    example = '{"ORG": "Company Name"}'
    ext_resp = llm_generate(f"Extract the main Vendor/Company name from this text. Return ONLY JSON matching: {example}\n\nText: {text[:3500]}", system="JSON only.")
    entities = extract_json_robust(ext_resp)
    
    # 2. Privacy Check
    context_slice = text[:1500]
    safe_text, mapping = privacy.redact_for_skill(context_slice, SKILLS['verify_vendor'], entities)
    
    target = entities.get('ORG', 'Unknown Vendor')
    
    # 3. Search (Linkup or Mock)
    # Note: We add keywords to ensure high relevance in search results
    query = f"{target} reviews scam lawsuit bankruptcy complaints"
    results, source = privacy.search_linkup(query, api_key)
    
    # 4. Summarize
    if results:
        snippets = "\n".join([r['snippet'] for r in results[:3]])
        summary = llm_generate(f"Research Data: {snippets}\n\nUser Context: {safe_text}\n\nTask: Assess financial/fraud risk for {target}. Be concise.", system="Risk Analyst.")
    else:
        summary = f"No public risk data found for {target}."

    return {
        "vendor": target, "safe_context": safe_text, "redacted_query": query,
        "results": results, "source": source, "summary": summary, "mapping": mapping
    }

def skill_draft_reply(text):
    safe_text, mapping = privacy.redact_for_skill(text, SKILLS['draft_reply'])
    draft = llm_generate(f"Draft a professional reply to: {safe_text}")
    
    restored_draft = draft
    for tag, original in mapping.items():
        restored_draft = restored_draft.replace(tag, original)
        # Robust Re-hydration
        alt_tag_1 = tag.replace("<", "[").replace(">", "]")
        alt_tag_2 = tag.replace("<", "(").replace(">", ")")
        restored_draft = restored_draft.replace(alt_tag_1, original).replace(alt_tag_2, original)

    return {"draft": restored_draft, "redacted_draft": draft, "mapping": mapping, "safe_context": safe_text}

def skill_extract_info(text):
    # Improved Prompting: Separates Schema from Instructions to prevent Hallucination
    prompt = f"""
    ANALYSIS TASK:
    Extract key structured data from the provided text.
    
    TARGET FIELDS:
    - "deadlines": Specific dates (YYYY-MM-DD) associated with due dates or schedules.
    - "amounts": Monetary values (e.g., $500, €150).
    
    CRITICAL RULES:
    1. Return VALID JSON ONLY.
    2. If no data is found for a field, return an EMPTY LIST [].
    3. DO NOT hallucinate data.
    4. DO NOT return example values.
    
    TEXT CONTENT:
    {text[:4000]}
    
    OUTPUT FORMAT:
    {{
        "deadlines": [],
        "amounts": []
    }}
    """
    
    resp = llm_generate(prompt, system="You are a strict Data Extraction API. Output JSON only.")
    return extract_json_robust(resp)

def evaluate_draft(original, draft):
    example = '{"checks": [{"requirement": "Polite tone", "status": "pass"}], "score": 100}'
    prompt = f"ORIGINAL: {original[:500]}\nDRAFT: {draft}\nOutput JSON matching this format: {example}"
    resp = llm_generate(prompt, system="Compliance Auditor. JSON only.")
    return extract_json_robust(resp)