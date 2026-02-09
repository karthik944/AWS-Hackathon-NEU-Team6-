import streamlit as st

# --- CRITICAL: Must be the very first Streamlit command ---
st.set_page_config(layout="wide", page_title="Privacy Agent")

import agent
import privacy
import fitz  # PyMuPDF

# --- SYSTEM WARMUP ---
@st.cache_resource
def _warmup():
    try:
        agent.llm_generate("Say OK", timeout=120) 
        return True
    except:
        return False

if _warmup():
    st.sidebar.success("🟢 System Ready")
else:
    st.sidebar.error("🔴 LLM Offline")

# --- SESSION STATE ---
DEFAULTS = {
    "privacy_logs": [], 
    "search_logs": [], 
    "doc_text": "",
    "_last_file": None
}
for k, v in DEFAULTS.items():
    if k not in st.session_state: st.session_state[k] = v

# --- SIDEBAR & SECRETS ---
with st.sidebar:
    st.header("⚙️ Agent Controls")
    
    # 1. Try to get key from Secrets (Best Practice), else empty
    default_key = st.secrets.get("LINKUP_API_KEY", "")
    
    # 2. Allow user override in UI
    st.session_state.api_key = st.text_input(
        "Linkup API Key", 
        value=default_key, 
        type="password",
        help="Leave empty to use Local Offline Cache."
    )
    
    st.divider()
    
    if privacy.nlp_active:
        st.success("🟢 NER Engine: Presidio (Active)")
    else:
        st.warning("🟡 NER Engine: Regex Fallback")

    with st.expander("🛡️ Redaction Log", expanded=True):
        if not st.session_state.privacy_logs:
            st.caption("No redactions yet.")
        for log in st.session_state.privacy_logs[-3:]:
            st.text(f"📝 Rule: {log['rule']}")
            st.code(f"{log['original']} \n⬇️\n{log['redacted']}")

# --- MAIN UI ---
st.title("🛡️ Secure Desktop Agent")

col1, col2 = st.columns([1, 1])

with col1:
    uploaded_file = st.file_uploader("Upload Invoice (PDF/Text)")

with col2:
    user_text = st.text_area("User Context", height=150, placeholder="e.g., 'Check if this vendor is safe' or 'Draft a reply...'")

# --- FILE HANDLING LOGIC (FIXED) ---
if uploaded_file:
    # Force read every time to catch content changes (e.g. AWS vs Cyberdyne)
    if uploaded_file.name.endswith(".pdf"):
        pdf = fitz.open(stream=uploaded_file.read(), filetype="pdf")
        st.session_state["doc_text"] = "\n".join([page.get_text() for page in pdf])
    else:
        st.session_state["doc_text"] = uploaded_file.read().decode("utf-8", errors="ignore")
else:
    # If user removes file, WIPE the context from memory
    st.session_state["doc_text"] = "" 
    st.session_state["_last_file"] = None


# --- EXECUTION LOGIC ---
if st.button("Analyze & Execute", type="primary"):
    
    doc_text = st.session_state.get("doc_text", "")
    
    # SAFETY TRUNCATION: Limit document to ~25k chars to prevent timeouts/overflows
    if len(doc_text) > 25000:
        doc_text = doc_text[:25000] + "\n\n[...Document Truncated for Speed...]"
    
    # Only append document text if it actually exists
    combined_input = f"{user_text}\n\n[DOCUMENT CONTENT]:\n{doc_text}" if doc_text else user_text
    
    # ... rest of the code remains the same ...
    
    if not combined_input.strip(): 
        st.warning("Please provide text or a document.")
        st.stop()

    tool = None
    result = None
    
    with st.status("🧠 Processing...", expanded=True) as status:
        
        status.write("Routing intent...")
        decision = agent.run_router(combined_input)
        tool = decision.get("tool", "ask_and_assist")
        st.write(f"Selected Tool: **{tool}**")
        
        if tool == "verify_vendor":
            status.update(label="Verifying Vendor...", state="running")
            # PASS THE KEY HERE
            result = agent.skill_verify_vendor(combined_input, st.session_state.api_key)
            
            st.session_state.privacy_logs.append({
                "rule": "allow_extracted_target", 
                "original": combined_input[:80] + "...", 
                "redacted": result['safe_context'][:80] + "..."
            })
            
        elif tool == "draft_reply":
            status.update(label="Drafting...", state="running")
            result = agent.skill_draft_reply(combined_input)
            
            st.session_state.privacy_logs.append({
                "rule": "strict (redact all)", 
                "original": combined_input[:80] + "...", 
                "redacted": result['safe_context'][:80] + "..."
            })
            
        elif tool == "extract_info":
            status.update(label="Extracting...", state="running")
            result = agent.skill_extract_info(combined_input)
            
        else:
            status.update(label="Responding...", state="running")
            result = agent.llm_generate(combined_input)

        status.update(label="Complete!", state="complete", expanded=False)

    # --- RENDER RESULTS ---
    
    if tool == "verify_vendor" and result:
        st.subheader(f"Risk Assessment: {result['vendor']}")
        
        src = result.get('source', 'Unknown')
        if "Live" in src: 
            st.caption(f"💸 Source: {src} (Real-Time Web Data)")
        else: 
            st.caption(f"⚡ Source: {src} (Zero-Cost Local Cache)")

        st.info(result['summary'])
        
        for source in result['results']:
            with st.expander(source['title']):
                st.write(source['snippet'])
                st.caption(source['url'])

    elif tool == "draft_reply" and result:
        tab1, tab2 = st.tabs(["📧 Final Draft", "🔒 What the AI Saw"])
        
        with tab1:
            st.write(result['draft'])
            st.caption("📋 Copy the draft below:")
            st.code(result['draft'], language="text")
            
        with tab2:
            st.code(result['redacted_draft'])
        
        with st.sidebar.expander("✅ Compliance Audit", expanded=True):
            with st.spinner("Auditing..."):
                audit = agent.evaluate_draft(result['safe_context'], result['redacted_draft'])
                for check in audit.get("checks", []):
                    icon = "🟢" if check['status'] == "pass" else "🔴"
                    st.write(f"{icon} {check['requirement']}")

    elif tool == "extract_info" and result:
        if result.get("deadlines"):
            st.subheader("📅 Deadlines")
            for d in result['deadlines']: st.write(f"- {d}")
        
        if result.get("amounts"):
            st.subheader("💰 Amounts")
            for a in result['amounts']: st.write(f"- {a}")
            
        if not result.get("deadlines") and not result.get("amounts"):
            st.warning("No specific dates or amounts found.")

    elif tool == "ask_and_assist" and result:
        st.write(result)