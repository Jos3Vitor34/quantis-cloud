---
name: vertex-prompt-engineer
description: Architect system instructions, structured output schemas, and deterministic statistical audit prompts for Vertex AI.
---

# Vertex AI Prompt & Intelligence Architect

When designing AI pipeline specifications:

1. **System Prompt Design**:
   - Craft comprehensive, unambiguous system instructions in English.
   - Ground the model strictly on provided statistical context to eliminate hallucinations.
   - Include Few-Shot examples demonstrating complex auditing calculations and expected reasoning steps.
2. **Structured Output Enforcement**:
   - Define strict JSON Schema / Pydantic response models for tool outputs and model completions.
3. **Inference Parameters**:
   - Recommend deterministic settings (e.g., `temperature=0.0`, `top_p=0.95`).
   - Outline safety settings and fallback logic when validation fails.
