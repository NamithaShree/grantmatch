"""Deterministic eligibility + vision relevance matching engine."""

from __future__ import annotations

import re
from typing import Any

SECTOR_KEYWORDS: dict[str, tuple[str, ...]] = {
    "AI / DeepTech": ("ai", "artificial intelligence", "machine learning", "ml", "llm", "genai", "deep tech", "deeptech", "computer vision", "nlp", "robotics", "model", "gpu"),
    "AgriTech": ("agri", "agriculture", "farmer", "farming", "crop", "soil", "dairy", "food supply", "rural", "harvest", "irrigation"),
    "HealthTech / BioTech": ("health", "medical", "hospital", "doctor", "patient", "diagnostic", "biotech", "pharma", "clinical", "medtech", "life science", "genome"),
    "SaaS / IT": ("saas", "software", "cloud", "b2b", "platform", "api", "dashboard", "app", "automation", "crm", "erp", "workflow"),
    "CleanTech / Energy": ("clean", "solar", "ev", "electric vehicle", "battery", "carbon", "climate", "renewable", "waste", "water", "sustainability", "green"),
    "EdTech": ("edtech", "education", "student", "learning", "course", "skill", "training", "school", "college", "upskilling"),
    "FinTech": ("fintech", "payment", "lending", "credit", "upi", "banking", "insurance", "wealth", "invoice"),
    "Manufacturing / Hardware": ("hardware", "iot", "device", "sensor", "drone", "manufacturing", "factory", "robotics", "prototype unit", "embedded"),
}

STAGE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Idea": ("idea", "concept", "planning", "exploring", "pre-seed", "researching"),
    "Prototype": ("prototype", "poc", "proof of concept", "lab", "working model"),
    "MVP": ("mvp", "beta", "pilot", "launched", "early users", "first product"),
    "Early Revenue": ("revenue", "paying customers", "sales", "traction", "arr", "mrr"),
    "Growth": ("scale", "scaling", "series", "expansion", "working capital", "enterprise growth"),
}

STAGE_ORDER = ["Idea", "Prototype", "MVP", "Early Revenue", "Growth"]


STATE_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Karnataka": ("karnataka", "bengaluru", "bangalore", "mysuru", "mysore", "hubballi", "mangaluru"),
    "Maharashtra": ("maharashtra", "mumbai", "pune", "nagpur", "nashik", "thane"),
    "Tamil Nadu": ("tamil nadu", "tamilnadu", "chennai", "coimbatore", "madurai", "trichy"),
    "Telangana": ("telangana", "hyderabad", "warangal", "t-hub"),
    "Kerala": ("kerala", "kochi", "cochin", "thiruvananthapuram", "trivandrum", "kozhikode"),
    "Gujarat": ("gujarat", "ahmedabad", "surat", "vadodara", "gandhinagar", "rajkot"),
    "Delhi NCR": ("delhi", "new delhi", "ncr", "noida", "gurugram", "gurgaon"),
    "Rajasthan": ("rajasthan", "jaipur", "udaipur", "jodhpur", "kota"),
    "Uttar Pradesh": ("uttar pradesh", "lucknow", "kanpur", "varanasi", "agra"),
    "Odisha": ("odisha", "orissa", "bhubaneswar", "cuttack", "rourkela"),
    "West Bengal": ("west bengal", "kolkata", "calcutta", "siliguri", "durgapur"),
}


def _tokenize(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def extract_profile_from_vision(vision: str) -> dict[str, str]:
    """Infer startup sector, stage, and state hints from plain-language vision text."""
    lower = vision.lower()

    detected_sector = "SaaS / IT"
    best_hits = 0
    for sector, kws in SECTOR_KEYWORDS.items():
        hits = sum(1 for kw in kws if kw in lower)
        if hits > best_hits:
            best_hits = hits
            detected_sector = sector

    detected_stage = "Prototype"
    for stage, kws in STAGE_KEYWORDS.items():
        if any(kw in lower for kw in kws):
            detected_stage = stage
            break

    detected_state = "All India"
    for state_name, cities in STATE_KEYWORDS.items():
        if any(city in lower for city in cities):
            detected_state = state_name
            break

    return {
        "sector": detected_sector,
        "stage": detected_stage,
        "state": detected_state,
    }


def match_schemes(
    schemes: list[dict[str, Any]],
    vision: str,
    sector: str = "Auto",
    stage: str = "Auto",
    state: str = "Auto",
    dpiit_status: str = "Not Sure",
    support_filter: str = "All",
) -> dict[str, Any]:
    """Evaluate hard eligibility rules and score relevance for each scheme."""
    inferred = extract_profile_from_vision(vision)
    eff_sector = inferred["sector"] if sector in ("", "Auto") else sector
    eff_stage = inferred["stage"] if stage in ("", "Auto") else stage
    eff_state = inferred["state"] if state in ("", "Auto") else state

    vision_tokens = _tokenize(vision)
    results: list[dict[str, Any]] = []

    for sch in schemes:
        if support_filter == "Grants Only" and "grant" not in sch["support_type"].lower():
            continue

        reasons: list[str] = []
        missing: list[str] = []
        followup_questions: list[dict[str, Any]] = []
        hard_fail = False

        # 1. Geography gate
        if sch["state_scope"] != "All India":
            if eff_state == "All India":
                missing.append(f"Confirm registration in {sch['state_scope']} (state-specific scheme).")
                followup_questions.append({
                    "id": "state",
                    "prompt": f"Is your startup registered in {sch['state_scope']}?",
                    "options": [
                        {"label": f"Yes, in {sch['state_scope']}", "field": "state", "value": sch["state_scope"]},
                        {"label": "No, another state", "field": "state", "value": "Other State"},
                    ],
                })
            elif eff_state.lower() != sch["state_scope"].lower():
                hard_fail = True
                missing.append(f"Restricted to startups registered in {sch['state_scope']}.")
            else:
                reasons.append(f"Matches your {sch['state_scope']} location.")

        # 2. Stage gate
        stage_match = eff_stage in sch["stages"]
        if stage_match:
            reasons.append(f"Supports {eff_stage}-stage startups.")
        else:
            # Check if stage is completely out of range vs adjacent
            eff_idx = STAGE_ORDER.index(eff_stage) if eff_stage in STAGE_ORDER else 1
            sch_indices = [STAGE_ORDER.index(s) for s in sch["stages"] if s in STAGE_ORDER]
            min_gap = min((abs(eff_idx - idx) for idx in sch_indices), default=2)
            if min_gap >= 2:
                hard_fail = True
                missing.append(f"Targeted at {', '.join(sch['stages'])} stages (you selected {eff_stage}).")
            else:
                missing.append(f"Typically expects {', '.join(sch['stages'])} stage.")
                followup_questions.append({
                    "id": "stage",
                    "prompt": f"This scheme expects {', '.join(sch['stages'])} stage (currently {eff_stage}). Update stage?",
                    "options": [
                        {"label": f"Set stage: {s}", "field": "stage", "value": s}
                        for s in sch["stages"][:3]
                    ],
                })

        # 3. Sector gate & keyword overlap
        sector_match = ("All" in sch["sectors"]) or (eff_sector in sch["sectors"])
        if sector_match:
            if "All" in sch["sectors"]:
                reasons.append(f"Sector-agnostic (open to {eff_sector}).")
            else:
                reasons.append(f"Specifically targets {eff_sector}.")
        else:
            hard_fail = True
            missing.append(f"Focused on {', '.join(sch['sectors'][:3])}.")

        # 4. DPIIT gate
        if sch["dpiit_required"]:
            if dpiit_status == "Yes":
                reasons.append("Meets mandatory DPIIT recognition requirement.")
            elif dpiit_status == "No":
                missing.append("Requires DPIIT Startup Recognition before applying (unlockable via Startup India).")
                followup_questions.append({
                    "id": "dpiit_status",
                    "prompt": "DPIIT Recognition is required — want to preview eligibility if you register?",
                    "options": [
                        {"label": "Preview with DPIIT = Yes", "field": "dpiit_status", "value": "Yes"},
                    ],
                })
            else:
                missing.append("Confirm whether your entity holds DPIIT Recognition.")
                followup_questions.append({
                    "id": "dpiit_status",
                    "prompt": "Do you have DPIIT Startup India Recognition?",
                    "options": [
                        {"label": "Yes, DPIIT Recognized", "field": "dpiit_status", "value": "Yes"},
                        {"label": "No, not yet", "field": "dpiit_status", "value": "No"},
                    ],
                })

        # 5. Keyword relevance boost from vision text
        scheme_tokens = _tokenize(f"{sch['name']} {sch['summary']} {sch['eligibility_notes']}")
        overlap = len(vision_tokens & scheme_tokens)
        keyword_bonus = min(overlap * 3, 18)

        # Compute deterministic score
        score = 35
        if sector_match:
            score += 25 if "All" not in sch["sectors"] else 16
        if stage_match:
            score += 22
        if sch["state_scope"] == eff_state:
            score += 10
        elif sch["state_scope"] == "All India":
            score += 6
        if not sch["dpiit_required"] or dpiit_status == "Yes":
            score += 6
        score += keyword_bonus
        if hard_fail:
            score = min(score, 32)
        score = max(10, min(98, score))

        # Verdict assignment
        if hard_fail:
            verdict = "Not Eligible"
        elif missing:
            verdict = "More Info Needed"
        else:
            verdict = "Potential Match"

        results.append(
            {
                **sch,
                "verdict": verdict,
                "match_score": score,
                "reasons": reasons,
                "missing_criteria": missing,
                "followup_questions": followup_questions if verdict == "More Info Needed" else [],
            }
        )

    verdict_rank = {"Potential Match": 0, "More Info Needed": 1, "Not Eligible": 2}
    results.sort(key=lambda item: (verdict_rank[item["verdict"]], -item["match_score"], item["name"]))

    return {
        "effective_profile": {
            "sector": eff_sector,
            "stage": eff_stage,
            "state": eff_state,
            "dpiit_status": dpiit_status,
        },
        "inferred_from_vision": inferred,
        "counts": {
            "potential_match": sum(1 for r in results if r["verdict"] == "Potential Match"),
            "more_info_needed": sum(1 for r in results if r["verdict"] == "More Info Needed"),
            "not_eligible": sum(1 for r in results if r["verdict"] == "Not Eligible"),
        },
        "results": results,
    }

