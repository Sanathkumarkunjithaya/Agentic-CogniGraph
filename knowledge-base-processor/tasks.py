"""
CogniGraph v3 — Hybrid Document Processor
==========================================
Improvements over v2:
  • Semantic chunking  — uses sentence embeddings + cosine similarity to detect
    topic boundaries instead of fixed-size character windows. Produces chunks
    that are semantically coherent, which yields higher-quality embeddings.
  • Entity-linked chunks — explicit LINKED_TO edges from Chunk → Entity nodes,
    making the graph traversable bidirectionally during multi-hop retrieval.
"""

import os
import re
import json
import string
import numpy as np
from dotenv import load_dotenv
from celery import Celery
from sentence_transformers import SentenceTransformer

from langchain_groq import ChatGroq
from langchain_huggingface import HuggingFaceEndpointEmbeddings
from langchain_core.messages import HumanMessage
from langchain_core.documents import Document
from langchain_community.document_loaders import PyPDFLoader, TextLoader, Docx2txtLoader
from langchain_neo4j import Neo4jGraph

load_dotenv()

GROQ_API_KEY   = os.environ.get("GROQ_API_KEY")
NEO4J_URI      = os.environ.get("NEO4J_URI",      "bolt://localhost:7687")
NEO4J_USERNAME = os.environ.get("NEO4J_USERNAME", "neo4j")
NEO4J_PASSWORD = os.environ.get("NEO4J_PASSWORD", "rootroot123")
REDIS_URL      = os.environ.get("REDIS_URL",      "redis://localhost:6379/0")

celery_app = Celery("tasks", broker=REDIS_URL)

llm = ChatGroq(
    model="llama-3.1-8b-instant",
    temperature=0,
    groq_api_key=GROQ_API_KEY,
    model_kwargs={"response_format": {"type": "json_object"}},
)
embeddings = HuggingFaceEndpointEmbeddings(model="sentence-transformers/all-MiniLM-L6-v2")

# ─── Lazy-loaded local sentence model (for semantic chunking only) ────────────
# We load it locally to avoid N API calls per sentence.
_local_model: SentenceTransformer | None = None

def get_local_model() -> SentenceTransformer:
    global _local_model
    if _local_model is None:
        _local_model = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")
    return _local_model


def get_graph():
    return Neo4jGraph(url=NEO4J_URI, username=NEO4J_USERNAME, password=NEO4J_PASSWORD)


def init_vector_index(graph: Neo4jGraph):
    graph.query("""
    CREATE VECTOR INDEX chunk_embeddings IF NOT EXISTS
    FOR (c:Chunk) ON (c.embedding)
    OPTIONS {indexConfig: {`vector.dimensions`: 384, `vector.similarity_function`: 'cosine'}}
    """)


# ══════════════════════════════════════════════════════════════════════════════
# SEMANTIC CHUNKER
# ══════════════════════════════════════════════════════════════════════════════

def semantic_chunk(
    text: str,
    similarity_threshold: float = 0.45,
    max_chunk_chars: int = 1200,
    min_chunk_chars: int = 80,
) -> list[str]:
    """
    Split text into semantically coherent chunks.

    Algorithm:
      1. Split text into sentences (regex-based).
      2. Encode all sentences locally with sentence-transformers (one batch call).
      3. Compute cosine similarity between consecutive sentence embeddings.
      4. Start a new chunk when similarity drops below `similarity_threshold`
         OR the current chunk exceeds `max_chunk_chars`.
      5. Merge chunks that are shorter than `min_chunk_chars` into the previous.

    This produces chunks that respect topic boundaries, leading to embeddings
    that are semantically tight rather than arbitrary slices.
    """
    # Sentence splitting: split on . ! ? followed by whitespace
    raw_sentences = re.split(r"(?<=[.!?])\s+", text)
    sentences = [s.strip() for s in raw_sentences if s.strip() and len(s.strip()) > 10]

    if not sentences:
        return [text] if text.strip() else []
    if len(sentences) <= 2:
        return [text]

    # Batch encode locally (single model.encode call — fast)
    model = get_local_model()
    vecs = model.encode(sentences, batch_size=32, show_progress_bar=False, normalize_embeddings=True)

    chunks: list[str] = []
    current: list[str] = [sentences[0]]
    current_len: int = len(sentences[0])

    for i in range(1, len(sentences)):
        # Cosine similarity: since embeddings are L2-normalised, dot product == cosine sim
        sim = float(np.dot(vecs[i - 1], vecs[i]))

        if sim < similarity_threshold or current_len + len(sentences[i]) > max_chunk_chars:
            # Flush current chunk
            chunk_text = " ".join(current)
            if len(chunk_text) >= min_chunk_chars:
                chunks.append(chunk_text)
            elif chunks:
                # Merge tiny chunk into previous
                chunks[-1] = chunks[-1] + " " + chunk_text
            current = [sentences[i]]
            current_len = len(sentences[i])
        else:
            current.append(sentences[i])
            current_len += len(sentences[i])

    # Last chunk
    if current:
        chunk_text = " ".join(current)
        if len(chunk_text) >= min_chunk_chars:
            chunks.append(chunk_text)
        elif chunks:
            chunks[-1] = chunks[-1] + " " + chunk_text

    return chunks if chunks else [text]


# ══════════════════════════════════════════════════════════════════════════════
# ENTITY / RELATIONSHIP EXTRACTION
# ══════════════════════════════════════════════════════════════════════════════

NODE_EXTRACTION_PROMPT = (
    'From the text, identify key entities (Person, Organization, Project, Product, Technology, Concept, Platform).\n'
    'Output ONLY valid JSON: {{"nodes": [{{"name": "...", "label": "..."}}]}}\n'
    'Text: "{text}"'
)

RELATIONSHIP_EXTRACTION_PROMPT = (
    "From the text, identify relationships between these entities: {entities}\n"
    "Relationship type must be ALL_CAPS_UNDERSCORE (e.g. FOUNDED, LEADS, WORKS_AT).\n"
    "Output ONLY valid JSON: {{\"relationships\": [{{\"source\": \"...\", \"target\": \"...\", \"type\": \"...\"}}]}}\n"
    "Text: \"{text}\""
)


def extract_and_store(
    chunk_text: str,
    chunk_id: str,
    document_name: str,
    chunk_index: int,
    user_id: str,
    graph: Neo4jGraph,
) -> int:
    """
    Embed chunk, store in Neo4j, extract entities + relationships.
    Returns number of entities stored.
    """
    print(f"  Chunk {chunk_index} ({len(chunk_text)} chars)...")

    # ── Vector embedding ──────────────────────────────────────────────────────
    embedding_vector = embeddings.embed_query(chunk_text)

    graph.query("""
    MERGE (d:Document {name: $doc_name})
    SET d.user_id = $user_id, d.status = 'processing'
    MERGE (c:Chunk {id: $chunk_id})
    SET c.text = $text, c.embedding = $embedding, c.user_id = $user_id, c.index = $index
    MERGE (d)-[:HAS_CHUNK]->(c)
    """, params={
        "doc_name": document_name, "user_id": user_id,
        "chunk_id": chunk_id, "text": chunk_text,
        "embedding": embedding_vector, "index": chunk_index,
    })

    # ── Entity extraction ─────────────────────────────────────────────────────
    try:
        node_resp = llm.invoke([HumanMessage(content=NODE_EXTRACTION_PROMPT.format(text=chunk_text))])
        nodes = json.loads(node_resp.content).get("nodes", [])
    except Exception:
        nodes = []

    entity_names: list[str] = []
    for node in nodes:
        name  = node.get("name", "").lower().strip(string.punctuation + " ")
        label = node.get("label", "Concept")
        if name and len(name) > 1:
            entity_names.append(name)
            graph.query(f"""
            MERGE (n:`{label}` {{name: $name}})
            SET n.user_id = $user_id
            WITH n MATCH (c:Chunk {{id: $chunk_id}})
            MERGE (n)-[:APPEARS_IN]->(c)
            MERGE (c)-[:LINKED_TO]->(n)
            """, params={"name": name, "user_id": user_id, "chunk_id": chunk_id})

    # ── Relationship extraction ───────────────────────────────────────────────
    if entity_names:
        try:
            rel_resp = llm.invoke([HumanMessage(content=RELATIONSHIP_EXTRACTION_PROMPT.format(
                text=chunk_text, entities=json.dumps(entity_names)
            ))])
            relationships = json.loads(rel_resp.content).get("relationships", [])
        except Exception:
            relationships = []

        for rel in relationships:
            src      = rel.get("source", "").lower().strip(string.punctuation + " ")
            tgt      = rel.get("target", "").lower().strip(string.punctuation + " ")
            rel_type = rel.get("type", "RELATED_TO").upper().replace(" ", "_")
            if src and tgt:
                graph.query(f"""
                MATCH (a {{name: $src}}), (b {{name: $tgt}})
                WHERE a.user_id = $user_id AND b.user_id = $user_id
                MERGE (a)-[r:`{rel_type}`]->(b)
                """, params={"src": src, "tgt": tgt, "user_id": user_id})

    return len(entity_names)


# ══════════════════════════════════════════════════════════════════════════════
# DOCUMENT LOADER
# ══════════════════════════════════════════════════════════════════════════════

def load_document(filepath: str) -> list[Document]:
    _, ext = os.path.splitext(filepath)
    loaders = {".txt": TextLoader, ".pdf": PyPDFLoader, ".docx": Docx2txtLoader}
    loader_cls = loaders.get(ext.lower())
    if not loader_cls:
        return []
    try:
        return loader_cls(filepath, encoding="utf-8").load() if ext == ".txt" else loader_cls(filepath).load()
    except Exception:
        try:
            return loader_cls(filepath).load()
        except Exception:
            return []


# ══════════════════════════════════════════════════════════════════════════════
# CELERY TASK
# ══════════════════════════════════════════════════════════════════════════════

@celery_app.task(name="tasks.process_document")
def process_document(filepath: str, user_id: str = "default"):
    print(f"\n=== Processing: {filepath} (user: {user_id}) ===")
    graph = get_graph()
    init_vector_index(graph)

    raw_docs = load_document(filepath)
    if not raw_docs:
        print("ERROR: Failed to load document")
        return

    document_name = os.path.basename(filepath)

    # ── Semantic chunking ─────────────────────────────────────────────────────
    print("  Running semantic chunker...")
    all_chunks: list[str] = []
    for doc in raw_docs:
        semantic_chunks = semantic_chunk(doc.page_content)
        all_chunks.extend(semantic_chunks)

    print(f"  Produced {len(all_chunks)} semantic chunks (vs fixed ~{len(''.join(d.page_content for d in raw_docs)) // 1000} fixed chunks)")

    # ── Store & extract ───────────────────────────────────────────────────────
    total_entities = 0
    for i, chunk_text in enumerate(all_chunks):
        chunk_id = f"{document_name}_chunk_{i}"
        total_entities += extract_and_store(chunk_text, chunk_id, document_name, i, user_id, graph)

    # ── Mark complete ─────────────────────────────────────────────────────────
    graph.query("""
    MATCH (d:Document {name: $name, user_id: $user_id})
    SET d.status = 'done', d.chunksCount = $chunks, d.entitiesCount = $entities
    """, params={
        "name": document_name, "user_id": user_id,
        "chunks": len(all_chunks), "entities": total_entities,
    })

    print(f"=== Done: {len(all_chunks)} semantic chunks, {total_entities} entities ===")
    return f"Processed {len(all_chunks)} semantic chunks, {total_entities} entities"
