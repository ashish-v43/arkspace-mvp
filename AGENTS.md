# ArkSpace — Project Instructions

## 1. Project Identity

Project: ArkSpace

Academic title: AI Enterprise System using Multi-Agents and RAG.

Product direction: AI-powered Enterprise Compliance Operations Workspace using Retrieval-Augmented Generation (RAG) for B2B software and IT organizations.

Primary demonstration domain: ISO/IEC 27001:2022.

This repository is an independent implementation. Do not assume that the previous college project or its architecture is the source code for this implementation.

## 2. Primary Objective

Build a reliable final-year academic demonstration of an evidence-centered compliance workspace. Preserve the working upload-to-answer workflow while expanding the product one module at a time.

The existing core workflow is:

1. User uploads a text-based PDF compliance document.
2. Backend validates the PDF, extracts page text, and stores document metadata.
3. Extracted content is split into chunks, embedded, and indexed.
4. User asks a question about indexed evidence.
5. System retrieves relevant evidence and generates an answer grounded in it.
6. Answer displays the source document and page-level citations.
7. System abstains when sufficient evidence is unavailable.

The priority is a reliable, understandable end-to-end demonstration, not a large feature set.

## 3. Current Implementation

The repository currently uses:

- React, TypeScript, Vite, and Tailwind CSS for the frontend.
- FastAPI and Python for the backend.
- SQLite and SQLAlchemy for document metadata persistence.
- pypdf for PDF extraction.
- FastEmbed for embeddings.
- Qdrant for vector storage and semantic retrieval.
- Groq with `openai/gpt-oss-20b` for grounded answer generation.

The implemented product screens and capabilities include a dashboard, AI assistant, and Evidence Repository with PDF upload, document metadata, metadata editing, re-indexing, and deletion. Answers include page-level citations and abstain when retrieved evidence is insufficient.

Inspect the current code and configuration before relying on this summary; implementation details can change. Keep demonstration data clearly identified, and do not present mock dashboard metrics or sample records as live system data.

## 4. Development Philosophy

Follow these priorities:

- Functionality over feature quantity.
- Simplicity over unnecessary abstraction.
- Working integration over disconnected mockups.
- Minimum dependencies and infrastructure that meet the need.
- Reuse existing useful code.
- Avoid repeated or unnecessary AI work.
- Keep implementation understandable to a student developer.
- Preserve all working functionality when extending the product.

Extend the existing modular monolith and implement one module at a time. Do not overengineer or attempt to build a production enterprise platform.

## 5. Product Modules and Scope

The expanded development direction is to include:

1. Evidence Management.
2. ISO 27001 Compliance Assessment.
3. Evidence-to-control mapping.
4. Findings and Remediation Management.
5. AI Document Summarization.
6. Evidence-based Compliance Gap Analysis.
7. Dashboard and Reporting.

Treat these as staged modules, not a request to build them all at once. Start each task by identifying the relevant module and the smallest complete, demonstrable increment. Reuse existing evidence, persistence, retrieval, and UI patterns where sensible.

Do not introduce LangChain, LangGraph, microservices, complex multi-agent orchestration, or other major architectural changes without explicit approval. The academic project title does not authorize complex agent orchestration by itself.

## 6. Architecture and Data Guidelines

Use a simple modular monolith. Maintain reasonable separation between:

- API routes.
- Business logic and data access.
- Document processing.
- AI and retrieval logic.
- Frontend pages and shared components.

Avoid excessive layers, interfaces, factories, and abstractions. Keep frontend and backend responsibilities separate. Treat vector data as derived from source documents and keep it consistent when source records are re-indexed or deleted.

SQLite is the current local persistence implementation. PostgreSQL is a suitable deployment target and may be adopted when needed, with safe, backward-compatible migrations. Do not assume that changing the database is required for every feature. Preserve existing uploaded documents and database records during schema changes; never drop or recreate user data as a shortcut.

Qdrant is the vector store. Local Qdrant persistence is suitable for local development but must not be assumed durable on ephemeral hosting. Use a durable Qdrant Cloud or equivalent deployment for hosted demonstrations.

## 7. AI, RAG, and Compliance Requirements

AI functionality must:

- Ground answers, summaries, assessments, control mappings, and gap analysis in retrieved or otherwise identified evidence.
- Display source references, including page citations when available.
- Avoid unsupported claims and abstain or clearly mark uncertainty when evidence is insufficient.
- Clearly distinguish generated analysis from source content.
- Subject generated assessments and remediation suggestions to human review.

Never automatically claim that an organization is ISO certified or compliant. A generated assessment or gap analysis is decision support, not certification or an audit conclusion.

Do not use scripted responses and label them as real AI functionality. Do not claim RAG is implemented for a workflow until its relevant evidence ingestion, embedding, retrieval, and grounded generation work together. Keep the existing single-provider integration reasonably isolated; do not add another LLM provider without a clear need and approval.

## 8. Security and Data Handling

Even though this is an academic project:

- Validate uploaded file types and sizes.
- Keep API keys and secrets exclusively in backend environment variables; never expose them in frontend code, client bundles, or logs.
- Avoid trusting workspace identifiers supplied by the browser as authorization.
- Restrict document retrieval to the permitted demonstration workspace and do not expose uploaded content to unauthorized users.
- Treat compliance evidence and uploaded documents as confidential.
- Do not commit secrets, private documents, or credentials.

A controlled demonstration workspace is acceptable. Do not represent it as production-grade multi-tenancy or security certification.

## 9. Coding Rules

- Use TypeScript types appropriately and Python type hints where practical.
- Write readable, maintainable code and reuse existing components when sensible.
- Avoid unnecessary dependencies, duplicated functionality, and configuration complexity.
- Provide clear error messages and do not hardcode secrets.
- Do not create unnecessary placeholder features.
- Keep mock data clearly labelled and separate from real backend data.
- Do not replace working code without a reason.
- Keep deployment-specific configuration explicit and environment-driven.

## 10. Codex Working Rules

Before making substantial changes:

1. Inspect the relevant existing files.
2. Understand their current purpose and how the workflow is connected.
3. Identify the smallest reasonable implementation.
4. Modify only the files required for the task.

After implementation:

1. Summarize changes and identify new or modified files.
2. Report commands and tests actually executed.
3. Mention known limitations.
4. Do not claim success without verification.

Avoid repeatedly scanning the entire repository when a task concerns only one module. Do not install dependencies, restructure major directories, delete useful files, or change Git remotes without a clear need. Preserve all existing workflows and check their impact after changes. Do not push to GitHub, change branches or remotes, or deploy without explicit approval.

## 11. Deployment Objective

Prepare for a free-tier hosted demonstration using suitable services such as Vercel for the frontend, Render for the FastAPI backend, PostgreSQL for relational persistence, persistent object storage for uploaded PDFs, and Qdrant Cloud for vectors. Choose services based on current free-tier availability and constraints when deployment work begins.

Do not assume local SQLite files, `backend/uploads` PDF storage, or local Qdrant persistence will survive ephemeral hosting or work reliably across separate instances. Use durable managed storage or explicitly configured persistent volumes for state that must survive restarts. Keep secrets in backend deployment environment variables and configure CORS for the deployed frontend origin.

Deployment preparation may be done incrementally, but do not deploy or publish without explicit approval. Keep local development usable while adding deployment support.

## 12. Testing and Definition of Done

After changing a module, test the affected behavior and relevant existing workflows. For changes touching ingestion, retrieval, persistence, or the assistant, verify the complete upload-to-cited-answer flow where practical, including insufficient-evidence abstention. For UI or metadata changes, verify the affected screens and preserve upload, edit, re-index, and delete behavior.

The core demonstration remains successful when:

- The frontend and backend start successfully.
- A sample compliance PDF can be uploaded and its text extracted and indexed.
- A user can ask a question and receive an answer grounded in retrieved evidence.
- The answer has a verifiable document and page citation.
- Unsupported questions produce an appropriate abstention.
- Existing evidence metadata and document management operations continue to work.
- The end-to-end workflow can be demonstrated reliably.

New modules should have their own clear, verifiable acceptance criteria and should not weaken the core workflow.

## 13. Final Instruction

ArkSpace is a broader final-year project, while this repository should remain a focused academic demonstration. Build the smallest reliable extension that supports the agreed module and preserves the working product. Do not confuse a prototype or AI-generated assessment with a production enterprise platform, external audit, or ISO certification. Avoid unnecessary complexity and protect existing project data.
