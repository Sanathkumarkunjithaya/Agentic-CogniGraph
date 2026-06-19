"""
CogniGraph v3 — Agentic Hybrid GraphRAG Query Engine
=====================================================
Techniques implemented:
  • Multi-hop ReAct planning loop  (plan → retrieve × N → critique → synthesize)
  • HyDE  – Hypothetical Document Embeddings for improved vector recall
  • CRAG  – Corrective RAG critic that gates context quality
  • SSE   – Server-Sent Events for real-time thought streaming to the UI
"""

import os
import json
import asyncio
from fastapi import FastAPI, HTTPException, Depends, Request
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from dotenv import load_dotenv
from typing import List, Optional
import jwt as pyjwt

from langchain_groq import ChatGroq
from langchain_huggingface import HuggingFaceEndpointEmbeddings
from langchain_neo4j import Neo4jGraph
from langchain_core.messages import HumanMessage

load_dotenv()

# ─── Config ──────────────────────────────────────────────────────────────────
GROQ_API_KEY   = os.environ.get("GROQ_API_KEY")
NEO4J_URI      = os.environ.get("NEO4J_URI",      "bolt://localhost:7687")
NEO4J_USERNAME = os.environ.get("NEO4J_USERNAME", "neo4j")
NEO4J_PASSWORD = os.environ.get("NEO4J_PASSWORD", "rootroot123")
JWT_SECRET     = os.environ.get("JWT_SECRET",     "cognigraph-dev-secret-key")

# ─── LLM / Embedding Clients ─────────────────────────────────────────────────
# Fast model for planning, critic, HyDE  (low latency, lower cost)
llm_fast  = ChatGroq(model="llama-3.1-8b-instant",    temperature=0, groq_api_key=GROQ_API_KEY)
# Smart model for Cypher generation and final synthesis
llm_smart = ChatGroq(model="llama-3.3-70b-versatile", temperature=0, groq_api_key=GROQ_API_KEY)
embeddings = HuggingFaceEndpointEmbeddings(model="sentence-transformers/all-MiniLM-L6-v2")
graph_db   = Neo4jGraph(url=NEO4J_URI, username=NEO4J_USERNAME, password=NEO4J_PASSWORD)

# ─── Auth ─────────────────────────────────────────────────────────────────────
security = HTTPBearer(auto_error=False)

def get_current_user(
    credentials: HTTPAuthorizationCredentials = Depends(security),
    token: Optional[str] = None,   # query-param fallback for EventSource (can't set headers)
):
    if credentials:
        try:
            return pyjwt.decode(credentials.credentials, JWT_SECRET, algorithms=["HS256"])
        except Exception:
            pass
    if token:
        try:
            return pyjwt.decode(token, JWT_SECRET, algorithms=["HS256"])
        except Exception:
            pass
    return {"id": "anonymous", "username": "anonymous"}


# ══════════════════════════════════════════════════════════════════════════════
# AGENT TOOLS
# ══════════════════════════════════════════════════════════════════════════════

async def run_planner(question: str) -> List[dict]:
    """
    PlannerAgent — ReAct-style: reasons about the question and emits a concrete
    retrieval plan (1-4 steps). Each step names the tool (graph or vector or chunks) and
    a targeted sub-query.
    """
    prompt = f"""You are a retrieval planning agent for a hybrid knowledge system (knowledge graph + vector store).

Tools available:
  graph  → relationships, people, orgs, who-does-what, connections, entity properties
  vector → concepts, risks, strategies, technical details, explanations (semantic search)
  chunks → fetch actual text content from all documents; use this for: "summarize documents",
           "what's in the documents", "give me a summary of each doc", "list document contents"

Rules: Create a focused retrieval plan (1-4 steps) to fully answer the question.
Each step should retrieve DIFFERENT information.

Question: {question}

Respond with ONLY valid JSON (no markdown fences):
{{"steps": [
  {{"tool": "graph",  "query": "<specific sub-query>", "description": "<what we are finding>"}},
  {{"tool": "vector", "query": "<specific sub-query>", "description": "<what we are finding>"}}
]}}"""

    try:
        resp = await llm_fast.ainvoke([HumanMessage(content=prompt)])
        content = resp.content.strip()
        if "```" in content:
            content = content.split("```")[1].replace("json", "").strip()
        data = json.loads(content)
        steps = data.get("steps", [])
        if steps:
            return steps
    except Exception:
        pass
    # Fallback: single vector search
    return [{"tool": "vector", "query": question, "description": "Direct knowledge search"}]


async def run_hyde_embed(query: str) -> list:
    """
    HyDE (Hypothetical Document Embeddings):
    Generates a synthetic 'ideal answer' paragraph and embeds it.
    Embedding a hypothesis instead of the bare question dramatically improves
    cosine similarity alignment with stored document chunks.
    """
    hyde_prompt = (
        f"Write a detailed, factual paragraph that would perfectly answer this question. "
        f"Be specific with names, numbers, and technical details.\n"
        f"Question: {query}\nParagraph:"
    )
    try:
        resp = await llm_fast.ainvoke([HumanMessage(content=hyde_prompt)])
        hypothesis = resp.content.strip()
    except Exception:
        hypothesis = query  # graceful fallback

    return await asyncio.to_thread(embeddings.embed_query, hypothesis)


async def run_graph_tool(query: str, user_id: str) -> str:
    """
    GraphAgent — Generates Cypher from NL, executes it, self-corrects once on
    failure. Returns JSON-serialised graph results.
    """
    schema = graph_db.schema

    def _generate(q: str, error_ctx: str = "") -> str:
        err_note = f"\n\nPrevious attempt FAILED:\n{error_ctx}\nFix the query.\n" if error_ctx else ""
        prompt = (
            f"You are a Neo4j Cypher expert.\nSchema:\n{schema}\n{err_note}"
            f"Rules:\n"
            f"- Filter ALL node variables by user_id = '{user_id}' in the WHERE clause\n"
            f"- Use toLower() for string comparisons\n"
            f"- Never query :Chunk nodes\n"
            f"- RETURN human-readable properties (name, label, type)\n"
            f"- Output ONLY raw Cypher, no markdown, no explanation\n\n"
            f"Question: {q}\nCypher:"
        )
        r = llm_smart.invoke([HumanMessage(content=prompt)])
        return r.content.strip().replace("```cypher", "").replace("```", "").strip()

    # First attempt
    cypher = await asyncio.to_thread(_generate, query)
    try:
        results = await asyncio.to_thread(graph_db.query, cypher)
        return json.dumps(results[:10]) if results else ""
    except Exception as e:
        # Self-correction pass
        cypher2 = await asyncio.to_thread(_generate, query, f"{cypher}\nError: {e}")
        try:
            results = await asyncio.to_thread(graph_db.query, cypher2)
            return json.dumps(results[:10]) if results else ""
        except Exception:
            return ""


async def run_vector_tool(query: str, user_id: str, use_hyde: bool = True) -> str:
    """
    VectorAgent — Semantic similarity search against the Neo4j vector index.
    Uses HyDE by default for higher recall on vague/summary queries.
    """
    embedding = await run_hyde_embed(query) if use_hyde else \
                await asyncio.to_thread(embeddings.embed_query, query)

    cypher = """
    CALL db.index.vector.queryNodes('chunk_embeddings', 8, $embedding)
    YIELD node, score
    WHERE node.user_id = $user_id AND score > 0.25
    RETURN node.text AS text, score
    ORDER BY score DESC
    LIMIT 4
    """
    try:
        results = await asyncio.to_thread(
            graph_db.query, cypher, {"embedding": embedding, "user_id": user_id}
        )
        if results:
            return "\n---\n".join(
                f"[similarity: {r['score']:.2f}]\n{r['text']}" for r in results
            )
        return ""
    except Exception:
        return ""


async def run_chunks_tool(user_id: str) -> str:
    """
    ChunksTool — Directly traverses Document→HAS_CHUNK→Chunk relationships in Neo4j.

    Returns actual document text content grouped by document name.
    Preferred over vector search for 'summarize all documents', 'what docs exist', and
    'give brief summary of each doc' queries, because HyDE-based semantic search generates
    abstract hypotheses that can match unrelated chunks. This tool bypasses embedding lookup
    entirely and retrieves ground-truth text from the graph.
    """
    cypher = """
    MATCH (d:Document {user_id: $user_id})-[:HAS_CHUNK]->(c:Chunk {user_id: $user_id})
    WHERE d.status = 'done'
    RETURN d.originalName AS docName, d.name AS docId, c.text AS text, c.index AS idx
    ORDER BY d.name, c.index
    LIMIT 40
    """
    try:
        results = await asyncio.to_thread(
            graph_db.query, cypher, {"user_id": user_id}
        )
        if not results:
            return ""

        # Group chunks by document name, preserving order
        doc_chunks: dict = {}
        for r in results:
            key = r.get("docName") or r.get("docId") or "Unknown"
            doc_chunks.setdefault(key, []).append(r.get("text", ""))

        parts = []
        for doc_name, chunks in doc_chunks.items():
            # First 3 chunks ≈ 600-800 chars of actual document content per doc
            excerpt = " ".join(chunks[:3])[:700].strip()
            parts.append(f"=== {doc_name} ===\n{excerpt}")

        return "\n\n".join(parts)
    except Exception:
        return ""


async def run_critic(question: str, context: str) -> tuple:
    """
    CriticAgent (CRAG — Corrective RAG):
    Scores retrieved context on a 0-1 scale. If score < 0.40 the pipeline
    triggers a supplementary search with a refined query suggested by the critic.
    Returns: (score: float, refined_query: str)
    """
    if not context.strip():
        return 0.0, question

    prompt = (
        f"Rate how well this context answers the question.\n\n"
        f"Question: {question}\n"
        f"Context (excerpt): {context[:700]}\n\n"
        f"Output ONLY valid JSON:\n"
        f'{{ "score": <0-10 integer>, "refined_query": "<better search query if score<5>" }}'
    )
    try:
        resp = await llm_fast.ainvoke([HumanMessage(content=prompt)])
        content = resp.content.strip()
        if "```" in content:
            content = content.split("```")[1].replace("json", "").strip()
        data = json.loads(content)
        score = min(max(float(data.get("score", 5)), 0), 10) / 10.0
        refined = data.get("refined_query", question) or question
        return score, refined
    except Exception:
        return 0.6, question  # default: pass through


async def run_synthesizer(question: str, context: str) -> str:
    """
    SynthesisAgent — Produces a grounded, well-structured final answer by
    combining all retrieved context from the multi-hop execution.
    """
    if not context.strip():
        return (
            "I couldn't find relevant information to answer your question. "
            "Please ensure your documents have been uploaded and processed."
        )
    prompt = (
        f"You are an expert analyst synthesizing information from multiple retrieval hops.\n"
        f"Answer the question using ONLY the provided context. Be specific and well-structured.\n"
        f"If context is insufficient for any part, explicitly state what is missing.\n\n"
        f"Question: {question}\n\n"
        f"Retrieved Context:\n{context}\n\n"
        f"Answer:"
    )
    resp = await llm_smart.ainvoke([HumanMessage(content=prompt)])
    return resp.content.strip()


# ══════════════════════════════════════════════════════════════════════════════
# AGENTIC RAG PIPELINE  (Multi-hop ReAct + HyDE + CRAG)
# ══════════════════════════════════════════════════════════════════════════════

async def agentic_rag_stream(question: str, user_id: str):
    """
    Async generator implementing the full Agentic RAG pipeline.

    Architecture:  PlannerAgent → ExecutorAgent (×N hops) → CriticAgent → SynthesisAgent

    Yields dicts:
      {"type": "thought", "step": str, "icon": str, "text": str}
      {"type": "plan",    "icon": str, "text": str, "steps": List[str]}
      {"type": "answer",  "answer": str, "strategy_used": str, "agents_called": List[str]}
    """
    retrieval_results: List[str] = []
    agents_called: List[str] = []

    # ── 1. PLANNER ──────────────────────────────────────────────────────────
    yield {"type": "thought", "step": "planner", "icon": "🤔",
           "text": "Planning multi-hop retrieval strategy..."}

    plan = await run_planner(question)
    agents_called.append("PlannerAgent")

    yield {"type": "plan", "icon": "📋",
           "text": f"Plan ready — {len(plan)} retrieval hop{'s' if len(plan) > 1 else ''}",
           "steps": [s.get("description", s.get("query", "?"))[:90] for s in plan]}

    # ── 2. EXECUTOR  (multi-hop, capped at 4) ───────────────────────────────
    for i, step in enumerate(plan[:4]):
        tool        = step.get("tool", "vector")
        query       = step.get("query", question)
        description = step.get("description", query)[:80]
        icon        = "🔗" if tool == "graph" else ("📚" if tool == "chunks" else "📄")

        yield {"type": "thought", "step": "executor", "icon": icon,
               "text": f"Hop {i + 1}: {description}"}

        if tool == "graph":
            result = await run_graph_tool(query, user_id)
            if "GraphAgent" not in agents_called:
                agents_called.append("GraphAgent")
        elif tool == "chunks":
            result = await run_chunks_tool(user_id)
            if "ChunksAgent" not in agents_called:
                agents_called.append("ChunksAgent")
        else:
            result = await run_vector_tool(query, user_id, use_hyde=True)
            if "VectorAgent" not in agents_called:
                agents_called.append("VectorAgent")

        if result:
            label = "Knowledge Graph" if tool == "graph" else "Semantic Search (HyDE)"
            retrieval_results.append(f"[Hop {i + 1} — {label}]\n{result}")

    # ── 3. CRITIC  (CRAG) ───────────────────────────────────────────────────
    yield {"type": "thought", "step": "critic", "icon": "🔎",
           "text": "Evaluating context quality (Corrective RAG)..."}

    combined            = "\n\n".join(retrieval_results)
    critic_score, refined = await run_critic(question, combined)
    agents_called.append("CriticAgent")

    if critic_score < 0.40:
        pct = int(critic_score * 100)
        yield {"type": "thought", "step": "critic", "icon": "⚠️",
               "text": f"Quality {pct}% — triggering corrective supplementary search"}
        extra = await run_vector_tool(refined, user_id, use_hyde=False)
        if extra:
            retrieval_results.append(f"[Supplementary — Corrective Search]\n{extra}")
    else:
        pct = int(critic_score * 100)
        yield {"type": "thought", "step": "critic", "icon": "✅",
               "text": f"Context quality {pct}% — sufficient for synthesis"}

    # ── 4. SYNTHESIZER ──────────────────────────────────────────────────────
    yield {"type": "thought", "step": "synthesizer", "icon": "✍️",
           "text": "Synthesizing final answer from all retrieval hops..."}

    agents_called.append("SynthesisAgent")
    answer = await run_synthesizer(question, "\n\n".join(retrieval_results))

    # Determine strategy label
    tools_used = {s.get("tool", "vector") for s in plan}
    strategy   = "hybrid" if len(tools_used) > 1 else next(iter(tools_used))

    yield {
        "type":           "answer",
        "answer":         answer,
        "strategy_used":  strategy,
        "agents_called":  agents_called,
    }


async def run_agent_full(question: str, user_id: str) -> dict:
    """Convenience wrapper: collects streaming events and returns the final answer dict."""
    async for event in agentic_rag_stream(question, user_id):
        if event["type"] == "answer":
            return event
    return {"answer": "Agent failed to produce an answer.", "strategy_used": "unknown", "agents_called": []}


# ══════════════════════════════════════════════════════════════════════════════
# FASTAPI  APP
# ══════════════════════════════════════════════════════════════════════════════

app = FastAPI(
    title="CogniGraph Agentic RAG API",
    description="Multi-hop ReAct + HyDE + CRAG — Production-grade Agentic GraphRAG",
    version="3.0.0",
)
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_credentials=True,
    allow_methods=["*"], allow_headers=["*"],
)


class QueryRequest(BaseModel):
    query: str


@app.post("/query")
async def query_endpoint(request: QueryRequest, user=Depends(get_current_user)):
    """Standard blocking query — runs the full agent and returns the result."""
    try:
        result = await run_agent_full(request.query, user.get("id", "anonymous"))
        return {
            "answer":        result.get("answer", ""),
            "strategy_used": result.get("strategy_used", "hybrid"),
            "agents_called": result.get("agents_called", []),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/query/stream")
async def query_stream_endpoint(
    q: str,
    request: Request,
    token: Optional[str] = None,
    user=Depends(get_current_user),
):
    """
    SSE streaming endpoint — emits agent thought steps in real-time.
    Accepts `token` as a query param so the browser's EventSource (which cannot
    set custom headers) can still authenticate.
    """
    resolved_user = user
    if user.get("id") == "anonymous" and token:
        try:
            resolved_user = pyjwt.decode(token, JWT_SECRET, algorithms=["HS256"])
        except Exception:
            pass

    async def event_generator():
        try:
            async for event in agentic_rag_stream(q, resolved_user.get("id", "anonymous")):
                if await request.is_disconnected():
                    break
                yield f"data: {json.dumps(event)}\n\n"
        except Exception as exc:
            yield f"data: {json.dumps({'type': 'error', 'text': str(exc)})}\n\n"
        finally:
            yield "data: [DONE]\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control":    "no-cache",
            "Connection":       "keep-alive",
            "X-Accel-Buffering":"no",   # disable nginx buffering
        },
    )


@app.get("/graph")
async def get_graph_data(user=Depends(get_current_user)):
    try:
        uid = user.get("id", "anonymous")
        nodes_r = graph_db.query(
            "MATCH (n) WHERE n.user_id = $uid AND NOT n:Chunk AND NOT n:Document "
            "RETURN id(n) AS id, labels(n) AS labels, n.name AS name LIMIT 200",
            params={"uid": uid})
        edges_r = graph_db.query(
            "MATCH (a)-[r]->(b) WHERE a.user_id = $uid AND b.user_id = $uid "
            "AND NOT a:Chunk AND NOT b:Chunk "
            "RETURN id(a) AS source, id(b) AS target, type(r) AS label LIMIT 500",
            params={"uid": uid})
        nodes = [{"id": str(n["id"]), "name": n["name"] or "?",
                  "label": n["labels"][0] if n["labels"] else "Node"}
                 for n in nodes_r if n["name"]]
        edges = [{"source": str(e["source"]), "target": str(e["target"]), "label": e["label"]}
                 for e in edges_r]
        return {"nodes": nodes, "edges": edges}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/documents")
async def list_documents(user=Depends(get_current_user)):
    try:
        uid = user.get("id", "anonymous")
        results = graph_db.query(
            "MATCH (d:Document {user_id: $uid}) "
            "RETURN d.name AS name, d.originalName AS originalName, d.status AS status, "
            "d.chunksCount AS chunks, d.entitiesCount AS entities LIMIT 50",
            params={"uid": uid})
        return [{"name": r["name"], "originalName": r["originalName"] or r["name"],
                 "status": r["status"] or "unknown",
                 "chunks": r["chunks"] or 0, "entities": r["entities"] or 0}
                for r in results]
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/")
def health():
    return {
        "status":     "CogniGraph Agentic RAG API — running",
        "version":    "3.0.0",
        "techniques": ["Multi-hop ReAct", "HyDE", "CRAG", "Self-correcting Cypher"],
    }
