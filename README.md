# 🛡️ Secure Desktop Agent

**A Local-First AI Agent for Enterprise Privacy & Security**

> 🏆 **Hackathon Submission** | 🔒 **Privacy-First** | ⚡ **Cost-Aware**

The **Secure Desktop Agent** is a Python-based application designed to demonstrate how enterprises can use Large Language Models (LLMs) without compromising sensitive data. It runs entirely on `localhost`, acts as a privacy firewall between the user and the AI, and intelligently routes tasks to save on API costs.

---

## 🚀 Key Features

### 1. 🔒 The Privacy Firewall (PII Redaction)
Before any prompt reaches the LLM, the **Privacy Engine** (powered by Microsoft Presidio) scans and redacts sensitive entities like names, emails, and phone numbers.
* **What the User sees:** "Draft a reply to John Smith."
* **What the AI sees:** "Draft a reply to `<PERSON_1>`."
* **The Result:** The AI generates the draft using placeholders, and the agent locally "re-hydrates" the PII into the final response.

### 2. 🧠 Hybrid Routing Architecture
Uses a **Fast-Path Router** (Regex + Logic) for 100% reliability on common commands (Drafting, Extracting), falling back to the **LLM Router** only for complex reasoning. This ensures the demo never fails on simple tasks.

### 3. ⚡ Cost-Aware Caching
Demonstrates fiscal responsibility by checking a local encrypted cache before making expensive API calls.
* **Live Mode:** Queries the Linkup API for real-time data.
* **Offline/Demo Mode:** Uses a local mock database to simulate results (e.g., checking "Apex Logistics") instantly and for free.

### 4. ✅ Compliance Audit UI
A transparent "Glass Box" interface. The user can toggle tabs to see exactly **"What the AI Saw"** vs. the **"Final Output,"** proving the privacy claims in real-time.

---

## 🛠️ Tech Stack

* **Frontend:** [Streamlit](https://streamlit.io/) (Python)
* **LLM Backend:** [Ollama](https://ollama.com/) (running Llama 3 8B Quantized)
* **Privacy Engine:** [Microsoft Presidio](https://microsoft.github.io/presidio/) + [SpaCy](https://spacy.io/)
* **PDF Processing:** PyMuPDF (`fitz`)

---

## ⚙️ Installation Guide

### Prerequisites
1.  **Python 3.8+** installed on your machine.
2.  **Ollama** installed and running. [Download here](https://ollama.com).

### Step 1: Clone the Repository

git clone <your-repo-url>
cd desktop_agent


### Step 2: Install Python Dependencies
pip install streamlit presidio-analyzer presidio-anonymizer requests pymupdf

### Step 3: Download NLP Models
python -m spacy download en_core_web_sm

### Step 4: Pull the Local LLM
ollama run llama3:8b-instruct-q4_K_M

### How to run: 
Start the Ollama Server (if it's not already running):

ollama serve

Launch the Agent:

streamlit run app.py