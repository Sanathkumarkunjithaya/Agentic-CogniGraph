import React, { useState, useCallback, useEffect, useRef } from 'react';
import { useDropzone } from 'react-dropzone';
import ForceGraph2D from 'react-force-graph-2d';
import {
  Loader, File, UploadCloud, X, CheckCircle, AlertCircle, Clock,
  Search, Brain, Network, Zap, GitBranch, Database, ChevronRight,
  Sparkles, Globe, LogOut, User, History, Eye, RefreshCw,
  Activity, Layers, Filter, ArrowRight,
} from 'lucide-react';
import './App.css';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || 'http://localhost:3001';
const QUERY_URL   = process.env.REACT_APP_QUERY_URL   || 'http://localhost:5001';

const LABEL_COLORS = {
  Person: '#a78bfa', Organization: '#34d399', Project: '#60a5fa',
  Product: '#f472b6', Technology: '#fb923c', Concept: '#facc15',
  Material: '#94a3b8', Platform: '#2dd4bf', Document: '#f87171', default: '#8b5cf6',
};
const getLabelColor = l => LABEL_COLORS[l] || LABEL_COLORS.default;

// ─── Auth helpers ──────────────────────────────────────────────────────────
const getToken = () => localStorage.getItem('cg_token');
const getUser  = () => { try { return JSON.parse(localStorage.getItem('cg_user')); } catch { return null; } };
const authFetch = (url, opts = {}) => fetch(url, {
  ...opts,
  headers: { 'Content-Type': 'application/json', 'Authorization': `Bearer ${getToken()}`, ...(opts.headers || {}) },
});

// ─── Status Badge ──────────────────────────────────────────────────────────
const StatusBadge = ({ status }) => {
  const map = {
    queued:     { color: '#fb923c', icon: Clock,       label: 'Queued' },
    processing: { color: '#60a5fa', icon: Loader,      label: 'Processing' },
    done:       { color: '#34d399', icon: CheckCircle, label: 'Done' },
    default:    { color: '#94a3b8', icon: Clock,       label: status || 'Unknown' },
  };
  const { color, icon: Icon, label } = map[status] || map.default;
  return (
    <span className="status-badge" style={{ color, borderColor: `${color}44`, background: `${color}11` }}>
      <Icon size={11} className={status === 'processing' ? 'spin' : ''} />{label}
    </span>
  );
};

// ─── Agent Trace ──────────────────────────────────────────────────────────
const AgentTrace = ({ agents }) => {
  if (!agents?.length) return null;
  return (
    <div className="agent-trace">
      <span className="trace-label">Agents called:</span>
      {agents.map((a, i) => (
        <React.Fragment key={`${a}-${i}`}>
          <span className="trace-agent">{a}</span>
          {i < agents.length - 1 && <ChevronRight size={12} className="trace-arrow" />}
        </React.Fragment>
      ))}
    </div>
  );
};

// ─── Thought Stream ────────────────────────────────────────────────────────
const ThoughtStream = ({ steps, isQuerying }) => {
  const bottomRef = useRef(null);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: 'smooth' });
  }, [steps.length]);

  if (!steps.length && !isQuerying) return null;

  return (
    <div className="thought-stream">
      <div className="thought-stream-header">
        <Activity size={13} />
        <span>Agent Reasoning</span>
        {isQuerying && <div className="ts-pulse" />}
      </div>
      <div className="thought-steps">
        {steps.map((step, i) => (
          <div
            key={i}
            className={`thought-step thought-step-${step.step || 'thought'}`}
            style={{ animationDelay: `${i * 40}ms` }}
          >
            <span className="thought-icon">{step.icon}</span>
            <div className="thought-content">
              <span className="thought-text">{step.text}</span>
              {step.type === 'plan' && step.steps?.length > 0 && (
                <ul className="thought-plan-list">
                  {step.steps.map((s, j) => (
                    <li key={j}>
                      <ArrowRight size={9} className="plan-arrow" />
                      <span>{s}</span>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        ))}
        {isQuerying && (
          <div className="thought-step thought-typing">
            <span className="thought-icon">⋯</span>
            <div className="typing-dots"><span /><span /><span /></div>
          </div>
        )}
      </div>
      <div ref={bottomRef} />
    </div>
  );
};

// ─── Auth Modal ────────────────────────────────────────────────────────────
const AuthModal = ({ onAuth }) => {
  const [tab,     setTab]     = useState('login');
  const [form,    setForm]    = useState({ email: '', password: '', username: '' });
  const [loading, setLoading] = useState(false);
  const [error,   setError]   = useState('');

  const submit = async (e) => {
    e.preventDefault();
    setLoading(true); setError('');
    try {
      const url  = tab === 'login' ? `${BACKEND_URL}/auth/login` : `${BACKEND_URL}/auth/register`;
      const body = tab === 'login'
        ? { email: form.email, password: form.password }
        : { email: form.email, password: form.password, username: form.username };
      const res  = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || 'Auth failed');
      localStorage.setItem('cg_token', data.token);
      localStorage.setItem('cg_user',  JSON.stringify(data.user));
      onAuth(data.user);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="auth-overlay">
      <div className="auth-card">
        <div className="auth-logo">
          <div className="logo-icon"><Brain size={24} /></div>
          <div>
            <div className="logo-text">CogniGraph</div>
            <div className="auth-tagline">Agentic GraphRAG Platform</div>
          </div>
        </div>
        <div className="auth-tabs">
          <button className={tab === 'login'    ? 'active' : ''} onClick={() => setTab('login')}>Login</button>
          <button className={tab === 'register' ? 'active' : ''} onClick={() => setTab('register')}>Register</button>
        </div>
        <form onSubmit={submit} className="auth-form">
          {tab === 'register' && (
            <div className="form-group">
              <label>Username</label>
              <input type="text" placeholder="Your name" value={form.username}
                onChange={e => setForm(f => ({ ...f, username: e.target.value }))} required />
            </div>
          )}
          <div className="form-group">
            <label>Email</label>
            <input type="email" placeholder="you@example.com" value={form.email}
              onChange={e => setForm(f => ({ ...f, email: e.target.value }))} required />
          </div>
          <div className="form-group">
            <label>Password</label>
            <input type="password" placeholder="••••••••" value={form.password}
              onChange={e => setForm(f => ({ ...f, password: e.target.value }))} required />
          </div>
          {error && <div className="alert error"><AlertCircle size={14} />{error}</div>}
          <button type="submit" className="btn-primary" disabled={loading}>
            {loading ? <><Loader size={15} className="spin" />Please wait...</> : tab === 'login' ? 'Sign In' : 'Create Account'}
          </button>
        </form>
      </div>
    </div>
  );
};

// ══════════════════════════════════════════════════════════════════════════════
// MAIN APP
// ══════════════════════════════════════════════════════════════════════════════
const App = () => {
  const [user,      setUser]      = useState(getUser());
  const [activeTab, setActiveTab] = useState('upload');

  // Upload
  const [files,        setFiles]        = useState([]);
  const [documents,    setDocuments]    = useState([]);
  const [isUploading,  setIsUploading]  = useState(false);
  const [uploadError,  setUploadError]  = useState(null);

  // Query
  const [query,       setQuery]       = useState('');
  const [queryResult, setQueryResult] = useState(null);
  const [isQuerying,  setIsQuerying]  = useState(false);
  const [queryError,  setQueryError]  = useState(null);
  const [thoughtSteps,setThoughtSteps]= useState([]);
  const [showHistory, setShowHistory] = useState(false);
  const [history,     setHistory]     = useState(() => {
    try { return JSON.parse(localStorage.getItem(`cg_history_${getUser()?.id}`)) || []; } catch { return []; }
  });

  // Graph
  const [graphData,     setGraphData]     = useState({ nodes: [], links: [] });
  const [isLoadingGraph,setIsLoadingGraph]= useState(false);
  const [selectedNode,  setSelectedNode]  = useState(null);
  const fgRef  = useRef();
  const esRef  = useRef(null); // EventSource ref

  // ── Documents ──────────────────────────────────────────────────────────────
  const loadDocuments = useCallback(async () => {
    if (!user) return;
    try {
      const res = await authFetch(`${BACKEND_URL}/documents`);
      if (res.ok) setDocuments(await res.json());
    } catch {}
  }, [user]);

  useEffect(() => { loadDocuments(); }, [loadDocuments]);

  useEffect(() => {
    const hasProcessing = documents.some(d => d.status === 'queued' || d.status === 'processing');
    if (!hasProcessing) return;
    const timer = setInterval(loadDocuments, 4000);
    return () => clearInterval(timer);
  }, [documents, loadDocuments]);

  // ── Graph data ─────────────────────────────────────────────────────────────
  const fetchGraphData = useCallback(async () => {
    setIsLoadingGraph(true);
    try {
      const res = await authFetch(`${QUERY_URL}/graph`);
      if (!res.ok) throw new Error();
      const data = await res.json();
      setGraphData({
        nodes: data.nodes.map(n => ({ ...n, val: 4 })),
        links: data.edges.map(e => ({ source: e.source, target: e.target, label: e.label })),
      });
    } catch {} finally { setIsLoadingGraph(false); }
  }, []);

  useEffect(() => { if (activeTab === 'graph') fetchGraphData(); }, [activeTab, fetchGraphData]);

  // ── Dropzone ───────────────────────────────────────────────────────────────
  const { getRootProps, getInputProps, isDragActive } = useDropzone({
    onDrop: useCallback(accepted => setFiles(prev => [...prev, ...accepted]), []),
    accept: {
      'text/plain': ['.txt'], 'application/pdf': ['.pdf'],
      'application/vnd.openxmlformats-officedocument.wordprocessingml.document': ['.docx'],
    },
  });

  const handleUpload = async () => {
    if (!files.length) { setUploadError('Please add files first.'); return; }
    setIsUploading(true); setUploadError(null);
    await Promise.all(files.map(async file => {
      const fd = new FormData();
      fd.append('document', file);
      try {
        await fetch(`${BACKEND_URL}/upload`, {
          method: 'POST', body: fd,
          headers: { 'Authorization': `Bearer ${getToken()}` },
        });
      } catch {}
    }));
    setFiles([]);
    setIsUploading(false);
    setTimeout(loadDocuments, 1000);
  };

  // ── Streaming Query ────────────────────────────────────────────────────────
  const handleQuery = () => {
    if (!query.trim()) { setQueryError('Please enter a question.'); return; }

    // Close any existing stream
    if (esRef.current) { esRef.current.close(); esRef.current = null; }

    setIsQuerying(true);
    setQueryError(null);
    setQueryResult(null);
    setThoughtSteps([]);

    const token = getToken() || '';
    const url   = `${QUERY_URL}/query/stream?q=${encodeURIComponent(query)}&token=${encodeURIComponent(token)}`;
    const es    = new EventSource(url);
    esRef.current = es;

    es.onmessage = (e) => {
      if (e.data === '[DONE]') {
        es.close(); esRef.current = null;
        setIsQuerying(false);
        return;
      }
      let event;
      try { event = JSON.parse(e.data); } catch { return; }

      if (event.type === 'thought' || event.type === 'plan') {
        setThoughtSteps(prev => [...prev, event]);
      } else if (event.type === 'answer') {
        setQueryResult(event);
        const newHistory = [{ query, ...event, timestamp: Date.now() }, ...history].slice(0, 20);
        setHistory(newHistory);
        localStorage.setItem(`cg_history_${user?.id}`, JSON.stringify(newHistory));
      } else if (event.type === 'error') {
        setQueryError(event.text || 'Agent error');
        es.close(); esRef.current = null;
        setIsQuerying(false);
      }
    };

    es.onerror = () => {
      if (esRef.current) {
        setQueryError('Connection to agent failed. Please try again.');
        es.close(); esRef.current = null;
        setIsQuerying(false);
      }
    };
  };

  // cleanup on unmount
  useEffect(() => () => { if (esRef.current) esRef.current.close(); }, []);

  const logout = () => {
    if (esRef.current) esRef.current.close();
    localStorage.removeItem('cg_token');
    localStorage.removeItem('cg_user');
    setUser(null);
  };

  if (!user) return <AuthModal onAuth={setUser} />;

  const processingDocs = documents.filter(d => d.status !== 'done');
  const doneDocs       = documents.filter(d => d.status === 'done');

  return (
    <div className="app">
      {/* ── Header ── */}
      <header className="header">
        <div className="header-inner">
          <div className="logo">
            <div className="logo-icon"><Brain size={22} /></div>
            <span className="logo-text">CogniGraph</span>
            <span className="logo-badge">Agentic v3</span>
          </div>
          <nav className="nav">
            {[{ id: 'upload', icon: UploadCloud, label: 'Ingest'   },
              { id: 'query',  icon: Search,      label: 'Query'    },
              { id: 'graph',  icon: Network,     label: 'Explore'  },
            ].map(({ id, icon: Icon, label }) => (
              <button key={id} onClick={() => setActiveTab(id)}
                className={`nav-btn ${activeTab === id ? 'active' : ''}`}>
                <Icon size={15} />{label}
              </button>
            ))}
          </nav>
          <div className="user-menu">
            <div className="user-info">
              <div className="user-avatar"><User size={14} /></div>
              <span>{user.username}</span>
            </div>
            <button className="logout-btn" onClick={logout} title="Logout">
              <LogOut size={15} />
            </button>
          </div>
        </div>
      </header>

      <main className="main">
        {/* ── Stats Bar ── */}
        <div className="stats-bar">
          {[{ icon: Database,  label: 'Graph Nodes',    value: graphData.nodes.length || '—', color: '#a78bfa' },
            { icon: GitBranch, label: 'Relationships',  value: graphData.links.length || '—', color: '#34d399' },
            { icon: File,      label: 'Documents',      value: doneDocs.length,                color: '#60a5fa' },
            { icon: Layers,    label: 'Agents',         value: '4',                            color: '#fb923c' },
          ].map(({ icon: Icon, label, value, color }) => (
            <div key={label} className="stat-card">
              <div className="stat-icon" style={{ background: `${color}22`, color }}>
                <Icon size={18} />
              </div>
              <div>
                <div className="stat-value">{value}</div>
                <div className="stat-label">{label}</div>
              </div>
            </div>
          ))}
        </div>

        {/* ── Processing banner ── */}
        {processingDocs.length > 0 && (
          <div className="processing-banner">
            <Loader size={14} className="spin" />
            <span>{processingDocs.length} document(s) being processed — graph will update automatically</span>
          </div>
        )}

        {/* ══ UPLOAD TAB ══ */}
        {activeTab === 'upload' && (
          <div className="panel fade-in">
            <div className="panel-header">
              <UploadCloud size={20} className="panel-icon" />
              <div>
                <h2>Document Ingestion</h2>
                <p>Upload documents — processed via Semantic Chunking + Hybrid GraphRAG</p>
              </div>
            </div>

            <div {...getRootProps()} className={`dropzone ${isDragActive ? 'active' : ''}`}>
              <input {...getInputProps()} />
              <div className="dropzone-content">
                <div className="dropzone-icon"><UploadCloud size={36} /></div>
                <p className="dropzone-title">{isDragActive ? 'Drop here...' : 'Drag & drop documents'}</p>
                <p className="dropzone-sub">PDF, TXT, DOCX — semantically chunked + embedded + graph-linked</p>
                <button className="btn-secondary">Browse Files</button>
              </div>
            </div>

            {files.length > 0 && (
              <div className="file-list">
                <h3>Queued ({files.length})</h3>
                <ul>
                  {files.map(f => (
                    <li key={f.name} className="file-item">
                      <div className="file-info"><File size={14} /><span>{f.name}</span>
                        <span className="file-size">{(f.size / 1024).toFixed(1)} KB</span></div>
                      <button onClick={() => setFiles(files.filter(x => x.name !== f.name))} className="file-remove">
                        <X size={14} />
                      </button>
                    </li>
                  ))}
                </ul>
                <button onClick={handleUpload} disabled={isUploading} className="btn-primary">
                  {isUploading ? <><Loader size={15} className="spin" />Uploading...</> : <><Sparkles size={15} />Upload & Process</>}
                </button>
              </div>
            )}

            {uploadError && <div className="alert error"><AlertCircle size={14} />{uploadError}</div>}

            {documents.length > 0 && (
              <div className="doc-list">
                <div className="doc-list-header">
                  <h3>Your Documents ({documents.length})</h3>
                  <button className="btn-icon" onClick={loadDocuments}><RefreshCw size={14} /></button>
                </div>
                {documents.map((d, i) => (
                  <div key={i} className="doc-item">
                    <File size={15} />
                    <div className="doc-info">
                      <span className="doc-name">{d.originalName || d.name}</span>
                      {d.status === 'done' && (
                        <span className="doc-stats">{d.chunks} semantic chunks · {d.entities} entities</span>
                      )}
                    </div>
                    <StatusBadge status={d.status} />
                  </div>
                ))}
              </div>
            )}
          </div>
        )}

        {/* ══ QUERY TAB ══ */}
        {activeTab === 'query' && (
          <div className="panel fade-in">
            <div className="panel-header">
              <Brain size={20} className="panel-icon" />
              <div>
                <h2>Agentic RAG Query Engine</h2>
                <p>Multi-hop ReAct · HyDE retrieval · Corrective RAG (CRAG) · Real-time streaming</p>
              </div>
              <button className="btn-secondary ml-auto" onClick={() => setShowHistory(!showHistory)}>
                <History size={14} />{showHistory ? 'Hide' : 'History'}
              </button>
            </div>

            <div className="query-layout">
              <div className="query-main">
                <div className="query-box">
                  <textarea
                    id="query-input"
                    value={query}
                    onChange={e => setQuery(e.target.value)}
                    onKeyDown={e => { if (e.key === 'Enter' && e.metaKey) handleQuery(); }}
                    placeholder="Ask anything… e.g. 'Who leads Project Atlas and what are the risks?' or 'Compare the two projects'"
                    rows={4}
                  />
                  <button id="query-btn" onClick={handleQuery} disabled={isQuerying} className="btn-primary">
                    {isQuerying
                      ? <><Activity size={15} className="spin" />Agents reasoning...</>
                      : <><Brain size={15} />Ask Agents</>}
                  </button>
                </div>

                {queryError && <div className="alert error"><AlertCircle size={14} />{queryError}</div>}

                {/* ── Live Thought Stream ── */}
                <ThoughtStream steps={thoughtSteps} isQuerying={isQuerying} />

                {/* ── Final Answer ── */}
                {queryResult && (
                  <div className="result-box fade-in">
                    <div className="result-meta">
                      <span className={`strategy-pill ${queryResult.strategy_used}`}>
                        {queryResult.strategy_used === 'graph'  && <><GitBranch size={11} />Graph</>}
                        {queryResult.strategy_used === 'vector' && <><Globe size={11} />Vector</>}
                        {queryResult.strategy_used === 'hybrid' && <><Sparkles size={11} />Hybrid</>}
                      </span>
                      <AgentTrace agents={queryResult.agents_called} />
                    </div>
                    <div className="result-text">{queryResult.answer}</div>
                  </div>
                )}

                {/* ── Agent Architecture Grid ── */}
                <div className="agent-grid">
                  {[
                    { name: 'PlannerAgent',    color: '#a78bfa', icon: Zap,       desc: 'ReAct multi-hop retrieval planning' },
                    { name: 'GraphAgent',      color: '#60a5fa', icon: GitBranch, desc: 'Cypher gen + self-correction loop' },
                    { name: 'VectorAgent',     color: '#34d399', icon: Globe,     desc: 'HyDE-enhanced semantic search' },
                    { name: 'CriticAgent',     color: '#fb923c', icon: Filter,    desc: 'CRAG quality gating & re-retrieval' },
                    { name: 'SynthesisAgent',  color: '#f472b6', icon: Sparkles,  desc: 'Multi-context answer synthesis' },
                    { name: 'RouterAgent',     color: '#facc15', icon: Eye,       desc: 'Embedded in PlannerAgent logic' },
                  ].map(({ name, color, icon: Icon, desc }) => (
                    <div key={name} className="agent-card" style={{ borderColor: `${color}33` }}>
                      <Icon size={14} style={{ color }} />
                      <div>
                        <div className="agent-card-name" style={{ color }}>{name}</div>
                        <div className="agent-card-desc">{desc}</div>
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              {showHistory && (
                <div className="history-panel">
                  <h3>Query History</h3>
                  {history.length === 0
                    ? <p className="empty-history">No queries yet</p>
                    : history.map((h, i) => (
                      <div key={i} className="history-item"
                        onClick={() => { setQuery(h.query); setQueryResult(h); setThoughtSteps([]); }}>
                        <div className="history-query">{h.query}</div>
                        <div className="history-meta">
                          <span className={`strategy-pill ${h.strategy_used} sm`}>{h.strategy_used}</span>
                        </div>
                      </div>
                    ))}
                </div>
              )}
            </div>
          </div>
        )}

        {/* ══ GRAPH TAB ══ */}
        {activeTab === 'graph' && (
          <div className="panel graph-panel fade-in">
            <div className="panel-header">
              <Network size={20} className="panel-icon" />
              <div>
                <h2>Knowledge Graph Explorer</h2>
                <p>Your personal, isolated knowledge graph — {graphData.nodes.length} nodes, {graphData.links.length} relationships</p>
              </div>
              <button className="btn-secondary ml-auto" onClick={fetchGraphData} id="refresh-graph-btn">
                {isLoadingGraph ? <Loader size={14} className="spin" /> : <RefreshCw size={14} />} Refresh
              </button>
            </div>

            <div className="legend">
              {Object.entries(LABEL_COLORS).filter(([k]) => k !== 'default').map(([label, color]) => (
                <div key={label} className="legend-item">
                  <span className="legend-dot" style={{ background: color }} /><span>{label}</span>
                </div>
              ))}
            </div>

            {selectedNode && (
              <div className="node-detail">
                <div className="node-detail-icon"
                  style={{ background: `${getLabelColor(selectedNode.label)}33`, color: getLabelColor(selectedNode.label) }}>
                  <Database size={14} />
                </div>
                <div>
                  <div className="node-detail-name">{selectedNode.name}</div>
                  <div className="node-detail-label">{selectedNode.label}</div>
                </div>
                <button onClick={() => setSelectedNode(null)} className="node-detail-close"><X size={14} /></button>
              </div>
            )}

            <div className="graph-container">
              {isLoadingGraph ? (
                <div className="graph-loading"><Loader size={32} className="spin" /><p>Loading graph...</p></div>
              ) : graphData.nodes.length === 0 ? (
                <div className="graph-empty"><Network size={48} /><p>No graph data. Upload and process documents first!</p></div>
              ) : (
                <ForceGraph2D
                  ref={fgRef}
                  graphData={graphData}
                  nodeLabel={n  => `${n.label}: ${n.name}`}
                  nodeColor={n  => getLabelColor(n.label)}
                  nodeRelSize={6}
                  linkLabel={l  => l.label}
                  linkColor={() => 'rgba(139,92,246,0.35)'}
                  linkWidth={1.5}
                  linkDirectionalArrowLength={4}
                  linkDirectionalArrowRelPos={1}
                  backgroundColor="#0f0f1a"
                  onNodeClick={node => setSelectedNode(node)}
                  nodeCanvasObject={(node, ctx, gs) => {
                    ctx.beginPath();
                    ctx.arc(node.x, node.y, 6, 0, 2 * Math.PI);
                    ctx.fillStyle = getLabelColor(node.label);
                    ctx.fill();
                    ctx.strokeStyle = 'rgba(255,255,255,0.25)';
                    ctx.lineWidth = 1; ctx.stroke();
                    if (gs > 1.5) {
                      const fs = 11 / gs;
                      ctx.font = `${fs}px Inter, sans-serif`;
                      ctx.fillStyle = 'rgba(255,255,255,0.8)';
                      ctx.textAlign = 'center';
                      ctx.fillText(node.name || '', node.x, node.y + 11);
                    }
                  }}
                />
              )}
            </div>
          </div>
        )}
      </main>
    </div>
  );
};

export default App;
