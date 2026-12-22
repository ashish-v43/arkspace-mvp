# ArkSpace – AI-Powered Enterprise Compliance Operations Workspace

ArkSpace is an AI-powered enterprise compliance workspace designed to help organizations manage compliance evidence, assess security controls, identify compliance gaps, track remediation activities, and generate compliance reports from a centralized platform.

The system integrates Retrieval-Augmented Generation (RAG) to provide context-aware answers and AI-assisted compliance analysis grounded in uploaded organizational documents.

The project uses **ISO/IEC 27001:2022** as its initial compliance assessment domain.

---

## 1. Project Overview

Organizations often manage compliance documentation, security policies, audit evidence, control assessments, and remediation activities across disconnected systems. This makes it difficult to identify missing evidence, evaluate control effectiveness, and maintain a clear view of compliance status.

ArkSpace addresses this problem through a centralized workspace that combines document management, structured compliance assessment, AI-powered evidence retrieval, gap analysis, and reporting.

### Key Objectives

- Centralize compliance-related documents and evidence.
- Support structured security control assessments.
- Retrieve relevant information from uploaded documents using RAG.
- Identify potential compliance gaps and missing evidence.
- Track findings and remediation progress.
- Generate consolidated compliance reports.

---

## 2. Core Modules

### 1. Dashboard
Provides an overview of the compliance workspace, including assessment progress, evidence statistics, findings, and compliance indicators.

### 2. Evidence Repository
Provides centralized document management with PDF uploads, metadata, indexing status, document retrieval, and deletion.

### 3. AI Assistant
Uses Retrieval-Augmented Generation to answer questions based on uploaded documents, with supporting page-level citations and evidence-grounded responses.

### 4. Compliance Assessment
Supports assessment of selected ISO/IEC 27001:2022 Annex A controls using evidence, assessment status, rationale, and reviewer notes.

### 5. Findings & Remediation
Manages identified compliance findings, severity, ownership, status, linked evidence, and remediation progress.

### 6. AI Compliance Gap Analysis
Analyzes selected compliance controls and their linked evidence to identify potential gaps, missing documentation, and areas requiring further review.

### 7. Reports & PDF Export
Generates consolidated compliance reports containing assessment results, evidence coverage, findings, recommendations, and an AI-assisted executive summary.

---

## 3. System Architecture

ArkSpace follows a frontend-backend architecture with separate cloud services for relational data, document storage, vector retrieval, and AI inference.

```text
                 User
                   |
                   v
          React + TypeScript
              (Vercel)
                   |
                   v
             FastAPI Backend
               (Render)
                   |
       +-----------+-----------+
       |           |           |
       v           v           v
   Supabase      Supabase     Groq API
   PostgreSQL    Storage      LLM
       |
       v
   pgvector
   (Document Embeddings)

       FastEmbed
       (Embedding Generation)
```

### RAG Workflow

1. The user uploads a PDF document.
2. The backend extracts text from the PDF.
3. The extracted content is divided into smaller chunks.
4. FastEmbed generates vector embeddings.
5. Document chunks and embeddings are stored in Supabase pgvector.
6. A user submits a question through the AI Assistant.
7. The question is converted into an embedding.
8. Relevant document chunks are retrieved using vector similarity.
9. Retrieved evidence is supplied to the Groq language model.
10. The generated response includes supporting document and page references where available.

The system is designed to avoid unsupported answers when sufficient evidence cannot be retrieved.

---

## 4. Technology Stack

| Component | Technology |
|---|---|
| Frontend | React, TypeScript |
| Build Tool | Vite |
| Styling | Tailwind CSS |
| Backend | Python, FastAPI |
| ORM | SQLAlchemy |
| Local Database | SQLite |
| Cloud Database | Supabase PostgreSQL |
| Vector Database | Supabase pgvector |
| Document Storage | Supabase Storage |
| PDF Processing | pypdf |
| Embedding Model | FastEmbed – all-MiniLM-L6-v2 |
| Large Language Model | Groq API |
| Containerization | Docker |
| Frontend Hosting | Vercel |
| Backend Hosting | Render |

---

## 5. Project Structure

```text
arkspace-mvp/
│
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   ├── models/
│   │   ├── routes/
│   │   ├── services/
│   │   ├── schemas/
│   │   └── ...
│   │
│   ├── tests/
│   ├── Dockerfile
│   └── requirements.txt
│
├── frontend/
│   ├── src/
│   │   ├── components/
│   │   ├── pages/
│   │   ├── services/
│   │   └── ...
│   │
│   ├── public/
│   ├── package.json
│   └── vite.config.ts
│
├── docker-compose.yml
├── .gitignore
├── .dockerignore
└── README.md
```

---

## 6. Local Installation and Setup

### Prerequisites

- Python 3.11 or compatible project-supported version
- Node.js and npm
- Git
- Docker Desktop (optional)
- Groq API key for AI functionality

### Step 1: Clone the Repository

```bash
git clone <YOUR_PRIVATE_GITHUB_REPOSITORY_URL>
cd arkspace-mvp
```

### Step 2: Backend Setup

```bash
cd backend

python -m venv .venv
```

Activate the virtual environment.

Windows PowerShell:

```powershell
.venv\Scripts\Activate.ps1
```

Install dependencies:

```bash
pip install -r requirements.txt
```

Configure the backend environment variables using the appropriate local environment template.

Example:

```env
GROQ_API_KEY=your_groq_api_key
GROQ_MODEL=openai/gpt-oss-20b
```

Start the backend:

```bash
uvicorn app.main:app --reload
```

Backend API:

```text
http://localhost:8000
```

API documentation:

```text
http://localhost:8000/docs
```

### Step 3: Frontend Setup

Open another terminal:

```bash
cd frontend
npm install
npm run dev
```

The frontend will be available at:

```text
http://localhost:5173
```

### Step 4: Run Tests

Backend:

```bash
cd backend
pytest
```

Frontend:

```bash
cd frontend
npm test
```

Build the frontend:

```bash
npm run build
```

---

## 7. Cloud Deployment

ArkSpace uses the following deployment architecture:

| Service | Platform |
|---|---|
| Frontend | Vercel |
| Backend API | Render |
| PostgreSQL | Supabase |
| Vector Search | Supabase pgvector |
| PDF Storage | Supabase Storage |
| AI Inference | Groq |

The frontend communicates with the FastAPI backend through its deployed API URL.

The backend connects to Supabase for persistent database, vector, and document storage operations.

Sensitive environment variables and API keys must remain on the backend and must never be exposed through frontend environment variables.

---

## 8. Security and Data Handling

- Backend API configuration is maintained through environment variables.
- Supabase database tables use Row Level Security configuration.
- Document storage uses a private Supabase Storage bucket.
- Cloud deployment uses a read-only application mode for the public demonstration.
- Uploaded documents are processed and indexed for evidence retrieval.
- AI responses are grounded in retrieved document content.
- Source references are provided to support generated answers.
- Unsupported questions are handled through evidence-based abstention.

---

## 9. Compliance Framework

The initial implementation uses **ISO/IEC 27001:2022**, focusing on selected Annex A information security controls.

The platform supports:

- Security control assessment.
- Evidence association.
- Assessment rationale and reviewer notes.
- Identification of potential compliance gaps.
- Finding creation and remediation tracking.
- Compliance reporting.

ArkSpace is an assessment-support workspace and does not independently certify an organization or establish formal ISO/IEC 27001 compliance.

---

## 10. Project Status

The following core capabilities have been implemented and tested:

- Centralized evidence repository.
- PDF extraction and document indexing.
- AI-powered document question answering.
- Page-level evidence citations.
- Document summarization.
- ISO 27001 control assessment.
- Findings and remediation management.
- AI-assisted compliance gap analysis.
- Compliance report generation and PDF export.
- Supabase cloud data migration.
- Cloud backend deployment foundation.
- Read-only public demonstration configuration.

Cloud deployment and end-to-end frontend integration should be validated in the target hosting environment.

---

## 11. Future Enhancements

- Support for additional compliance frameworks.
- Role-based access control and authentication.
- Advanced audit trails.
- Improved evidence traceability.
- Automated compliance monitoring.
- Additional document formats.
- Enhanced reporting and analytics.

---

## 12. License

This project is currently maintained as a private academic project. No open-source license has been assigned.

---

**ArkSpace – Bringing Compliance Evidence, Assessment, and AI-Assisted Analysis into One Workspace.**
