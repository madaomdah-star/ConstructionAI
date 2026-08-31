---
name: notebooklm
description: Use this skill when working with NotebookLM-style research workflows, source-grounded analysis, document synthesis, citations, and evidence-based summaries.
---

# NotebookLM Skill

## Purpose

Use this skill for source-grounded research and document analysis workflows.

The goal is to ensure that answers and generated artifacts are based on the supplied source material rather than unsupported assumptions.

## Core Rules

1. Prefer provided source documents over assumptions.
2. Preserve factual accuracy and distinguish facts from inference.
3. Identify the source supporting important claims.
4. Do not invent citations, quotations, page numbers, or source content.
5. When sources disagree, explicitly identify the disagreement.
6. Separate:
   - Direct evidence
   - Derived conclusions
   - Recommendations
   - Unknown or missing information
7. For large document collections, organize the material before producing conclusions.
8. Maintain traceability between conclusions and source material.

## Workflow

### 1. Inspect Sources

Identify all available source files and determine:

- File type
- Document title
- Relevant sections
- Metadata when available
- Whether the document is complete or partially available

### 2. Extract Evidence

Retrieve the relevant portions of the source material.

Prioritize:

- Requirements
- Specifications
- Standards
- Drawings
- Tables
- Definitions
- Constraints
- Exceptions
- References

### 3. Analyze

Build conclusions only from the available evidence.

For each important conclusion, determine:

- What source supports it
- Whether it is explicit or inferred
- Whether additional information is required

### 4. Synthesize

Produce a structured result appropriate to the task.

Recommended structure:

- Executive summary
- Key findings
- Evidence
- Conflicts or uncertainties
- Recommendations
- Required follow-up information

### 5. Validate

Before finalizing:

- Check claims against the source
- Remove unsupported assertions
- Check terminology
- Check numerical values
- Check units
- Check references
- Preserve important caveats

## ConstructionAI Integration

For ConstructionAI, this skill is especially useful for:

- Engineering references
- Structural design codes
- Formwork documentation
- Shop drawings
- IFC-related documentation
- IFT documents
- BOQ documentation
- Project specifications
- Technical reports
- PDF analysis
- Drawing analysis
- Engineering standards
- AI-generated technical reports

When engineering decisions are involved, source-grounded evidence must take precedence over model assumptions.

## Output Discipline

Never fabricate:

- Code clauses
- Engineering requirements
- Dimensions
- Loads
- Material properties
- Drawing information
- Project specifications
- Citations
- References

If the source does not contain the required information, explicitly state that the information is unavailable.

## Relationship With Other Skills

This skill may work alongside:

- structural-drawing-analyzer
- review-agent
- testsprite verification
- OpenAI documentation skills
- image-generation workflows
- ConstructionAI orchestration agents

The skill should complement these workflows rather than override project-specific instructions in `AGENTS.md`.

## Priority

Follow instructions in this order:

1. System instructions
2. Project `AGENTS.md`
3. Task-specific instructions
4. This skill
5. General best practices

## Completion Criteria

A NotebookLM-style research task is complete when:

- Relevant sources have been identified.
- Evidence has been extracted.
- Conclusions are traceable to evidence.
- Unsupported assumptions have been removed.
- Conflicts and uncertainties are clearly reported.
- The final result is structured and actionable.
