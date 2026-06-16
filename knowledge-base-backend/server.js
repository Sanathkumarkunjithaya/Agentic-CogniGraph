const express = require('express');
const multer = require('multer');
const cors = require('cors');
const fs = require('fs');
const path = require('path');
const bcrypt = require('bcryptjs');
const jwt = require('jsonwebtoken');
const neo4j = require('neo4j-driver');
const { v4: uuidv4 } = require('uuid');
const celery = require('celery-node');

const REDIS_URL = process.env.REDIS_URL || 'redis://localhost:6379/0';
const NEO4J_URI = process.env.NEO4J_URI || 'bolt://localhost:7687';
const NEO4J_USER = process.env.NEO4J_USERNAME || 'neo4j';
const NEO4J_PASS = process.env.NEO4J_PASSWORD || 'rootroot123';
const JWT_SECRET = process.env.JWT_SECRET || 'cognigraph-dev-secret-key';

const celeryClient = celery.createClient(REDIS_URL, REDIS_URL);
const driver = neo4j.driver(NEO4J_URI, neo4j.auth.basic(NEO4J_USER, NEO4J_PASS));

// Neo4j returns integers as {low, high} objects — convert to plain JS numbers
const toNum = (val) => {
  if (val === null || val === undefined) return 0;
  if (typeof val === 'object' && 'low' in val) return val.low + val.high * 0x100000000;
  return Number(val);
};

const app = express();
const port = 3001;

app.use(cors());
app.use(express.json());

// --- JWT Middleware ---
const authenticate = (req, res, next) => {
  const auth = req.headers.authorization;
  if (!auth || !auth.startsWith('Bearer '))
    return res.status(401).json({ error: 'No token provided' });
  try {
    req.user = jwt.verify(auth.split(' ')[1], JWT_SECRET);
    next();
  } catch {
    res.status(401).json({ error: 'Invalid or expired token' });
  }
};

// --- Neo4j Helper ---
const runQuery = async (cypher, params = {}) => {
  const session = driver.session();
  try {
    const result = await session.run(cypher, params);
    return result.records;
  } finally {
    await session.close();
  }
};

// --- Auth Routes ---
app.post('/auth/register', async (req, res) => {
  const { email, username, password } = req.body;
  if (!email || !username || !password)
    return res.status(400).json({ error: 'All fields are required' });

  try {
    const existing = await runQuery('MATCH (u:User {email: $email}) RETURN u', { email });
    if (existing.length > 0)
      return res.status(409).json({ error: 'Email already registered' });

    const passwordHash = await bcrypt.hash(password, 10);
    const userId = uuidv4();
    await runQuery(
      'CREATE (u:User {id: $id, email: $email, username: $username, passwordHash: $passwordHash, createdAt: datetime()})',
      { id: userId, email, username, passwordHash }
    );

    const token = jwt.sign({ id: userId, email, username }, JWT_SECRET, { expiresIn: '7d' });
    res.json({ token, user: { id: userId, email, username } });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

app.post('/auth/login', async (req, res) => {
  const { email, password } = req.body;
  if (!email || !password)
    return res.status(400).json({ error: 'Email and password required' });

  try {
    const records = await runQuery('MATCH (u:User {email: $email}) RETURN u', { email });
    if (records.length === 0)
      return res.status(401).json({ error: 'Invalid email or password' });

    const user = records[0].get('u').properties;
    const valid = await bcrypt.compare(password, user.passwordHash);
    if (!valid)
      return res.status(401).json({ error: 'Invalid email or password' });

    const token = jwt.sign(
      { id: user.id, email: user.email, username: user.username },
      JWT_SECRET,
      { expiresIn: '7d' }
    );
    res.json({ token, user: { id: user.id, email: user.email, username: user.username } });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// --- File Upload ---
const storage = multer.diskStorage({
  destination: (req, file, cb) => {
    const dir = `uploads/${req.user.id}`;
    if (!fs.existsSync(dir)) fs.mkdirSync(dir, { recursive: true });
    cb(null, dir);
  },
  filename: (req, file, cb) => cb(null, `${Date.now()}-${file.originalname}`)
});
const upload = multer({ storage });

app.post('/upload', authenticate, upload.single('document'), async (req, res) => {
  if (!req.file) return res.status(400).json({ error: 'No file uploaded' });

  const filePath = path.resolve(req.file.path);
  const docName = req.file.filename;
  const userId = req.user.id;

  try {
    // Create a Document node immediately with "queued" status
    await runQuery(
      `MERGE (d:Document {name: $name})
       SET d.user_id = $userId, d.status = 'queued', d.originalName = $originalName,
           d.createdAt = datetime(), d.chunksCount = 0, d.entitiesCount = 0`,
      { name: docName, userId, originalName: req.file.originalname }
    );

    // Enqueue Celery task with user_id
    const task = celeryClient.createTask('tasks.process_document');
    task.applyAsync([filePath, userId]);

    console.log(`Queued processing for: ${docName} (user: ${userId})`);
    res.json({ message: 'File uploaded and queued', filename: docName, originalName: req.file.originalname });
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

// --- Document Status ---
app.get('/documents', authenticate, async (req, res) => {
  try {
    const records = await runQuery(
      `MATCH (d:Document {user_id: $userId})
       RETURN d.name AS name, d.originalName AS originalName, d.status AS status,
              d.chunksCount AS chunks, d.entitiesCount AS entities, d.createdAt AS createdAt
       ORDER BY d.createdAt DESC`,
      { userId: req.user.id }
    );
    const docs = records.map(r => ({
      name: r.get('name'),
      originalName: r.get('originalName') || r.get('name'),
      status: r.get('status'),
      chunks: toNum(r.get('chunks')),
      entities: toNum(r.get('entities')),
    }));
    res.json(docs);
  } catch (err) {
    res.status(500).json({ error: err.message });
  }
});

app.get('/', (req, res) => res.json({ status: 'CogniGraph Backend is running!' }));

app.listen(port, () => {
  console.log(`Backend running at http://localhost:${port}`);
});

process.on('exit', () => driver.close());
