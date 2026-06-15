# CogniGraph — Agentic Hybrid GraphRAG Platform

> **Production-grade AI knowledge system** that combines a **Knowledge Graph**, **Vector Embeddings**, **Multi-hop ReAct agent planning**, **HyDE retrieval**, and **Corrective RAG (CRAG)** to let you upload documents and query them with an intelligent AI agent that reasons step by step.

---

## Live Demo

```
http://localhost:3000
```

Upload any PDF, TXT, or DOCX → watch the AI agent plan, retrieve, critique, and synthesize answers in real time.

---

## Architecture Overview

```
┌──────────────────────────────────────────────────────────────────────────────┐
│                          CogniGraph v3 Architecture                          │
└──────────────────────────────────────────────────────────────────────────────┘

  Browser (React)
      │
      ├──► REST   :3001 ──► Node.js Backend ──► Redis (job queue)
      │                          │                      │
      │                          └──► Neo4j (auth/docs) │
      │                                                 ▼
      │                                      Celery Worker (Python)
      │                                           │
      │                                           ├── Semantic Chunker
      │                                           ├── Sentence Embeddings
      │                                           ├── Entity Extractor (LLM)
      │                                           └── Neo4j (chunks + graph)
      │
      └──► SSE    :5001 ──► FastAPI (Agentic Brain)
                                 │
                                 ├── PlannerAgent  → ReAct multi-hop plan
                                 ├── GraphAgent    → Cypher generation + self-correction
                                 ├── VectorAgent   → HyDE semantic search
                                 ├── ChunksAgent   → Direct chunk traversal
                                 ├── CriticAgent   → CRAG quality scoring
                                 └── SynthesisAgent → Grounded answer
```

---

## Key AI/ML Techniques

| Technique | Where Used | Why |
|---|---|---|
| **ReAct Planning** | `PlannerAgent` | Decomposes questions into a multi-hop retrieval plan before executing |
| **HyDE** (Hypothetical Document Embeddings) | `VectorAgent` | Generates a synthetic ideal-answer paragraph and embeds *that* — dramatically improves cosine similarity recall |
| **CRAG** (Corrective RAG) | `CriticAgent` | Scores context quality 0–10; if <4, triggers a supplementary corrective search |
| **Semantic Chunking** | Celery Processor | Uses sentence-level cosine similarity to detect topic boundaries instead of fixed character windows |
| **Hybrid Retrieval** | Executor loop | Combines Knowledge Graph traversal (relationships) + Vector search (semantics) + Direct chunk fetching |
| **Self-correcting Cypher** | `GraphAgent` | Catches Neo4j query errors and asks the LLM to fix them automatically |
| **SSE Streaming** | FastAPI → React | Streams agent "thoughts" to the browser in real time via `text/event-stream` |

---

## Project Structure

```
CogniGraph/
├── knowledge-base-backend/       # Node.js — auth, upload, job dispatch
│   ├── server.js                 # Express app, JWT auth, Multer uploads, Celery enqueue
│   ├── package.json
│   └── Dockerfile
│
├── knowledge-base-processor/     # Python Celery worker — document processing
│   ├── tasks.py                  # Semantic chunker, embedder, entity extractor, graph builder
│   ├── requirements.txt
│   └── Dockerfile
│
├── knowledge-base-query-engine/  # Python FastAPI — Agentic RAG brain
│   ├── main.py                   # PlannerAgent, GraphAgent, VectorAgent, ChunksAgent, CriticAgent, SynthesisAgent
│   ├── requirements.txt
│   └── Dockerfile
│
├── knowledge-base-ui/            # React — frontend
│   └── src/
│       ├── App.js                # Auth, upload, streaming query, graph explorer
│       └── App.css               # Dark UI, animations, thought-stream panel
│
├── demo_docs/                    # Sample documents for testing
│   ├── project_atlas_roadmap.txt
│   ├── team_directory.txt
│   └── technova_overview.txt
│
├── docker-compose.yml            # Orchestrates all 7 services
├── .env                          # API keys (never commit)
└── .env.example                  # Template
```

---

## Services

| Service | Port | Tech | Role |
|---|---|---|---|
| `frontend` | 3000 | React | UI — Upload, Query, Graph Explorer |
| `backend` | 3001 | Node.js + Express | Auth (JWT), file upload, Celery job dispatch |
| `query-engine` | 5001 | FastAPI + Python | Agentic RAG — ReAct, HyDE, CRAG, SSE |
| `processor` | — | Celery + Python | Background document processing worker |
| `neo4j` | 7474/7687 | Neo4j 5 | Persistent Knowledge Graph + Vector Index |
| `redis` | 6379 | Redis | Celery task queue and broker |

---

## Quick Start

### Prerequisites
- Docker Desktop running
- `.env` file with your keys (copy from `.env.example`)

```bash
cp .env.example .env
# Fill in: GROQ_API_KEY, NEO4J_PASSWORD, JWT_SECRET
```

### Run

```bash
cd CogniGraph
docker compose up --build
```

Open **http://localhost:3000** when you see `Compiled successfully!` in the logs.

### First Use

1. **Register** an account
2. Go to **Ingest** → drop in a PDF or TXT
3. Wait ~60-90 seconds for the document to be processed (status shows "Done")
4. Go to **Query** → ask anything about your documents
5. Go to **Explore** → see your personal Knowledge Graph

---

## Environment Variables

| Variable | Required | Description |
|---|---|---|
| `GROQ_API_KEY` | ✅ | LLM API key — get free at console.groq.com |
| `NEO4J_URI` | ✅ | Bolt URI, e.g. `bolt://neo4j:7687` |
| `NEO4J_USERNAME` | ✅ | `neo4j` |
| `NEO4J_PASSWORD` | ✅ | Your chosen Neo4j password |
| `REDIS_URL` | ✅ | e.g. `redis://redis:6379/0` |
| `JWT_SECRET` | ✅ | Any long random string |
| `HUGGINGFACEHUB_API_TOKEN` | optional | For HuggingFace Inference API embeddings |

---

## LLM Models Used

| Model | Purpose | Why |
|---|---|---|
| `llama-3.3-70b-versatile` (Groq) | Cypher generation, final synthesis | Highest quality for complex reasoning |
| `llama-3.1-8b-instant` (Groq) | Planning, HyDE, CRAG critic | Low latency, high throughput — keeps streaming fast |
| `all-MiniLM-L6-v2` (HuggingFace) | Sentence embeddings | 384-dim, fast, runs without GPU |

---

## Data Flow — Document Processing

```
PDF/TXT/DOCX uploaded
        │
        ▼
  Node.js backend  ──► MERGE Document{status: 'queued'} in Neo4j
        │
        ▼
  Celery task queued in Redis
        │
        ▼
  Celery worker picks up task
        │
        ├── Load document (PyPDF / TextLoader / Docx2txt)
        │
        ├── SEMANTIC CHUNKER
        │     ├── Split into sentences
        │     ├── Encode all sentences (SentenceTransformer, batch)
        │     ├── Compute cosine similarity between consecutive sentences
        │     └── Start new chunk when similarity drops < 0.45 OR chunk > 1200 chars
        │
        ├── For each chunk:
        │     ├── Embed chunk text → vector[384]
        │     ├── MERGE Chunk{id, text, embedding} in Neo4j
        │     ├── MERGE Document-[:HAS_CHUNK]→Chunk
        │     ├── LLM: extract entities → MERGE Person/Org/Concept/... nodes
        │     ├── LLM: extract relationships → MERGE (a)-[:RELATION]→(b)
        │     └── MERGE Entity-[:APPEARS_IN]→Chunk + Chunk-[:LINKED_TO]→Entity
        │
        └── SET Document{status: 'done', chunksCount, entitiesCount}
```

## Data Flow — Query

```
User types question
        │
        ▼
  EventSource opened to GET /query/stream?q=...
        │
        ▼
  [PlannerAgent]  ──► LLM: generate retrieval plan JSON
        │               {"steps": [{"tool": "graph", "query": "..."}, ...]}
        │
  [Executor loop] — for each step in plan (max 4):
        │
        ├── tool == "graph"   → [GraphAgent]
        │     ├── LLM: generate Cypher (with schema + user_id filter)
        │     ├── Execute in Neo4j
        │     └── On error: self-correct Cypher once, retry
        │
        ├── tool == "vector"  → [VectorAgent + HyDE]
        │     ├── LLM: generate "ideal answer" hypothesis paragraph
        │     ├── Embed hypothesis → vector[384]
        │     └── CALL db.index.vector.queryNodes(...) cosine similarity top-4
        │
        └── tool == "chunks"  → [ChunksAgent]
              └── MATCH (d:Document)-[:HAS_CHUNK]→(c:Chunk) → return raw text
        │
  [CriticAgent — CRAG]
        ├── LLM: score context quality 0-10
        └── If score < 4: trigger supplementary vector search (no HyDE)
        │
  [SynthesisAgent]
        └── LLM (70B): grounded answer from all retrieved context
        │
  SSE stream ends → "answer" event → React renders result
```

---

## Graph Schema (Neo4j)

```
(:User)
(:Document)  ──[:HAS_CHUNK]──► (:Chunk {text, embedding[384], index})
(:Chunk)     ──[:LINKED_TO]──► (:Entity)   # e.g. Person, Org, Concept
(:Entity)    ──[:APPEARS_IN]─► (:Chunk)
(:Person)    ──[:LEADS]──────► (:Project)
(:Person)    ──[:WORKS_AT]───► (:Organization)
... (dynamically extracted relationship types)
```

All nodes except `:User` carry `user_id` for per-user data isolation.

---

## API Reference

### Backend (Node.js :3001)

| Method | Endpoint | Auth | Description |
|---|---|---|---|
| POST | `/auth/register` | — | Create account |
| POST | `/auth/login` | — | Login, receive JWT |
| POST | `/upload` | JWT | Upload file → queue processing |
| GET | `/documents` | JWT | List user's documents + status |

### Query Engine (FastAPI :5001)

| Method | Endpoint | Auth | Description |
|---|---|---|---|
| POST | `/query` | JWT | Blocking query, returns full answer |
| GET | `/query/stream?q=...&token=...` | token | SSE stream — live agent thoughts + answer |
| GET | `/graph` | JWT | Return nodes + edges for graph explorer |
| GET | `/documents` | JWT | List processed documents |
| GET | `/` | — | Health check |

---

## Tech Stack

| Layer | Technology |
|---|---|
| **Frontend** | React 18, react-force-graph-2d, react-dropzone, Lucide icons |
| **Backend** | Node.js 20, Express, Multer, JWT, bcryptjs, neo4j-driver, celery-node |
| **Agent Brain** | Python 3.11, FastAPI, LangChain, LangGraph, Groq, HuggingFace |
| **Worker** | Celery 5, Redis, sentence-transformers, PyPDF, docx2txt |
| **Database** | Neo4j 5 (graph + vector index in one store) |
| **Queue** | Redis 7 |
| **Infra** | Docker Compose (7 services) |

---

## Enterprise-Grade Architecture

Most RAG systems use a single vector database and a single LLM call. CogniGraph instead implements a **full agentic loop**:

1. **Plans before acting** — the Planner reasons about *which combination* of tools will best answer the question
2. **Reasons about relationships** — the Knowledge Graph captures explicit relationships (who leads what), not just text similarity
3. **Self-corrects** — the Cypher generator can fix its own database query errors dynamically
4. **Critiques itself** — the CRAG critic can reject its own retrieved context and trigger supplementary searches
5. **Real-time visibility** — every agent step is streamed to the client in real time
