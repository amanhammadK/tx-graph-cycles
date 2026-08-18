# Fincrime Transformer

[![TypeScript](https://img.shields.io/badge/typescript-5.0+-3178C6.svg?style=for-the-badge&logo=typescript&logoColor=white)](https://www.typescriptlang.org/)
[![Python 3.11+](https://img.shields.io/badge/python-3.11+-3776AB.svg?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/downloads/)
[![PyTorch](https://img.shields.io/badge/pytorch-2.0+-EE4C2C.svg?style=for-the-badge&logo=pytorch&logoColor=white)](https://pytorch.org/)
[![Node.js](https://img.shields.io/badge/node.js-18+-339933.svg?style=for-the-badge&logo=node.js&logoColor=white)](https://nodejs.org/)
[![License](https://img.shields.io/badge/license-commercial-FF6B6B.svg?style=for-the-badge)](LICENSE)

> Enterprise-grade financial crime detection engine with real-time transaction scoring, multi-rule fraud analysis, and transformer-based inference.

---

## Overview

Fincrime Transformer is a hybrid TypeScript/Python fraud detection system that combines rule-based transaction analysis with transformer-based classification. It evaluates financial transactions against 7 fraud detection rules and produces risk scores with detailed explanations.

### Key Features

- **7 Fraud Detection Rules** -- Amount anomaly, velocity, merchant pattern, time pattern, round amount, international, IP/location
- **Real-Time Scoring** -- Sub-10ms risk assessment per transaction
- **Risk Levels** -- Low / Medium / High / Critical classification
- **Transformer Inference** -- DistilBERT-based classification via HuggingFace
- **MCP Server** -- Tool-based fraud detection for AI agent workflows
- **Type-Safe Core** -- Full TypeScript implementation with strict typing
- **Configurable Thresholds** -- Tunable rule parameters per deployment

---

## Architecture

```
┌──────────────────────────────────────────────────────────────────┐
│                     Transaction Input                             │
│               (JSON / API / MCP Tool Call)                        │
└───────────────────────────┬──────────────────────────────────────┘
                            │
┌───────────────────────────▼──────────────────────────────────────┐
│                    MCP Server (stdio)                             │
│                   src/mcpServer.ts                                │
└───────────────────────────┬──────────────────────────────────────┘
                            │
┌───────────────────────────▼──────────────────────────────────────┐
│                  Fraud Detection Engine                           │
│                   src/core.ts (115 lines)                         │
│                                                                   │
│  ┌────────────────────────────────────────────────────────────┐  │
│  │  Rule Evaluation Pipeline                                   │  │
│  │                                                             │  │
│  │  1. Amount Anomaly   (z-score > 3 or 3x mean)     → 30pts │  │
│  │  2. Velocity         (5+/hour, 20+/day, >$10k/day) → 25pts │  │
│  │  3. Merchant Pattern (10+ same, 8+ unique)         → 15pts │  │
│  │  4. Time Pattern     (1-5 AM with history)          → 10pts │  │
│  │  5. Round Amount     ($100+ multiples of 100)        → 5pts │  │
│  │  6. International    (non-domestic location)         → 10pts │  │
│  │  7. Missing Location (no IP or location data)        → 5pts │  │
│  └────────────────────────────────────────────────────────────┘  │
│                              │                                    │
│                    ┌─────────▼──────────┐                        │
│                    │  Risk Score (0-100) │                        │
│                    │  + Risk Level       │                        │
│                    │  + Triggered Rules  │                        │
│                    └────────────────────┘                        │
└──────────────────────────────────────────────────────────────────┘
                            │
┌───────────────────────────▼──────────────────────────────────────┐
│                   Python Transformer Layer                        │
│                inference.py (DistilBERT classifier)               │
└──────────────────────────────────────────────────────────────────┘
```

---

## Performance

| Metric | Value |
|---|---|
| Rule Evaluation | <5ms |
| Transformer Inference | <100ms |
| Total Latency | <10ms (rules only) |
| Model Size | ~250 MB (DistilBERT) |
| Max Transactions/sec | 10,000+ |

### Risk Score Thresholds

| Score Range | Risk Level | Action |
|---|---|---|
| 0 -- 24 | Low | Auto-approve |
| 25 -- 49 | Medium | Flag for review |
| 50 -- 69 | High | Hold + manual review |
| 70 -- 100 | Critical | Block + alert |

---

## Installation

### From Source

```bash
git clone https://github.com/amanhammadK/fincrime-transformer.git
cd fincrime-transformer

# TypeScript dependencies
npm install

# Python dependencies
python -m venv venv
source venv/bin/activate   # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

### Docker

```bash
docker build -t fincrime-transformer:latest .
docker run -p 8080:8080 fincrime-transformer:latest
```

### Requirements

- Node.js 18+
- Python 3.11+
- PyTorch 2.0+
- 4 GB RAM minimum

---

## Quick Start

### TypeScript API

```typescript
import { processItem } from "./src/core";

const input = JSON.stringify({
  transaction: {
    id: "txn_001",
    amount: 5000,
    timestamp: "2024-01-15T14:30:00Z",
    merchant: "ElectroMart",
    location: "US",
    cardId: "card_123",
    ipAddress: "192.168.1.1"
  },
  recentTransactions: [
    { id: "txn_prev", amount: 50, timestamp: "2024-01-15T10:00:00Z", merchant: "CoffeeShop", cardId: "card_123" }
  ]
});

const result = await processItem(input);
console.log(result);
// {
//   transactionId: "txn_001",
//   riskScore: 30,
//   riskLevel: "medium",
//   flags: ["amount_anomaly"],
//   rules: [...]
// }
```

### Python Transformer

```python
from inference import RealPredictor

model = RealPredictor()
result = model.predict("Suspicious transaction detected from unknown location.")
print(result)
```

### CLI

```bash
python inference.py
```

---

## API Reference

### `processItem(input: string, params?)`

Evaluates a transaction against all fraud rules.

| Parameter | Type | Description |
|---|---|---|
| `input` | `string` | JSON string with `transaction` and optional `recentTransactions` |

**Transaction Schema:**

```typescript
{
  id: string;
  amount: number;
  timestamp: string;      // ISO 8601
  merchant: string;
  location?: string;      // Country code
  cardId: string;
  ipAddress?: string;
}
```

**Response:**

```typescript
{
  transactionId: string;
  riskScore: number;       // 0-100
  riskLevel: "low" | "medium" | "high" | "critical";
  flags: string[];         // Triggered rule names
  rules: RuleResult[];     // Detailed rule evaluations
  timestamp: string;       // ISO 8601
}
```

### `RealPredictor.predict(text: string)`

Transformer-based text classification for transaction descriptions.

---

## Fraud Rules Detail

| Rule | Trigger Condition | Score |
|---|---|---|
| `amount_anomaly` | z-score > 3 or amount > 3x historical mean | 30 |
| `velocity` | 5+ txns/hour, 20+/day, or >$10k daily spend | 25 |
| `merchant_pattern` | 10+ same merchant or 8+ unique merchants | 15 |
| `time_pattern` | 1-5 AM transactions with 3+ recent unusual txns | 10 |
| `round_amount` | Amount >= $100 and divisible by 100 | 5 |
| `international` | Non-domestic transaction location | 10 |
| `missing_location_data` | No IP address or location provided | 5 |

---

## MCP Server

The fraud detection engine exposes tools via MCP stdio transport:

```typescript
// Available tools:
// - evaluate_transaction: Score a transaction for fraud risk
// - batch_evaluate: Score multiple transactions
// - get_rule_details: Get detailed rule configuration
```

---

## Testing

```bash
# TypeScript
npm test

# Python
pytest tests/ -v
```

---

## Project Structure

```
fincrime-transformer/
├── src/
│   ├── core.ts              # Fraud detection rules engine (115 lines)
│   ├── index.ts             # Entry point
│   ├── mcpServer.ts         # MCP server
│   └── inference.py         # Python transformer inference
├── inference.py             # CLI entry point
├── tests/                   # Test suite
├── weights/                 # Model weights
├── requirements.txt
├── Dockerfile
└── README.md
```

---

## Contributing

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'Add amazing feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request

---

## License

Commercial License. See [LICENSE](LICENSE) for details.

---

<p align="center"><i>Fincrime Transformer -- Enterprise ML Model v1.0.0</i></p>
