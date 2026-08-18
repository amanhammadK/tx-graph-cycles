# fincrime-transformer

Financial crime detection with velocity checks, amount anomalies, and pattern matching

## Quick Start

```bash
pip install -r requirements.txt
cp .env.example .env
# Edit .env with your credentials
python inference.py
```


## Tools

- **analyze_transaction** — Score transaction for fraud risk
- **detect_patterns** — Detect suspicious patterns

## Docker

```bash
docker build -t fincrime-transformer .
docker run -p 8080:8080 --env-file .env fincrime-transformer
```

## Health Check

```bash
curl http://localhost:8080/health
```

## API

Connect via MCP protocol:
- **SSE endpoint:** `http://localhost:8080/sse`
- **Message endpoint:** `http://localhost:8080/message`

## License

MIT
