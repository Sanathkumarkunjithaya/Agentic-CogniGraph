# CogniGraph — Technical Whitepaper & Architecture Deep-Dive

> A comprehensive technical whitepaper detailing the system design, data flows, and AI/ML implementations that power the CogniGraph platform.

---

## Table of Contents

1. [What Problem Does This Solve?](#1-what-problem-does-this-solve)
2. [System Architecture](#2-system-architecture)
3. [Technology Deep Dives](#3-technology-deep-dives)
   - [Neo4j — Knowledge Graph + Vector Store](#31-neo4j--knowledge-graph--vector-store)
   - [Redis + Celery — Async Job Queue](#32-redis--celery--async-job-queue)
   - [FastAPI + Python — Agentic Brain](#33-fastapi--python--agentic-brain)
   - [Node.js + Express — API Gateway](#34-nodejs--express--api-gateway)
   - [React — Frontend](#35-react--frontend)
   - [Docker Compose — Orchestration](#36-docker-compose--orchestration)
4. [AI/ML Techniques Deep Dives](#4-aiml-techniques-deep-dives)
   - [RAG — Retrieval-Augmented Generation](#41-rag--retrieval-augmented-generation)
   - [Semantic Chunking](#42-semantic-chunking)
   - [Sentence Embeddings](#43-sentence-embeddings)
   - [Vector Similarity Search](#44-vector-similarity-search)
   - [Knowledge Graph](#45-knowledge-graph)
   - [HyDE — Hypothetical Document Embeddings](#46-hyde--hypothetical-document-embeddings)
   - [ReAct — Reasoning + Acting Agent Loop](#47-react--reasoning--acting-agent-loop)
   - [CRAG — Corrective RAG](#48-crag--corrective-rag)
   - [SSE — Server-Sent Events Streaming](#49-sse--server-sent-events-streaming)
   - [Self-Correcting Cypher Generation](#410-self-correcting-cypher-generation)
5. [Component Code Walkthrough](#5-component-code-walkthrough)
   - [Document Processor (tasks.py)](#51-document-processor-taskspy)
   - [Query Engine (main.py)](#52-query-engine-mainpy)
   - [Backend (server.js)](#53-backend-serverjs)
   - [Frontend (App.js)](#54-frontend-appjs)
6. [Data Model](#6-data-model)
7. [Security Design](#7-security-design)
8. [Performance Notes](#8-performance-notes)

---

## 1. What Problem Does This Solve?

### The Old Way: Keyword Search

Traditional document search treats every word as equal. If you ask *"who leads the Atlas project"*, it returns every document containing the words "leads", "Atlas", "project" — regardless of context.

### The Step Up: Vector Search (Basic RAG)

Modern RAG (Retrieval-Augmented Generation) systems encode text as vectors (lists of numbers) and find *semantically* similar chunks. This is better — searching for "Atlas project leader" also finds text about "the person heading the Atlas initiative" even though the words differ.

**But it misses relationships.** A vector database doesn't know that *Sarah Chen leads Atlas* and *Sarah Chen reports to Marcus Williams* — it just has text chunks.

### The CogniGraph Way: Hybrid GraphRAG + Agentic Planning

CogniGraph combines three complementary retrieval mechanisms:

1. **Knowledge Graph** — explicitly stores who leads what, who works where, how entities connect
2. **Vector Index** — finds semantically relevant text for concepts, risks, strategies
3. **Direct Chunk Traversal** — fetches raw document content when needed (e.g., for summaries)

And wraps them in an **Agentic ReAct loop** that *plans* which tools to use before executing — the way a human researcher would decide "let me check the org chart first, then look at the project specs".

---

## 2. System Architecture

```
                    ┌──────────────────────────────────────────┐
                    │            User's Browser                │
                    │         React Single Page App            │
                    └──────────┬────────────────┬─────────────┘
                               │ REST            │ SSE (EventSource)
                    ┌──────────▼────────┐  ┌────▼──────────────────┐
                    │  Node.js Backend  │  │  FastAPI Query Engine  │
                    │    PORT 3001      │  │     PORT 5001          │
                    │                  │  │                        │
                    │  • JWT Auth       │  │  • PlannerAgent        │
                    │  • File Upload    │  │  • GraphAgent          │
                    │  • Task Dispatch  │  │  • VectorAgent         │
                    └──────┬────┬──────┘  │  • ChunksAgent         │
                           │    │         │  • CriticAgent          │
                   JWT auth│    │enqueue  │  • SynthesisAgent       │
                           │    │task     └────────┬───────────────┘
                    ┌──────▼────▼──────┐           │ both read
                    │     Neo4j        │◄──────────┘
                    │  PORT 7474/7687  │
                    │                  │
                    │  • User nodes    │
                    │  • Document nodes│
                    │  • Chunk nodes   │
                    │    + embeddings  │
                    │  • Entity nodes  │
                    │  • Relationships │
                    └──────────────────┘
                                 ▲
                    ┌────────────┴─────────────┐
                    │         Redis             │
                    │       PORT 6379           │◄──── Celery Worker
                    │   (Celery task queue)     │      (Python)
                    └──────────────────────────┘
                                                       │
                                               Processes documents:
                                               • Semantic chunking
                                               • Embedding
                                               • Entity extraction
                                               • Graph building
```

**Why two separate servers (Node.js + FastAPI)?**

- **Node.js** is ideal for I/O-heavy tasks like file uploads, authentication, and Celery integration. The `celery-node` npm package lets Node.js enqueue Python Celery tasks.
- **FastAPI** (Python async) is ideal for the AI brain — it has native support for `async`/`await`, direct access to all Python ML libraries (LangChain, HuggingFace, etc.), and can stream responses natively.
- Splitting them avoids running Python ML libraries inside Node.js (no good bridge exists) while keeping the upload/auth path fast.

---

## 3. Technology Deep Dives

### 3.1 Neo4j — Knowledge Graph + Vector Store

**What it is:** Neo4j is a **property graph database**. Unlike relational databases (tables/rows) or document databases (JSON objects), Neo4j stores data as **nodes** (things) and **edges** (relationships between things), with properties on both.

**How it works internally:**
- Neo4j stores nodes and relationships as linked records on disk. Traversing relationships (e.g., "who does this person report to?") is O(1) per hop — it's a pointer dereference, not a table scan.
- The query language **Cypher** uses visual ASCII-art patterns: `(a)-[:LEADS]->(b)` means "node a has a LEADS relationship to node b".

**Why it's special for this project:**
```
Relational DB:  SELECT person.name FROM people 
                JOIN project_leads ON people.id = project_leads.person_id 
                WHERE project_leads.project = 'Atlas'

Cypher:  MATCH (p:Person)-[:LEADS]->(proj:Project {name: 'Atlas'}) RETURN p.name
```

The Cypher version is declarative and readable. More importantly, multi-hop traversals are natural:
```cypher
MATCH (p:Person)-[:LEADS]->(proj)-[:USES]->(tech:Technology)
WHERE proj.name = 'Atlas'
RETURN p.name, tech.name
```

**Neo4j Vector Index** (used for semantic search):
Neo4j 5.11+ includes a built-in vector index. Instead of running a separate vector database (like Pinecone or Weaviate), we store embeddings directly on `Chunk` nodes and query them with:
```cypher
CALL db.index.vector.queryNodes('chunk_embeddings', 8, $embedding)
YIELD node, score
WHERE node.user_id = $user_id AND score > 0.25
RETURN node.text, score
```

**Benefit of storing vectors IN the graph:** After a vector search returns relevant `Chunk` nodes, you can immediately traverse to their linked `Entity` nodes (using `LINKED_TO` relationships) without a second database round-trip. This is unique to a graph+vector hybrid.

---

### 3.2 Redis + Celery — Async Job Queue

**The problem:** Processing a document takes 60-120 seconds. If we did this synchronously during the HTTP upload request, the browser would time out (HTTP timeout is ~30s by default).

**Redis** is an in-memory data structure server. It supports a **list** data structure that acts as a queue: `LPUSH` to enqueue, `BRPOP` to dequeue (blocking until an item appears). Celery uses exactly this pattern.

**Celery** is a distributed task queue for Python. When Node.js calls:
```javascript
const task = celeryClient.createTask('tasks.process_document');
task.applyAsync([filePath, userId]);
```

It serializes the task as JSON and pushes it to a Redis list key like `celery`. The Python Celery worker is running in its own Docker container, blocking on that list. When a task appears, a worker pool process picks it up and executes `tasks.process_document(filePath, userId)`.

**Celery Worker Pool:** The processor runs with `concurrency: 4` (prefork). This means 4 separate Python *processes* (not threads — actual OS processes, to bypass Python's GIL) run in parallel. If 4 documents are uploaded simultaneously, all 4 are processed concurrently.

**Why not threads?** Python's **Global Interpreter Lock (GIL)** means only one thread runs Python bytecode at a time. `multiprocessing` (which Celery's prefork uses) spawns real processes, each with its own GIL, achieving true parallelism.

---

### 3.3 FastAPI + Python — Agentic Brain

**FastAPI** is a modern Python web framework built on top of **Starlette** (ASGI) and **Pydantic** (data validation). Key properties:

- **Async-native:** Uses Python's `async`/`await` syntax and `asyncio` event loop. A single FastAPI process can handle thousands of concurrent requests without threads.
- **Auto-generated docs:** Every endpoint is automatically documented at `/docs` (Swagger UI) from Python type hints.
- **StreamingResponse:** FastAPI has first-class support for streaming HTTP responses — critical for our SSE implementation.

**Why FastAPI over Flask?**
Flask is synchronous (one request blocks one thread). For our use case, where each query makes multiple async LLM calls (each taking 500-2000ms), FastAPI can handle N concurrent queries in parallel using a single thread via the event loop. Flask would need N threads.

**LangChain** is a framework that provides standardized interfaces to LLMs, vector stores, and document loaders. We use:
- `ChatGroq` — wraps the Groq API in LangChain's `ChatModel` interface
- `HuggingFaceEndpointEmbeddings` — calls the HuggingFace Inference API for embeddings
- `Neo4jGraph` — wraps the Neo4j driver and provides `graph_db.query()` + schema inspection

**Groq** is an inference API service that provides extremely fast LLM inference using their custom LPU (Language Processing Unit) hardware. A 70B model call that takes ~10 seconds on a typical GPU cluster takes ~1-2 seconds on Groq. This is why streaming feels responsive.

---

### 3.4 Node.js + Express — API Gateway

**Node.js** is a JavaScript runtime built on Chrome's V8 engine with a non-blocking I/O model. Like FastAPI, it uses an event loop — one process handles many concurrent connections without blocking.

**Express** is a minimal Node.js web framework. It handles routing (`app.post('/upload', ...)`) and middleware (`app.use(cors())`).

**Key libraries:**
- **Multer** — middleware for handling `multipart/form-data` (file uploads). Configures where to save uploaded files (`uploads/{userId}/{timestamp}-{filename}`)
- **bcryptjs** — password hashing library. Uses bcrypt algorithm which is intentionally slow (work factor 10 = ~100ms per hash) to resist brute-force attacks. Passwords are never stored in plain text.
- **jsonwebtoken (JWT)** — creates and verifies JSON Web Tokens for stateless authentication. Token payload: `{id, email, username}`. Signed with `JWT_SECRET`, expires in 7 days.
- **neo4j-driver** — official Neo4j JavaScript driver. Uses the Bolt protocol (binary TCP protocol, more efficient than HTTP for graph queries).
- **celery-node** — allows Node.js to enqueue Celery tasks by speaking the Celery protocol over Redis.

**The Neo4j `{low, high}` Integer Problem:**
Neo4j's JavaScript driver represents 64-bit integers as a custom `Integer` class with `{low: number, high: number}` because JavaScript's `number` type is a 64-bit float, which can only safely represent integers up to 2^53. The driver avoids data loss by using this two-part representation. Our `toNum()` helper reconstructs the value:
```javascript
const toNum = (val) => {
  if (typeof val === 'object' && 'low' in val)
    return val.low + val.high * 0x100000000;  // 0x100000000 = 2^32
  return Number(val);
};
```

---

### 3.5 React — Frontend

**React** is a JavaScript library for building UIs as a tree of **components**. Each component is a function that takes `props` (inputs) and returns JSX (HTML-like syntax that compiles to JavaScript).

**React's key concept — the Virtual DOM:**
When state changes, React re-renders the component in memory (the "virtual DOM"), diffs it against the previous virtual DOM, and applies only the minimal real DOM changes. This makes frequent updates (like our streaming thought panel updating every 200ms) efficient.

**Key React patterns used:**

`useState` — local component state:
```javascript
const [thoughtSteps, setThoughtSteps] = useState([]);
// thoughtSteps is the value; setThoughtSteps is the setter
// every setThoughtSteps call triggers a re-render
```

`useEffect` — side effects (data fetching, subscriptions, timers):
```javascript
useEffect(() => {
  loadDocuments(); // run on mount
}, []); // [] = "run once" (empty dependency array)
```

`useRef` — mutable value that doesn't trigger re-renders:
```javascript
const esRef = useRef(null); // stores the EventSource object
// esRef.current = es; — doesn't cause re-render
```

`useCallback` — memoize functions to avoid re-creating them on every render.

**react-force-graph-2d** — renders the Neo4j knowledge graph as an interactive physics simulation. Nodes repel each other, edges attract connected nodes. Uses `canvas` (WebGL accelerated) for rendering thousands of nodes at 60fps. Supports `nodeCanvasObject` for custom node rendering (our colored circles with labels).

**EventSource (SSE):**
The browser's built-in `EventSource` API opens a persistent HTTP GET connection and calls `onmessage` each time the server sends `data: {...}\n\n`. Unlike WebSockets, SSE is one-directional (server→client) and works over standard HTTP/1.1 — no upgrade handshake needed.

---

### 3.6 Docker Compose — Orchestration

**Docker** packages an application and all its dependencies into a **container** — a lightweight, isolated execution environment. Unlike a VM, containers share the host kernel (no full OS boot), so they start in milliseconds.

**Dockerfile** defines how to build a container image:
```dockerfile
FROM python:3.11-slim          # base image
WORKDIR /app                   # working directory inside container
COPY requirements.txt ./       # copy dependency file first (layer caching)
RUN pip install -r requirements.txt  # install deps (cached unless requirements.txt changes)
COPY . .                       # copy source code
CMD ["python", "-m", "uvicorn", "main:app", "--host", "0.0.0.0", "--port", "5001"]
```

**Layer caching:** Docker builds images in layers. If `requirements.txt` hasn't changed, the `RUN pip install` layer is served from cache (seconds, not minutes). Only the `COPY . .` layer rebuilds. This is why we copy `requirements.txt` before the source code.

**Docker Compose** defines multi-container applications in a single YAML file. Key features used:
- **`depends_on` + `healthcheck`** — ensures Neo4j is fully started before the processor tries to connect
- **`volumes`** — `uploads_data` volume persists uploaded files across container restarts; `neo4j_data` persists the graph database
- **Named network** — all services share a `cognigraph-net` bridge network. Services address each other by **service name** (e.g., `bolt://neo4j:7687`), not IP address.

---

## 4. AI/ML Techniques Deep Dives

### 4.1 RAG — Retrieval-Augmented Generation

**The core problem RAG solves:** LLMs have a knowledge cutoff and can't know about your private documents. Instead of fine-tuning (expensive, slow, requires lots of data), RAG retrieves relevant text at query time and injects it into the LLM's context window.

**Standard RAG pipeline:**
```
Query → Embed query → Find similar chunks → [chunks + query] → LLM → Answer
```

**Limitations of standard RAG:**
- Single retrieval step — if the relevant context isn't in the top-k chunks, the answer is wrong
- No relationship understanding — a chunk saying "Sarah leads Atlas" and a chunk saying "Sarah reports to Marcus" are separate; the model might not connect them
- No quality check — bad context goes straight to synthesis

CogniGraph addresses all three limitations.

---

### 4.2 Semantic Chunking

**Why chunking matters:** LLMs have a context window (token limit). A 100-page PDF can't fit in one call. We split documents into chunks, embed each separately, and store them in a vector index.

**Fixed-size chunking (naive):** Split every N characters. Problem: a chunk might cut a sentence in half, separating a subject from its predicate. The embedding of an incomplete thought is a poor representation.

**Semantic chunking (CogniGraph):**
```python
# 1. Split text into sentences
sentences = re.split(r'(?<=[.!?])\s+', text)

# 2. Encode all sentences in one batch (fast — single model call)
vecs = model.encode(sentences, batch_size=32, normalize_embeddings=True)

# 3. Compare consecutive sentence embeddings
for i in range(1, len(sentences)):
    sim = float(np.dot(vecs[i-1], vecs[i]))  # cosine sim (vectors are normalized)
    
    if sim < 0.45:  # topic boundary detected!
        flush_current_chunk()
        start_new_chunk(sentences[i])
    else:
        add_to_current_chunk(sentences[i])
```

**Why `np.dot` equals cosine similarity:** When two vectors are L2-normalized (magnitude = 1), their dot product equals `|a||b|cos(θ) = 1·1·cos(θ) = cos(θ)`. So we normalize once and use cheap dot products for all comparisons.

**Result:** Chunks respect topic boundaries. A paragraph about "Project Atlas milestones" stays together; a new paragraph about "Team Directory" starts a new chunk. Embeddings of cohesive chunks are far more useful for retrieval.

---

### 4.3 Sentence Embeddings

**What embeddings are:** An embedding is a function `f(text) → vector[N]` where vectors that are semantically similar are geometrically close in N-dimensional space.

**`all-MiniLM-L6-v2`** is a sentence-transformers model:
- **Architecture:** BERT-based transformer (6 layers, "MiniLM" means distilled/compressed)
- **Training:** Trained on hundreds of millions of sentence pairs using **contrastive learning** — similar sentences are pulled together, dissimilar sentences are pushed apart in the embedding space
- **Output:** 384-dimensional vector (384 floats per text input)
- **Why this model:** Fast (runs on CPU in ~50ms), produces high-quality semantic embeddings, 384 dims is the minimum Neo4j vector index supports, free (Apache 2.0 license)

**How HuggingFace Inference API works:** Instead of running the model locally (which needs 512MB+ RAM per process), we call the HuggingFace hosted API endpoint. The model runs on HuggingFace's servers; we send text, receive vectors.

---

### 4.4 Vector Similarity Search

**Cosine similarity** measures the angle between two vectors. Values range from -1 (opposite directions) to 1 (same direction). For text embeddings, values typically fall between 0.2 (unrelated) and 1.0 (identical).

```
similarity = (A · B) / (|A| × |B|)
           = cos(θ)
```

**Neo4j Vector Index** uses HNSW (Hierarchical Navigable Small World) — a graph-based approximate nearest-neighbor algorithm. Instead of comparing the query vector against all N stored vectors (O(N) linear scan), HNSW traverses a hierarchical graph structure to find approximate nearest neighbors in O(log N).

**Similarity threshold (0.25):** We filter results to `score > 0.25` to avoid returning completely unrelated chunks. This is intentionally low because HyDE (see below) makes the query vector more abstract.

---

### 4.5 Knowledge Graph

**Property Graph Model:**
- **Nodes** have labels (`:Person`, `:Organization`, `:Project`) and properties (`{name: "Sarah Chen", user_id: "..."}`)
- **Edges** have types (`:LEADS`, `:WORKS_AT`) and can have properties too
- All data is user-isolated via `user_id` property

**LLM-based entity extraction:**
```python
prompt = 'From the text, identify key entities. Output ONLY valid JSON:
{"nodes": [{"name": "Sarah Chen", "label": "Person"}, ...]}'
```

**LLM-based relationship extraction:**
```python
prompt = 'From the text, identify relationships between [Sarah Chen, TechNova].
Output JSON: {"relationships": [{"source": "sarah chen", "target": "technova", "type": "WORKS_AT"}]}'
```

We extract relationships by running the LLM twice per chunk: once for entities, once for relationships between those entities. This two-pass approach is more reliable than asking for both in one call.

**Graph traversal for retrieval:**
The GraphAgent generates Cypher queries like:
```cypher
MATCH (p:Person)-[:LEADS]->(proj:Project)
WHERE proj.user_id = 'abc123' AND toLower(proj.name) CONTAINS 'atlas'
RETURN p.name, proj.name, proj.status
LIMIT 10
```

The LLM generates this Cypher from natural language, filtered by the user's `user_id` for data isolation.

---

### 4.6 HyDE — Hypothetical Document Embeddings

**The problem:** When you embed "Who leads Project Atlas?", you get a vector that represents *a question*. The documents contain *answers*. Questions and answers don't always appear close in embedding space.

**HyDE's insight:** Instead of embedding the question, generate a *hypothetical answer* and embed that. A hypothetical answer like "Project Atlas is led by Sarah Chen, who joined as Director of Engineering in 2023..." is semantically close to the actual document chunks that contain this information.

```python
async def run_hyde_embed(query: str) -> list:
    # Step 1: Ask the LLM to write a fake ideal answer
    hyde_prompt = (
        f"Write a detailed, factual paragraph that would perfectly answer this question.\n"
        f"Question: {query}\nParagraph:"
    )
    hypothesis = await llm_fast.ainvoke([HumanMessage(content=hyde_prompt)])
    
    # Step 2: Embed the HYPOTHESIS, not the query
    return await embeddings.embed_query(hypothesis.content)
    # This vector is much more likely to match real document chunks
```

**Performance tradeoff:** HyDE requires one extra LLM call per retrieval step. We use `llama-3.1-8b-instant` (Groq's fastest model) to keep this fast (~200ms extra).

**When NOT to use HyDE:** For direct document content retrieval ("summarize all documents"), HyDE generates an abstract hypothesis that matches the wrong chunks. That's why we added the `ChunksAgent` — a graph traversal that bypasses embeddings entirely.

---

### 4.7 ReAct — Reasoning + Acting Agent Loop

**ReAct** (Reasoning + Acting) is an agent architecture where the model alternates between "Thought" (reasoning) and "Action" (tool use) steps. Published in [Yao et al., 2022](https://arxiv.org/abs/2210.03629).

**Standard ReAct (interleaved):**
```
Thought: I need to find who leads Atlas, then find the risks.
Action: graph_search("who leads project atlas")
Observation: Sarah Chen leads Project Atlas
Thought: Now I need the risks.
Action: vector_search("Project Atlas risks")
Observation: [risk chunk 1, risk chunk 2]
Answer: Sarah Chen leads Atlas. The risks include...
```

**CogniGraph's implementation — "Plan then Execute":**
Instead of interleaving thought and action, we use a two-phase approach:
1. **PlannerAgent:** Generate the full multi-step plan upfront (as JSON)
2. **Executor:** Execute all steps in sequence, accumulate context
3. **CriticAgent:** Evaluate context quality
4. **SynthesisAgent:** Generate final answer

This is more reliable for LLM models (less susceptible to "thought drift") and produces a cleaner streaming experience for the user.

```python
# PlannerAgent output:
{
  "steps": [
    {"tool": "graph", "query": "who leads Project Atlas", 
     "description": "Find the person leading Project Atlas"},
    {"tool": "vector", "query": "Project Atlas risks and challenges",
     "description": "Find risks associated with Project Atlas"}
  ]
}
```

---

### 4.8 CRAG — Corrective RAG

**The problem:** Retrieved context might be irrelevant, incomplete, or contradictory. Standard RAG passes everything to the synthesizer regardless of quality. CRAG adds a **quality gate**.

**How CriticAgent works:**
```python
prompt = f"""Rate how well this context answers the question.
Question: {question}
Context (excerpt): {context[:700]}

Output ONLY valid JSON:
{{ "score": <0-10 integer>, "refined_query": "<better search query if score<5>" }}"""

# Example output:
# {"score": 3, "refined_query": "Project Atlas technical risks security vulnerabilities"}
```

**The correction loop:**
```python
critic_score, refined = await run_critic(question, combined)

if critic_score < 0.40:  # score 0-3 out of 10
    # Critic rejected the context — try again with its suggested query
    extra = await run_vector_tool(refined, user_id, use_hyde=False)
    retrieval_results.append(f"[Supplementary — Corrective Search]\n{extra}")
```

**Why `use_hyde=False` in the corrective pass?** The critic has already provided a specific, targeted refined query. HyDE would add noise by wrapping it in a hypothesis — we want exact semantic matching this time.

---

### 4.9 SSE — Server-Sent Events Streaming

**Why stream?** A query takes 5-15 seconds. Without streaming, the user stares at a spinner. With SSE, they see each agent step as it happens — the interface feels alive and trustworthy.

**SSE Protocol:** Simple text-over-HTTP. Server sends:
```
data: {"type": "thought", "step": "planner", "icon": "🤔", "text": "Planning..."}\n\n
data: {"type": "plan", "steps": ["Find person", "Find risks"]}\n\n
data: {"type": "answer", "answer": "Sarah Chen leads..."}\n\n
data: [DONE]\n\n
```

Each `data:` line followed by `\n\n` is one event. The browser's `EventSource` fires `onmessage` for each.

**FastAPI implementation:**
```python
async def event_generator():
    async for event in agentic_rag_stream(q, user_id):
        if await request.is_disconnected():
            break  # client closed tab — stop generating
        yield f"data: {json.dumps(event)}\n\n"
    yield "data: [DONE]\n\n"

return StreamingResponse(
    event_generator(),
    media_type="text/event-stream",
    headers={"X-Accel-Buffering": "no"},  # disable nginx buffering
)
```

**React implementation:**
```javascript
const es = new EventSource(url);  // opens SSE connection
esRef.current = es;                // stored in ref so we can close it later

es.onmessage = (e) => {
    if (e.data === '[DONE]') { es.close(); return; }
    const event = JSON.parse(e.data);
    if (event.type === 'thought') {
        setThoughtSteps(prev => [...prev, event]);  // triggers re-render
    } else if (event.type === 'answer') {
        setQueryResult(event);  // triggers re-render
    }
};
```

**Why not WebSockets?** SSE is simpler (standard HTTP, no upgrade handshake, auto-reconnect), and we only need server→client communication. WebSockets are bidirectional but add complexity. For LLM streaming, SSE is the standard.

**Auth via query param:** The browser's `EventSource` API cannot set custom HTTP headers. This is a known limitation. We pass the JWT as a `?token=...` query parameter for SSE requests specifically. The server validates it identically to the Bearer token.

---

### 4.10 Self-Correcting Cypher Generation

**The problem:** LLMs sometimes generate invalid Cypher (wrong property names, syntax errors, schema mismatches).

**Solution — Two-pass generation with error context:**
```python
async def run_graph_tool(query, user_id):
    # Pass 1: generate Cypher from NL
    cypher = await generate_cypher(query)
    
    try:
        results = graph_db.query(cypher)
        return json.dumps(results[:10])
    except Exception as e:
        # Pass 2: ask the LLM to FIX the broken query
        cypher2 = await generate_cypher(query, error_context=f"{cypher}\nError: {e}")
        try:
            results = graph_db.query(cypher2)
            return json.dumps(results[:10])
        except:
            return ""  # both attempts failed — return empty, let critic handle it
```

**Schema injection:** We pass the full Neo4j schema (node labels, relationship types, property names) to the LLM so it generates valid queries. `graph_db.schema` fetches this automatically from Neo4j.

---

## 5. Component Code Walkthrough

### 5.1 Document Processor (tasks.py)

**Entry point:** `process_document(filepath, user_id)` — called by Celery when a task is dequeued.

**Step 1 — Load document:**
```python
def load_document(filepath):
    loaders = {".txt": TextLoader, ".pdf": PyPDFLoader, ".docx": Docx2txtLoader}
    loader = loaders[ext](filepath)
    return loader.load()  # returns list of Document objects (page content + metadata)
```

**Step 2 — Semantic chunk:**
```python
all_chunks = []
for doc in raw_docs:
    semantic_chunks = semantic_chunk(doc.page_content)
    all_chunks.extend(semantic_chunks)
```

**Step 3 — For each chunk:**
```python
def extract_and_store(chunk_text, chunk_id, document_name, chunk_index, user_id, graph):
    # Embed the chunk
    embedding_vector = embeddings.embed_query(chunk_text)
    
    # Store chunk with embedding in Neo4j
    graph.query("""
    MERGE (d:Document {name: $doc_name})
    MERGE (c:Chunk {id: $chunk_id})
    SET c.text = $text, c.embedding = $embedding, c.index = $index
    MERGE (d)-[:HAS_CHUNK]->(c)
    """, params={...})
    
    # Extract entities (LLM call)
    nodes = llm.invoke([HumanMessage(content=NODE_EXTRACTION_PROMPT)])
    
    # Store entity nodes + APPEARS_IN / LINKED_TO edges
    for node in nodes:
        graph.query(f"""
        MERGE (n:`{label}` {{name: $name}})
        SET n.user_id = $user_id
        MERGE (n)-[:APPEARS_IN]->(c)
        MERGE (c)-[:LINKED_TO]->(n)
        """, params={...})
    
    # Extract relationships between entities (LLM call)
    relationships = llm.invoke([HumanMessage(content=RELATIONSHIP_EXTRACTION_PROMPT)])
    
    # Store relationship edges
    for rel in relationships:
        graph.query(f"MERGE (a)-[r:`{rel_type}`]->(b)", params={...})
```

**Bidirectional edges (`APPEARS_IN` + `LINKED_TO`):**
- `Entity -[:APPEARS_IN]→ Chunk` — "which chunks mention this entity?"
- `Chunk -[:LINKED_TO]→ Entity` — "what entities are in this chunk?"

This makes multi-hop retrieval bidirectional — you can start from either a chunk (after vector search) and find entities, or start from an entity (after graph search) and find chunks.

---

### 5.2 Query Engine (main.py)

**The main generator function `agentic_rag_stream`:**
```python
async def agentic_rag_stream(question, user_id):
    # 1. Plan
    plan = await run_planner(question)          # LLM: JSON plan
    yield {"type": "plan", "steps": [...]}
    
    # 2. Execute (multi-hop)
    for step in plan[:4]:
        if step["tool"] == "graph":
            result = await run_graph_tool(step["query"], user_id)
        elif step["tool"] == "chunks":
            result = await run_chunks_tool(user_id)
        else:
            result = await run_vector_tool(step["query"], user_id, use_hyde=True)
        
        yield {"type": "thought", "text": f"Hop {i+1}: {step['description']}"}
        retrieval_results.append(result)
    
    # 3. Critic
    critic_score, refined = await run_critic(question, "\n\n".join(retrieval_results))
    if critic_score < 0.40:
        extra = await run_vector_tool(refined, user_id, use_hyde=False)
        retrieval_results.append(extra)
    
    # 4. Synthesize
    answer = await run_synthesizer(question, "\n\n".join(retrieval_results))
    
    yield {"type": "answer", "answer": answer, ...}
```

**`asyncio.to_thread()`:** The Neo4j driver's `query()` method is synchronous (blocking). Calling it directly in an async function would block the entire FastAPI event loop, preventing other requests from being served. `asyncio.to_thread()` runs the blocking call in a thread pool executor, freeing the event loop while the database call completes.

---

### 5.3 Backend (server.js)

**JWT Flow:**
```
Register:  POST /auth/register → bcrypt.hash(password) → CREATE User in Neo4j → jwt.sign({id, email}) → return token
Login:     POST /auth/login    → MATCH User → bcrypt.compare(password, hash) → jwt.sign(...) → return token
Protected: GET /documents      → jwt.verify(token, secret) → set req.user → continue
```

**File Upload Flow:**
```
POST /upload (multipart/form-data)
  └── Multer saves file to uploads/{userId}/{timestamp}-{filename}
  └── MERGE Document{status: 'queued'} in Neo4j (immediate, so UI shows the doc)
  └── celeryClient.createTask('tasks.process_document').applyAsync([filePath, userId])
  └── Return 200 immediately (processing is async)
```

---

### 5.4 Frontend (App.js)

**Auth state:** `user` state is initialized from `localStorage.getItem('cg_user')`. If null, `<AuthModal>` is rendered. On login success, user is set in state AND persisted to localStorage so browser refresh keeps the user logged in.

**Document polling:** Once documents are loaded, if any have `status !== 'done'`, we set up a `setInterval(loadDocuments, 4000)` to poll every 4 seconds. The interval is cleared when all documents reach `done` status.

**Streaming query teardown:** The `EventSource` reference is stored in `useRef` so it persists across re-renders without triggering them. On component unmount (`useEffect` cleanup), the EventSource is explicitly closed to prevent memory leaks and dangling connections.

**ThoughtStream component:** Animates each step with CSS `@keyframes thought-slide-in` — a simple translateX + opacity transition. Steps are colored by type (planner=purple, critic=orange, synthesizer=green) via CSS class `.thought-step-{stepType}`.

---

## 6. Data Model

### Nodes

| Label | Properties | Description |
|---|---|---|
| `:User` | `id`, `email`, `username`, `passwordHash`, `createdAt` | Authentication |
| `:Document` | `name`, `originalName`, `user_id`, `status`, `chunksCount`, `entitiesCount`, `createdAt` | Uploaded file metadata |
| `:Chunk` | `id`, `text`, `embedding[384]`, `user_id`, `index` | Semantic text segment with vector |
| `:Person` | `name`, `user_id` | Extracted person entity |
| `:Organization` | `name`, `user_id` | Extracted organization |
| `:Project` | `name`, `user_id` | Extracted project |
| `:Technology` | `name`, `user_id` | Extracted technology |
| `:Concept` | `name`, `user_id` | Extracted abstract concept |
| `:Platform` | `name`, `user_id` | Extracted platform |

### Relationships

| Relationship | From → To | Description |
|---|---|---|
| `:HAS_CHUNK` | Document → Chunk | Document contains this text segment |
| `:LINKED_TO` | Chunk → Entity | This chunk mentions this entity |
| `:APPEARS_IN` | Entity → Chunk | This entity appears in this chunk |
| `:LEADS` | Person → Project | Dynamically extracted |
| `:WORKS_AT` | Person → Organization | Dynamically extracted |
| `:FOUNDED` | Person → Organization | Dynamically extracted |
| `... any type` | Any → Any | LLM-generated relationship types |

---

## 7. Security Design

- **Passwords** are hashed with bcrypt (work factor 10). Never stored in plain text.
- **JWTs** expire in 7 days. Signed with `JWT_SECRET` — tampering invalidates the signature.
- **Data isolation:** Every query engine query and every document query filters by `user_id`. Users cannot access each other's data.
- **File upload isolation:** Files are saved to `uploads/{userId}/` — each user has their own directory.
- **No LLM hallucination leak:** The synthesizer is instructed to state when information is missing, not invent it.

---

## 8. Performance Notes

| Operation | Typical Duration | Bottleneck |
|---|---|---|
| Document upload | < 1 second | Network I/O |
| Document processing | 60–120 seconds | Groq API calls (4 workers × N chunks × 2 LLM calls per chunk) |
| First query (cold) | 8–15 seconds | Multiple Groq API calls + Neo4j |
| Subsequent queries | 5–10 seconds | Groq API calls (Neo4j is cached) |
| Streaming first thought | < 2 seconds | PlannerAgent LLM call |
| Graph explorer load | < 1 second | Neo4j Cypher |

**Groq rate limits:** The free Groq tier has token-per-minute limits. When processing multiple documents simultaneously (4 Celery workers running), rate limit errors appear. The Groq client auto-retries with exponential backoff — processing continues but takes longer.

**Optimization opportunities (not yet implemented):**
- Cache embeddings for repeated queries (Redis)
- Batch entity extraction across multiple chunks
- Use LangGraph for the agent loop (more complex state management)
- Add a reranker (cross-encoder) between retrieval and synthesis
