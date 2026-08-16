# Construction AI Platform
## Project Handoff Document
Version: 0.1
Date: 2026-07-17
Status: Foundation Completed

---

# Objective

Build a professional AI-powered Construction Engineering Platform capable of understanding structural engineering data from multiple sources and producing engineering outputs automatically.

The platform should become an Engineering Copilot rather than a chatbot.

Primary outputs:

- BBS (Bar Bending Schedule)
- Formwork Quantities
- BOQ
- QA/QC Reports
- Excel Reports
- PDF Reports
- Engineering Analysis
- Revit Automation

---

# Current Progress

## Completed

### Infrastructure

✔ Docker installed

✔ Ollama installed

✔ Open WebUI installed

✔ NVIDIA CUDA detected

GPU:

Quadro RTX 3000
6GB VRAM

Open WebUI Status:

Healthy

Running on:

http://localhost:8080

---

### Revit

Autodesk Revit MCP Server successfully installed.

Location:

C:\Program Files\Autodesk\Revit 2027 MCP Server Read-Tools Technical Preview

Claude Desktop successfully connected to Revit.

Confirmed MCP communication.

Available tools include approximately:

- Launch Revit
- Open Document
- Save
- List Views
- Model Information
- Execute Revit API Code
- Element Queries
- View Export

execute_revit_code works successfully.

---

### Tested

Current model contains:

Structural Framing:

644

Structural Columns:

606

Floors:

92

Walls:

138

Rebar:

0

Area Reinforcement:

0

Fabric Reinforcement:

0

Path Reinforcement:

0

No reinforcement exists inside the currently opened model.

Company code "AED" refers to the engineering company, not Architectural discipline.

---

### Open WebUI

Successfully installed.

Current model:

kimi-k2.7-code:cloud

Docker container healthy.

---

### Ollama

Server working.

GPU acceleration enabled.

Detected models available locally.

---

# Project Vision

The platform must NOT depend on one AI model.

Instead it should orchestrate multiple models.

Architecture:

User

↓

Open WebUI

↓

Construction AI Core

↓

AI Orchestrator

↓

Model Router

↓

Engineering Agents

↓

Engineering Engines

↓

Reports

---

# AI Models

Target Models

GLM 5.2

Kimi 2.7

Claude

Gemini

Qwen

DeepSeek

Ollama Local Models

Future Models

System should dynamically select the best model.

---

# Important Cost Requirement

Owner already has:

Claude Pro

Gemini Pro

Goal:

Avoid paying additional monthly costs whenever possible.

Preferred priority:

1 Local models

2 Existing subscriptions

3 Free APIs

4 Paid APIs only if unavoidable

---

# Main Components

ConstructionAI

docker/

backend/

frontend/

agents/

engines/

connectors/

reports/

datasets/

models/

tests/

docs/

scripts/

---

# Engineering Agents

Structural Engineer

BBS Engineer

Formwork Engineer

QA/QC Engineer

Quantity Surveyor

Drawing Analyst

Revit Engineer

AutoCAD Engineer

ETABS Engineer

SAFE Engineer

Project Manager

---

# Engineering Engines

BBS Engine

Formwork Engine

Drawing Intelligence Engine

PDF Intelligence

DWG Intelligence

Revit Engine

Excel Report Engine

PDF Report Engine

BOQ Engine

QA Engine

---

# Connectors

Revit MCP

AutoCAD Connector

ETABS Connector

SAFE Connector

Excel Connector

PDF Connector

Future IFC Connector

---

# Revit

Use MCP whenever possible.

Do not recreate functionality already provided by MCP.

Use execute_revit_code only when MCP tools are insufficient.

---

# ETABS

Need connector.

Need automatic model extraction.

Need geometry extraction.

Need reinforcement extraction if available.

Need section extraction.

---

# SAFE

Need connector.

Need foundation extraction.

Need punching reports.

Need reinforcement data.

---

# AutoCAD

Need connector.

Need DWG parser.

Need drawing understanding.

---

# PDF Intelligence

The AI must understand drawings like a structural engineer.

Not OCR only.

Needs:

Plans

Sections

Elevations

Schedules

Callouts

Dimensions

Bar Marks

Detail References

General Notes

---

# BBS Engine

Target Inputs

Revit

PDF

DWG

ETABS

SAFE

Target Outputs

Excel

PDF

CSV

BVBS

Steel Weight

Cutting Length

Shape Codes

Bar Marks

Lap Length

Hooks

---

# Formwork Engine

Must calculate:

Beam Forms

Column Forms

Wall Forms

Slab Forms

Props

Timber

Plywood

Formwork Areas

---

# Reports

Excel

PDF

Engineering Summary

QA Report

Drawing Summary

---

# Long Term Goal

A complete AI Construction Platform capable of acting like an experienced structural engineer.

The AI should understand projects rather than merely answering questions.

---

# Planned Architecture

Open WebUI

↓

Construction AI Backend (FastAPI)

↓

AI Orchestrator

↓

Model Router

↓

Engineering Agents

↓

Connectors

↓

Engineering Engines

↓

Reports

---

# Immediate Next Tasks

1.

Create repository structure.

2.

Create Docker Compose.

3.

Build FastAPI backend.

4.

Implement AI Orchestrator.

5.

Implement Model Router.

6.

Connect Open WebUI to backend.

7.

Create Revit Agent.

8.

Integrate Revit MCP.

9.

Create Project Memory.

10.

Start BBS Engine.

---

# Development Principles

Modular

Plugin Based

Model Agnostic

Offline First

Cloud Optional

Engineering Accuracy First

Professional Codebase

Enterprise Ready

---

# Notes for Any AI Continuing This Project

This is NOT a chatbot project.

This is an Engineering Operating System.

Always prioritize engineering correctness over LLM creativity.

Reuse existing MCP capabilities instead of duplicating them.

Design every module to be replaceable.

Avoid vendor lock-in.

The backend is the brain.

Open WebUI is only the user interface.

The final platform should support multiple AI providers simultaneously while minimizing operating costs.

End of handoff.