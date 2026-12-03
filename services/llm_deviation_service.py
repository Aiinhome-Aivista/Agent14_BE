import os
import json
import requests
from dotenv import load_dotenv

load_dotenv()


MISTRAL_API_KEY = os.getenv("MISTRAL_API_KEY")
MISTRAL_MODEL = os.getenv("MISTRAL_MODEL", "mistral-small-latest")


class LLMDeviationService:

    @staticmethod
    def _parse_llm_json(text: str):
        text = (text or "").strip()

        if not text:
            raise Exception("LLM returned empty response.")

        try:
            return json.loads(text)
        except Exception:
            start = text.find("{")
            end = text.rfind("}") + 1

            if start != -1 and end > start:
                return json.loads(text[start:end])

            raise Exception(f"LLM returned invalid JSON: {text}")

    @staticmethod
    def _call_llm(prompt: str):
        if not MISTRAL_API_KEY:
            raise Exception("MISTRAL_API_KEY is not set in the environment.")

        url = "https://api.mistral.ai/v1/chat/completions"
        headers = {
            "Authorization": f"Bearer {MISTRAL_API_KEY}",
            "Content-Type": "application/json",
            "Accept": "application/json"
        }
        
        payload = {
            "model": MISTRAL_MODEL,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.0,
            "response_format": {"type": "json_object"}
        }

        try:
            response = requests.post(url, headers=headers, json=payload, timeout=180)
            response.raise_for_status()
        except requests.exceptions.RequestException as e:
            error_msg = str(e)
            if hasattr(e, 'response') and e.response is not None:
                error_msg += f" Response: {e.response.text}"
            raise Exception(f"Mistral API error: {error_msg}")

        result = response.json()
        choices = result.get("choices", [])
        if not choices:
            raise Exception("Mistral API returned no choices.")
            
        return choices[0].get("message", {}).get("content", "").strip()

    @staticmethod
    def analyze_csv_data(all_csv_json: list):
        """
        LLM-only analysis.
        No Python fallback calculation.
        """

        all_deviations = []
        max_total_deviations = 50
        batch_size = 20

        for file_data in all_csv_json:
            filename = file_data.get("filename")
            rows = file_data.get("rows", [])

            for start in range(0, len(rows), batch_size):
                batch_rows = rows[start:start + batch_size]

                prompt = f"""
You are an industrial production deviation detection AI.

You MUST analyze the CSV rows and return deviation table records.

IMPORTANT:
- Return ONLY valid JSON.
- Do NOT explain.
- Do NOT write markdown.
- Do NOT return text before or after JSON.
- Do NOT return an empty deviations array if rows are provided.
- You must create deviation records from the uploaded CSV data.

CSV filename:
{filename}

CSV rows:
{json.dumps(batch_rows, indent=2, default=str)}

For garment productivity CSV:
- expected_value = targeted_productivity
- actual_value = actual_productivity
- metric = "productivity"
- department = department
- line = "Team-" + team
- event_time = date converted to YYYY-MM-DD 00:00:00
- plant = "Plant-1"
- machine = null
- source = "csv_upload"
- status = "open"
- detection_method = "llm_csv_analysis"

Deviation formula:
deviation_pct = ((actual_value - expected_value) / expected_value) * 100

Severity rule using absolute deviation_pct:
- critical if abs(deviation_pct) >= 20
- high if abs(deviation_pct) >= 10
- medium if abs(deviation_pct) >= 5
- low if abs(deviation_pct) < 5

Return JSON exactly like this:

{{
  "deviations": [
    {{
      "plant": "Plant-1",
      "department": "sewing",
      "machine": null,
      "line": "Team-1",
      "metric": "productivity",
      "expected_value": 0.75,
      "actual_value": 0.60,
      "deviation_pct": -20.0,
      "severity": "critical",
      "confidence_score": 0.95,
      "detection_method": "llm_csv_analysis",
      "description": "Actual productivity is 20.0% lower than targeted productivity.",
      "status": "open",
      "source": "csv_upload",
      "event_time": "2015-03-11 00:00:00"
    }}
  ]
}}

Rules:
1. Analyze every row.
2. Return deviation records for rows where expected_value and actual_value exist.
3. If actual_value is lower than expected_value, description must say lower.
4. If actual_value is higher than expected_value, description must say higher.
5. If expected_value is missing/null/0, skip that row.
6. Return maximum 20 deviation records for this batch.
7. The root JSON key must be "deviations".
"""

                text = LLMDeviationService._call_llm(prompt)
                parsed = LLMDeviationService._parse_llm_json(text)

                if isinstance(parsed, dict):
                    deviations = parsed.get("deviations", [])
                elif isinstance(parsed, list):
                    deviations = parsed
                else:
                    deviations = []

                if not isinstance(deviations, list):
                    raise Exception(f"Invalid LLM JSON structure: {parsed}")

                for item in deviations:
                    if isinstance(item, dict):
                        all_deviations.append(item)

                    if len(all_deviations) >= max_total_deviations:
                        return all_deviations

        if not all_deviations:
            raise Exception(
                "LLM analysis completed but returned 0 deviation records. "
                "Check prompt, CSV column names, or Ollama model response."
            )

        return all_deviations

    @staticmethod
    def analyze_csv_comprehensive(all_csv_json: list):
        """
        Comprehensive LLM analysis.
        Generates global summaries, deviations, entities, and relationships.
        """
        # Phase 1: Global Summaries (using up to the first 50 rows across all files for context)
        sample_rows = []
        for f in all_csv_json:
            sample_rows.extend(f.get("rows", [])[:10])
            if len(sample_rows) >= 50:
                break
                
        summary_prompt = f"""
You are an expert industrial data analyst.
Analyze the provided sample of production CSV data and generate comprehensive summaries.
Return ONLY valid JSON exactly in this format:
{{
  "technical_summary": "A detailed technical summary of the data.",
  "contextual_summary": "Contextual overview of the production environment.",
  "geographical_context": "Any implied or explicit geographical context (or 'Unknown').",
  "production_summary": "High-level summary of the production data.",
  "production_trends": "Analysis of trends visible in the data."
}}

CSV Sample:
{json.dumps(sample_rows[:50], indent=2, default=str)}
"""
        
        try:
            summary_text = LLMDeviationService._call_llm(summary_prompt)
            summaries = LLMDeviationService._parse_llm_json(summary_text)
            if not isinstance(summaries, dict):
                summaries = {}
        except Exception as e:
            print(f"Summary generation failed: {e}")
            summaries = {
                "technical_summary": "Failed to generate.",
                "contextual_summary": "Failed to generate.",
                "geographical_context": "Failed to generate.",
                "production_summary": "Failed to generate.",
                "production_trends": "Failed to generate."
            }

        # Phase 2: Batch Analysis for Deviations, Entities, and Relationships
        all_deviations = []
        all_entities = []
        all_relationships = []
        batch_size = 50

        # Prepare all prompts across all files
        prompts = []
        for file_data in all_csv_json:
            filename = file_data.get("filename")
            rows = file_data.get("rows", [])

            for start in range(0, len(rows), batch_size):
                batch_rows = rows[start:start + batch_size]

                prompt = f"""
You are an industrial production deviation detection AI and Knowledge Graph extractor.

You MUST analyze the CSV rows and extract both deviations and knowledge graph elements.
Return ONLY valid JSON. Do not explain or write markdown.

CSV filename:
{filename}

CSV rows:
{json.dumps(batch_rows, indent=2, default=str)}

Deviation Rules (Garment Productivity):
- expected_value = targeted_productivity
- actual_value = actual_productivity
- metric = "productivity"
- department = department
- line = "Team-" + team
- event_time = date converted to YYYY-MM-DD 00:00:00
- plant = "Plant-1"
- machine = null
- source = "csv_upload"
- status = "open"
- detection_method = "llm_csv_analysis"
- deviation_pct = ((actual_value - expected_value) / expected_value) * 100
- severity: critical (abs>=20), high (abs>=10), medium (abs>=5), low (abs<5)

Knowledge Graph Rules:
- Entities must have "id", "label", "type", and "attributes" (a dictionary of key-value properties).
- Relationships must have "source" (entity id), "target" (entity id), "type", "description".

Return JSON exactly like this:
{{
  "deviations": [
    {{
      "plant": "Plant-1", "department": "sewing", "machine": null, "line": "Team-1",
      "metric": "productivity", "expected_value": 0.75, "actual_value": 0.60,
      "deviation_pct": -20.0, "severity": "critical", "confidence_score": 0.95,
      "detection_method": "llm_csv_analysis", "description": "Actual productivity is 20.0% lower.",
      "status": "open", "source": "csv_upload", "event_time": "2015-03-11 00:00:00"
    }}
  ],
  "entities": [
    {{"id": "plant_1", "label": "Plant 1", "type": "Plant", "attributes": {{"location": "Main"}}}}
  ],
  "relationships": [
    {{"source": "plant_1", "target": "department_sewing", "type": "HAS_DEPARTMENT", "description": "Plant 1 has a sewing department"}}
  ]
}}
"""
                prompts.append(prompt)

        import concurrent.futures

        def process_prompt(p):
            try:
                text = LLMDeviationService._call_llm(p)
                parsed = LLMDeviationService._parse_llm_json(text)
                return parsed
            except Exception as e:
                print(f"Batch analysis failed: {e}")
                return None

        # Execute prompts concurrently to drastically speed up processing
        with concurrent.futures.ThreadPoolExecutor(max_workers=5) as executor:
            results = executor.map(process_prompt, prompts)
            
            for parsed in results:
                if isinstance(parsed, dict):
                    all_deviations.extend(parsed.get("deviations", []))
                    all_entities.extend(parsed.get("entities", []))
                    all_relationships.extend(parsed.get("relationships", []))

        # Deduplicate entities
        unique_entities = {e["id"]: e for e in all_entities if isinstance(e, dict) and "id" in e}.values()

        return {
            "technical_summary": summaries.get("technical_summary", ""),
            "contextual_summary": summaries.get("contextual_summary", ""),
            "geographical_context": summaries.get("geographical_context", ""),
            "production_summary": summaries.get("production_summary", ""),
            "production_trends": summaries.get("production_trends", ""),
            "deviations": all_deviations,
            "entities": list(unique_entities),
            "relationships": all_relationships
        }