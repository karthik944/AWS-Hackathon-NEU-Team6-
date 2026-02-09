import streamlit as st

# --- CRITICAL: Must be the very first Streamlit command ---
st.set_page_config(layout="wide", page_title="Privacy Agent")

import agent
import privacy
import fitz  # PyMuPDF

# --- SYSTEM WARMUP ---
# Forces the LLM into RAM so the user doesn't wait 30s on the first click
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

# --- SESSION STATE INITIALIZATION ---
DEFAULTS = {
    "privacy_logs": [], 
    "search_logs": [], 
    "api_key": "", 
    "doc_text": "",
    "_last_file": None
}
for k, v in DEFAULTS.items():
    if k not in st.session_state: st.session_state[k] = v

# --- SIDEBAR CONFIGURATION ---
with st.sidebar:
    st.header("⚙️ Agent Controls")
    st.session_state.api_key = st.text_input("Linkup API Key (Optional)", type="password")
    
    st.divider()
    
    # System Health Indicators
    if privacy.nlp_active:
        st.success("🟢 NER Engine: Presidio (Active)")
    else:
        st.warning("🟡 NER Engine: Regex Fallback")
        st.caption("Advanced name detection unavailable.")

    # Live Redaction Log
    with st.expander("🛡️ Redaction Log", expanded=True):
        if not st.session_state.privacy_logs:
            st.caption("No redactions yet.")
        for log in st.session_state.privacy_logs[-3:]:
            st.text(f"📝 Rule: {log['rule']}")
            st.code(f"{log['original']} \n⬇️\n{log['redacted']}")

# --- MAIN UI LAYOUT ---
st.title("🛡️ Secure Desktop Agent")

col1, col2 = st.columns([1, 1])

with col1:
    uploaded_file = st.file_uploader("Upload Invoice (PDF/Text)")

with col2:
    user_text = st.text_area("User Context", height=150, value="Check this invoice from Apex. Is it safe to pay?")

# --- FILE PROCESSING LOGIC ---
if uploaded_file:
    # Only process if it's a new file (persists across reruns)
    if st.session_state.get("_last_file") != uploaded_file.name:
        if uploaded_file.name.endswith(".pdf"):
            pdf = fitz.open(stream=uploaded_file.read(), filetype="pdf")
            st.session_state["doc_text"] = "\n".join([page.get_text() for page in pdf])
        else:
            st.session_state["doc_text"] = uploaded_file.read().decode("utf-8", errors="ignore")
        st.session_state["_last_file"] = uploaded_file.name

# --- EXECUTION LOGIC ---
if st.button("Analyze & Execute", type="primary"):
    
    # Combine Context + Document
    doc_text = st.session_state.get("doc_text", "")
    combined_input = f"{user_text}\n\n[DOCUMENT CONTENT]:\n{doc_text}" if doc_text else user_text
    
    if not combined_input.strip(): 
        st.warning("Please provide text or a document.")
        st.stop()

    # START PROCESSING
    # We use a placeholder for tool selection so variables are available outside the block
    tool = None
    result = None
    
    with st.status("🧠 Processing...", expanded=True) as status:
        
        # 1. Router
        status.write("Routing intent...")
        decision = agent.run_router(combined_input)
        tool = decision.get("tool", "ask_and_assist")
        st.write(f"Selected Tool: **{tool}**")
        
        # 2. Execute Skill (Inside Status)
        if tool == "verify_vendor":
            status.update(label="Verifying Vendor...", state="running")
            result = agent.skill_verify_vendor(combined_input, st.session_state.api_key)
            
            # Log to Sidebar
            st.session_state.privacy_logs.append({
                "rule": "allow_extracted_target", 
                "original": combined_input[:80] + "...", 
                "redacted": result['safe_context'][:80] + "..."
            })
            
        elif tool == "draft_reply":
            status.update(label="Drafting...", state="running")
            result = agent.skill_draft_reply(combined_input)
            
            # Log to Sidebar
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

        # 3. Close Status (Critical for UI nesting)
        status.update(label="Complete!", state="complete", expanded=False)

    # --- DISPLAY RESULTS (Outside Status Container) ---
    
    if tool == "verify_vendor" and result:
        st.subheader(f"Risk Assessment: {result['vendor']}")
        
        # Cost Indicator
        src = result.get('source', 'Unknown')
        if "Live" in src: 
            st.caption(f"💸 Source: {src} (Real Cost)")
        else: 
            st.caption(f"⚡ Source: {src} (Free/Cached)")

        st.info(result['summary'])
        
        # Expanders work fine here because we are outside st.status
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
        
        # Compliance Audit (Sidebar)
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