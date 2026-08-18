interface Transaction {
  id: string;
  amount: number;
  timestamp: string;
  merchant: string;
  location?: string;
  cardId: string;
  ipAddress?: string;
}

interface FraudResult {
  transactionId: string;
  riskScore: number;
  riskLevel: "low" | "medium" | "high" | "critical";
  flags: string[];
  rules: RuleResult[];
}

interface RuleResult {
  ruleName: string;
  triggered: boolean;
  score: number;
  details: string;
}

export async function processItem(input: string, params: any = {}): Promise<any> {
  const parsed = JSON.parse(input);
  const { transaction, recentTransactions = [] } = parsed;
  if (!transaction || !transaction.amount || !transaction.timestamp) {
    throw new Error("transaction with amount and timestamp required");
  }
  const rules: RuleResult[] = [];
  rules.push(amountAnomalyRule(transaction, recentTransactions));
  rules.push(velocityRule(transaction, recentTransactions));
  rules.push(merchantPatternRule(transaction, recentTransactions));
  rules.push(timePatternRule(transaction, recentTransactions));
  rules.push(roundAmountRule(transaction));
  rules.push(internationalRule(transaction));
  rules.push(ipLocationRule(transaction));
  const triggeredRules = rules.filter(r => r.triggered);
  const riskScore = Math.min(100, triggeredRules.reduce((sum, r) => sum + r.score, 0));
  let riskLevel: FraudResult["riskLevel"] = "low";
  if (riskScore >= 70) riskLevel = "critical";
  else if (riskScore >= 50) riskLevel = "high";
  else if (riskScore >= 25) riskLevel = "medium";
  const flags = triggeredRules.map(r => r.ruleName);
  return {
    transactionId: transaction.id,
    riskScore,
    riskLevel,
    flags,
    rules,
    timestamp: new Date().toISOString()
  } as FraudResult;
}

function amountAnomalyRule(tx: Transaction, recent: Transaction[]): RuleResult {
  if (recent.length < 3) return { ruleName: "amount_anomaly", triggered: false, score: 0, details: "Insufficient history" };
  const amounts = recent.map(t => t.amount);
  const mean = amounts.reduce((a, b) => a + b, 0) / amounts.length;
  const std = Math.sqrt(amounts.reduce((s, v) => s + (v - mean) ** 2, 0) / amounts.length);
  const zScore = std === 0 ? 0 : (tx.amount - mean) / std;
  const triggered = zScore > 3 || tx.amount > mean * 3;
  return { ruleName: "amount_anomaly", triggered, score: triggered ? 30 : 0, details: `z=${zScore.toFixed(2)}, mean=${mean.toFixed(2)}, amount=${tx.amount}` };
}

function velocityRule(tx: Transaction, recent: Transaction[]): RuleResult {
  const txTime = new Date(tx.timestamp).getTime();
  const oneHourAgo = txTime - 3600000;
  const oneDayAgo = txTime - 86400000;
  const lastHour = recent.filter(t => new Date(t.timestamp).getTime() > oneHourAgo);
  const lastDay = recent.filter(t => new Date(t.timestamp).getTime() > oneDayAgo);
  const hourlyCount = lastHour.length;
  const dailyCount = lastDay.length;
  const dailyAmount = lastDay.reduce((s, t) => s + t.amount, 0) + tx.amount;
  const triggered = hourlyCount >= 5 || dailyCount >= 20 || dailyAmount > 10000;
  const score = hourlyCount >= 5 ? 25 : dailyCount >= 20 ? 20 : dailyAmount > 10000 ? 15 : 0;
  return { ruleName: "velocity", triggered, score, details: `hourly=${hourlyCount}, daily=${dailyCount}, daily_amount=${dailyAmount}` };
}

function merchantPatternRule(tx: Transaction, recent: Transaction[]): RuleResult {
  const merchantCounts: Record<string, number> = {};
  recent.forEach(t => { merchantCounts[t.merchant] = (merchantCounts[t.merchant] || 0) + 1; });
  const uniqueMerchants = Object.keys(merchantCounts).length;
  const sameMerchantCount = merchantCounts[tx.merchant] || 0;
  const triggered = sameMerchantCount >= 10 || uniqueMerchants >= 8;
  return { ruleName: "merchant_pattern", triggered, score: triggered ? 15 : 0, details: `unique_merchants=${uniqueMerchants}, same_merchant_count=${sameMerchantCount}` };
}

function timePatternRule(tx: Transaction, recent: Transaction[]): RuleResult {
  const hour = new Date(tx.timestamp).getHours();
  const isUnusual = hour >= 1 && hour <= 5;
  const recentUnusual = recent.filter(t => {
    const h = new Date(t.timestamp).getHours();
    return h >= 1 && h <= 5;
  }).length;
  const triggered = isUnusual && recentUnusual >= 3;
  return { ruleName: "time_pattern", triggered, score: triggered ? 10 : 0, details: `hour=${hour}, unusual_transactions=${recentUnusual}` };
}

function roundAmountRule(tx: Transaction): RuleResult {
  const isRound = tx.amount >= 100 && tx.amount % 100 === 0;
  return { ruleName: "round_amount", triggered: isRound, score: isRound ? 5 : 0, details: `amount=${tx.amount}` };
}

function internationalRule(tx: Transaction): RuleResult {
  const domesticLocations = ["US", "USA", "United States"];
  const isInternational = tx.location && !domesticLocations.includes(tx.location);
  return { ruleName: "international", triggered: !!isInternational, score: isInternational ? 10 : 0, details: `location=${tx.location || "unknown"}` };
}

function ipLocationRule(tx: Transaction): RuleResult {
  const triggered = !tx.ipAddress && !tx.location;
  return { ruleName: "missing_location_data", triggered, score: triggered ? 5 : 0, details: `ip=${tx.ipAddress || "missing"}, location=${tx.location || "missing"}` };
}
