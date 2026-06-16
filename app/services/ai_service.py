import json
import logging
import time
from typing import Dict, Any, List
import groq
from groq import Groq
from app.config import settings

logger = logging.getLogger(__name__)

class AIService:
    def __init__(self):
        self.api_key = settings.GROQ_API_KEY
        self.default_model = settings.GROQ_DEFAULT_MODEL
        self.fallback_model = settings.GROQ_FALLBACK_MODEL
        
        # Initialize client if key is set (we fallback to mocked responses if key is placeholder or invalid for tests)
        self.client = None
        if self.api_key and not self.api_key.startswith("your-"):
            try:
                self.client = Groq(api_key=self.api_key)
            except Exception as e:
                logger.error(f"Failed to initialize Groq client: {e}")

    def _fetch_search_context(self, procedure_name: str) -> str:
        """
        Queries DuckDuckGo search to extract raw text snippets for evidence-based context.
        """
        import urllib.parse
        import re
        import httpx

        query = f"{procedure_name} clinical indications risks complications"
        url = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        try:
            with httpx.Client(headers=headers, timeout=5.0) as client:
                resp = client.get(url)
                if resp.status_code == 200:
                    html = resp.text
                    snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', html, re.DOTALL)
                    cleaned_snippets = []
                    for s in snippets:
                        s_clean = re.sub(r'<[^>]+>', '', s).strip()
                        if s_clean:
                            cleaned_snippets.append(s_clean)
                    if cleaned_snippets:
                        return "\n- ".join(cleaned_snippets[:6]) # use top 6 snippets
        except Exception as e:
            logger.error(f"Failed to fetch search context for {procedure_name}: {e}")
        return ""

    def generate_clinical_data(self, procedure_name: str) -> Dict[str, Any]:
        """
        Generates clinical data (indications & risks) for a procedure name using Groq API.
        """
        # Fetch web search context
        search_context = self._fetch_search_context(procedure_name)
        
        prompt = f"""
You are an expert clinical coding and medical terminology system.
Analyze the following medical procedure: "{procedure_name}"

Below is raw search engine results context retrieved from clinical literature and medical guidelines for this procedure:
---
{search_context if search_context else "No search results context available."}
---

Using the search results context above to identify accurate, evidence-based clinical terms, and combining it with your medical knowledge:
Generate AT LEAST 5 detailed, high-quality, procedure-specific indications and AT LEAST 5 detailed, high-quality, procedure-specific risks:
1. Indications: Focus on specific clinical diagnoses, symptoms, pathophysiological states, injury details, and therapeutic objectives (e.g., "Thermal burn injury", "Partial thickness burn", "Prevention of wound contamination"). You MUST NOT output generic placeholders such as "Clinical indication of [procedure]" or "Indication for [procedure]". All indications must be scientifically precise medical conditions, diagnoses, or symptoms. For each, assign a realistic confidence score between 0.0 and 1.0.
2. Risks: Focus on specific medical outcomes, complications, or side effects related to this procedure. You MUST include logical, common-sense clinical risks (for example, for removals, excisions, destructions, or ablations of lesions, tumors, or warts, you must include "Recurrence of wart/lesion" or "Incomplete removal" as a key risk. For general interventions, make sure standard risks like localized bleeding, infection, and scarring are evaluated and included).
   For each risk, provide:
   - name: The canonical medical name of the risk.
   - incidence_rate: A realistic evidence-based estimate formatted preferrably as "1 in X" (e.g., "1 in 100") or standard classifications: "Very Common (>1 in 10)", "Common (1 in 10–1 in 100)", "Uncommon (1 in 100–1 in 1,000)", "Rare (1 in 1,000–1 in 10,000)", "Very Rare (<1 in 10,000)".
   - severity: Select exactly one of: "Negligible", "Mild", "Moderate", "Severe", "Catastrophic".
   - confidence_score: Assign a confidence score between 0.0 and 1.0.

Your response MUST be a single, valid JSON object matching this structure EXACTLY:
{{
  "procedure_name": "{procedure_name}",
  "indications": [
    {{
      "name": "Indication Name",
      "confidence_score": 0.95
    }}
  ],
  "risks": [
    {{
      "name": "Risk Name",
      "incidence_rate": "1 in 100",
      "severity": "Moderate",
      "confidence_score": 0.88
    }}
  ]
}}

Ensure all names are clinically precise and derived where possible from the provided search context. Do not return any other text, markdown formatting (other than the JSON itself), or explanation. Return ONLY the valid JSON object.
"""
        # Fallback to mock responses if client is not configured
        if not self.client:
            logger.warning("Groq client not initialized. Using mock generation logic.")
            return self._mock_generation(procedure_name)

        models_to_try = [self.default_model, self.fallback_model]
        last_exception = None

        for model in models_to_try:
            max_retries = 3
            for attempt in range(max_retries):
                try:
                    response = self.client.chat.completions.create(
                        messages=[
                            {
                                "role": "system",
                                "content": "You are a clinical database utility that only outputs valid JSON."
                            },
                            {
                                "role": "user",
                                "content": prompt
                            }
                        ],
                        model=model,
                        response_format={"type": "json_object"},
                        temperature=0.1
                    )
                    raw_content = response.choices[0].message.content
                    data = json.loads(raw_content)
                    
                    # Basic validation
                    if "procedure_name" in data and "indications" in data and "risks" in data:
                        return data
                    
                    logger.warning(f"Groq model {model} returned invalid structure: {raw_content}")
                    break # Break retry loop to try next model or fallback if format is broken
                except groq.RateLimitError as re:
                    wait_time = 2 ** (attempt + 1)
                    logger.warning(f"Groq API rate limit reached on model {model} (attempt {attempt + 1}/{max_retries}). Waiting {wait_time}s... Error: {re}")
                    if attempt < max_retries - 1:
                        time.sleep(wait_time)
                        continue
                    else:
                        logger.warning(f"All retries exhausted for model {model} due to rate limits. Proceeding to next model.")
                        last_exception = re
                        break
                except Exception as e:
                    err_msg = str(e).lower()
                    if "rate limit" in err_msg or "rate_limit" in err_msg or "429" in err_msg:
                        wait_time = 2 ** (attempt + 1)
                        logger.warning(f"Rate limit detected in generic exception on model {model} (attempt {attempt + 1}/{max_retries}). Waiting {wait_time}s... Error: {e}")
                        if attempt < max_retries - 1:
                            time.sleep(wait_time)
                            continue
                        else:
                            logger.warning(f"All retries exhausted for model {model} due to rate limits. Proceeding to next model.")
                            last_exception = e
                            break
                    logger.error(f"Error calling Groq model {model}: {e}")
                    last_exception = e
                    break # Try next model if it's a non-rate-limit error

        # If LLM calls fail, return online search fallback, then fallback to mock if that fails too
        logger.warning(f"All LLM calls failed or were rate limited. Last exception: {last_exception}. Attempting online search data extraction.")
        try:
            return self._search_clinical_data_online(procedure_name)
        except Exception as se:
            logger.error(f"Search fallback failed: {se}")
        return self._mock_generation(procedure_name)

    def _generate_scientific_indication_fallback(self, procedure_name: str) -> str:
        """
        Generates a scientifically phrased medical indication based on procedure name keywords.
        """
        proc_lower = procedure_name.lower()
        if "removal" in proc_lower or "excision" in proc_lower or "resection" in proc_lower or "ectomy" in proc_lower:
            return "Excision of pathological tissue or lesion"
        if "biopsy" in proc_lower:
            return "Histopathological diagnostic evaluation of suspected lesion"
        if "drainage" in proc_lower or "incision" in proc_lower:
            return "Evacuation of localized purulent accumulation or fluid collection"
        if "injection" in proc_lower or "therapy" in proc_lower:
            return "Targeted therapeutic drug administration for localized condition"
        if "repair" in proc_lower or "plasty" in proc_lower:
            return "Surgical reconstruction of compromised anatomical structure"
        
        # Generic scientific default
        return "Therapeutic correction of diagnosed clinical pathology"

    def _search_clinical_data_online(self, procedure_name: str) -> Dict[str, Any]:
        """
        Queries DuckDuckGo search to extract indications and complications dynamically.
        """
        import urllib.parse
        import re
        import httpx

        query = f"{procedure_name} indications complications risks"
        url = f"https://html.duckduckgo.com/html/?q={urllib.parse.quote(query)}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        
        indications = []
        risks = []
        
        try:
            with httpx.Client(headers=headers, timeout=5.0) as client:
                resp = client.get(url)
                if resp.status_code == 200:
                    html = resp.text
                    snippets = re.findall(r'class="result__snippet"[^>]*>(.*?)</a>', html, re.DOTALL)
                    text_corpus = " ".join(snippets).lower()
                    text_corpus = re.sub(r'<[^>]+>', '', text_corpus)
                    
                    # Common risk mappings
                    common_risks = {
                        "bleeding": ("Bleeding", "Common (1 in 10–1 in 100)", "Mild"),
                        "infection": ("Infection", "Common (1 in 10–1 in 100)", "Moderate"),
                        "pain": ("Pain", "Very Common (>1 in 10)", "Mild"),
                        "scarring": ("Scarring", "Common (1 in 10–1 in 100)", "Mild"),
                        "nerve damage": ("Nerve Damage", "Rare (1 in 1,000–1 in 10,000)", "Severe"),
                        "perforation": ("Bowel Perforation", "Rare (1 in 1,000–1 in 10,000)", "Severe"),
                        "allergic": ("Allergic Reaction", "Uncommon (1 in 100–1 in 1,000)", "Moderate"),
                        "swelling": ("Swelling", "Very Common (>1 in 10)", "Mild"),
                        "hematoma": ("Hematoma", "Uncommon (1 in 100–1 in 1,000)", "Mild"),
                    }
                    
                    for key, (name, rate, sev) in common_risks.items():
                        if key in text_corpus:
                            risks.append({
                                "name": name,
                                "incidence_rate": rate,
                                "severity": sev,
                                "confidence_score": 0.75
                            })
                            
                    # Common indication mappings
                    common_inds = {
                        "diagnosis": "Diagnostic evaluation",
                        "pain": "Chronic pain management",
                        "suspected": "Biopsy of suspected lesion",
                        "fracture": "Bone fracture stabilization",
                        "obstruction": "Relief of anatomical obstruction",
                        "bleeding": "Hemostasis control",
                        "cancer": "Neoplasm staging",
                        "screening": "Routine preventive screening",
                    }
                    
                    for key, name in common_inds.items():
                        if key in text_corpus:
                            indications.append({
                                "name": name,
                                "confidence_score": 0.80
                            })
        except Exception as e:
            logger.error(f"DuckDuckGo search fetch failed: {e}")
            
        # Fallback to local mocks if search returned empty
        if not indications:
            indications.append({"name": self._generate_scientific_indication_fallback(procedure_name), "confidence_score": 0.70})
        if not risks:
            risks.append({"name": "Post-procedure pain", "incidence_rate": "Very Common (>1 in 10)", "severity": "Mild", "confidence_score": 0.80})
            risks.append({"name": "Infection", "incidence_rate": "Common (1 in 10–1 in 100)", "severity": "Moderate", "confidence_score": 0.75})
            
        return {
            "procedure_name": procedure_name,
            "indications": indications,
            "risks": risks
        }


    def _mock_generation(self, procedure_name: str) -> Dict[str, Any]:
        """
        Generates sensible mock clinical data for local/offline testing or fallback.
        """
        proc_lower = procedure_name.lower()
        
        # Simple rule-based mock for testing
        if "burn" in proc_lower:
            return {
                "procedure_name": procedure_name,
                "indications": [
                    {"name": "Burn Injury", "confidence_score": 0.98},
                    {"name": "Thermal Burn", "confidence_score": 0.90}
                ],
                "risks": [
                    {"name": "Infection", "incidence_rate": "1 in 100", "severity": "Moderate", "confidence_score": 0.95},
                    {"name": "Scarring", "incidence_rate": "1 in 10", "severity": "Mild", "confidence_score": 0.85}
                ]
            }
        elif "wound" in proc_lower:
            return {
                "procedure_name": procedure_name,
                "indications": [
                    {"name": "Wound Care", "confidence_score": 0.97},
                    {"name": "Skin Laceration", "confidence_score": 0.92}
                ],
                "risks": [
                    {"name": "Infection", "incidence_rate": "1 in 50", "severity": "Moderate", "confidence_score": 0.95},
                    {"name": "Pain", "incidence_rate": "Very Common (>1 in 10)", "severity": "Mild", "confidence_score": 0.90}
                ]
            }
        elif "abscess" in proc_lower or "incision" in proc_lower:
            return {
                "procedure_name": procedure_name,
                "indications": [
                    {"name": "Skin Abscess", "confidence_score": 0.99},
                    {"name": "Cutaneous Abscess", "confidence_score": 0.95}
                ],
                "risks": [
                    {"name": "Bleeding", "incidence_rate": "1 in 100", "severity": "Mild", "confidence_score": 0.88},
                    {"name": "Infection", "incidence_rate": "1 in 200", "severity": "Moderate", "confidence_score": 0.90},
                    {"name": "Pain", "incidence_rate": "Very Common (>1 in 10)", "severity": "Mild", "confidence_score": 0.92}
                ]
            }
        
        # Generic fallback with dynamic keyword checks
        if "cardio" in proc_lower or "ecg" in proc_lower or "heart" in proc_lower or "angiogram" in proc_lower:
            return {
                "procedure_name": procedure_name,
                "indications": [
                    {"name": "Arrhythmia Detection", "confidence_score": 0.95},
                    {"name": "Coronary Artery Disease suspicion", "confidence_score": 0.90}
                ],
                "risks": [
                    {"name": "Cardiac Arrhythmia", "incidence_rate": "1 in 1000", "severity": "Severe", "confidence_score": 0.88},
                    {"name": "Hematoma at access site", "incidence_rate": "1 in 100", "severity": "Mild", "confidence_score": 0.90},
                    {"name": "Contrast induced Nephropathy", "incidence_rate": "1 in 500", "severity": "Moderate", "confidence_score": 0.80}
                ]
            }
        elif "biopsy" in proc_lower or "excision" in proc_lower:
            return {
                "procedure_name": procedure_name,
                "indications": [
                    {"name": "Neoplasm suspicion", "confidence_score": 0.97},
                    {"name": "Histopathological examination", "confidence_score": 0.95}
                ],
                "risks": [
                    {"name": "Localized Bleeding", "incidence_rate": "1 in 50", "severity": "Mild", "confidence_score": 0.92},
                    {"name": "Infection at biopsy site", "incidence_rate": "1 in 200", "severity": "Moderate", "confidence_score": 0.88},
                    {"name": "Local soreness", "incidence_rate": "Very Common (>1 in 10)", "severity": "Mild", "confidence_score": 0.95}
                ]
            }
        elif "colonoscopy" in proc_lower or "endoscopy" in proc_lower:
            return {
                "procedure_name": procedure_name,
                "indications": [
                    {"name": "Gastrointestinal Bleeding", "confidence_score": 0.96},
                    {"name": "Colorectal Cancer Screening", "confidence_score": 0.98}
                ],
                "risks": [
                    {"name": "Gastrointestinal Perforation", "incidence_rate": "1 in 1000", "severity": "Severe", "confidence_score": 0.94},
                    {"name": "Post-polypectomy Bleeding", "incidence_rate": "1 in 200", "severity": "Moderate", "confidence_score": 0.90},
                    {"name": "Sedation-related complications", "incidence_rate": "1 in 500", "severity": "Moderate", "confidence_score": 0.85}
                ]
            }
        
        # Generic fallback
        return {
            "procedure_name": procedure_name,
            "indications": [
                {"name": self._generate_scientific_indication_fallback(procedure_name), "confidence_score": 0.85},
                {"name": f"Clinical symptoms indicating need for {procedure_name.lower()}", "confidence_score": 0.80},
                {"name": "Evaluation of pathological tissue or underlying condition", "confidence_score": 0.75},
                {"name": "Prevention of secondary complications of suspected pathology", "confidence_score": 0.75},
                {"name": "Therapeutic correction of localized anatomical deficit", "confidence_score": 0.70}
            ],
            "risks": [
                {"name": f"Pain following {procedure_name.lower()}", "incidence_rate": "Very Common (>1 in 10)", "severity": "Mild", "confidence_score": 0.90},
                {"name": f"Minor bleeding or hematoma from {procedure_name.lower()}", "incidence_rate": "Common (1 in 10–1 in 100)", "severity": "Mild", "confidence_score": 0.85},
                {"name": "Localized infection requiring antibiotics", "incidence_rate": "Uncommon (1 in 100–1 in 1,000)", "severity": "Moderate", "confidence_score": 0.80},
                {"name": "Adverse reaction to localized anesthetic or materials", "incidence_rate": "Rare (1 in 1,000–1 in 10,000)", "severity": "Moderate", "confidence_score": 0.75},
                {"name": "Incomplete resolution of symptoms requiring secondary review", "incidence_rate": "Uncommon (1 in 100–1 in 1,000)", "severity": "Mild", "confidence_score": 0.75}
            ]
        }

ai_service = AIService()
