import math
import statistics
from datetime import datetime, timedelta
from collections import defaultdict


class FraudScoringEngine:
    def __init__(self):
        self.velocity_window = []
        self.transaction_history = []
        self.device_history = {}
        self.geographic_history = {}
        self.rule_weights = {
            "velocity_hour": 0.15,
            "velocity_day": 0.12,
            "amount_unusual": 0.10,
            "amount_round": 0.05,
            "amount_limit": 0.12,
            "structuring": 0.15,
            "rapid_movement": 0.10,
            "time_anomaly": 0.08,
            "geo_impossible": 0.10,
            "device_change": 0.08,
            "circular_transaction": 0.12,
            "mule_pattern": 0.10
        }
        self.thresholds = {
            "velocity_hour_limit": 10,
            "velocity_day_limit": 50,
            "amount_unusual_multiplier": 3.0,
            "amount_round_threshold": 0.95,
            "structuring_window_minutes": 60,
            "structuring_threshold_ratio": 0.9,
            "rapid_movement_minutes": 30,
            "time_anomaly_start_hour": 2,
            "time_anomaly_end_hour": 5,
            "geo_impossible_speed_kmh": 900,
            "circular_chain_length": 4,
            "mule_min_counterparties": 5
        }

    def _parse_timestamp(self, ts):
        if isinstance(ts, datetime):
            return ts
        if isinstance(ts, str):
            for fmt in ["%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%SZ"]:
                try:
                    return datetime.strptime(ts, fmt)
                except ValueError:
                    continue
            return datetime.now()
        return datetime.now()

    def _haversine_distance(self, lat1, lon1, lat2, lon2):
        R = 6371
        lat1_r = math.radians(lat1)
        lat2_r = math.radians(lat2)
        dlat = math.radians(lat2 - lat1)
        dlon = math.radians(lon2 - lon1)
        a = math.sin(dlat/2)**2 + math.cos(lat1_r) * math.cos(lat2_r) * math.sin(dlon/2)**2
        c = 2 * math.asin(math.sqrt(a))
        return R * c

    def _check_velocity_rules(self, transaction, current_time):
        triggered = []
        self.velocity_window.append(transaction)
        cutoff_hour = current_time - timedelta(hours=1)
        cutoff_day = current_time - timedelta(days=1)
        recent_hour = [t for t in self.velocity_window
                       if self._parse_timestamp(t.get("timestamp", "")) >= cutoff_hour]
        recent_day = [t for t in self.velocity_window
                      if self._parse_timestamp(t.get("timestamp", "")) >= cutoff_day]
        self.velocity_window = [t for t in self.velocity_window
                                if self._parse_timestamp(t.get("timestamp", "")) >= cutoff_day]
        if len(recent_hour) > self.thresholds["velocity_hour_limit"]:
            confidence = min(1.0, len(recent_hour) / (self.thresholds["velocity_hour_limit"] * 2))
            triggered.append({
                "rule": "velocity_hour",
                "description": f"{len(recent_hour)} transactions in last hour (limit: {self.thresholds['velocity_hour_limit']})",
                "confidence": confidence,
                "severity": "high" if len(recent_hour) > self.thresholds["velocity_hour_limit"] * 1.5 else "medium"
            })
        if len(recent_day) > self.thresholds["velocity_day_limit"]:
            confidence = min(1.0, len(recent_day) / (self.thresholds["velocity_day_limit"] * 2))
            triggered.append({
                "rule": "velocity_day",
                "description": f"{len(recent_day)} transactions in last 24h (limit: {self.thresholds['velocity_day_limit']})",
                "confidence": confidence,
                "severity": "high" if len(recent_day) > self.thresholds["velocity_day_limit"] * 1.5 else "medium"
            })
        return triggered

    def _check_amount_rules(self, transaction):
        triggered = []
        amount = transaction.get("amount", 0)
        account_id = transaction.get("account_id", "")
        account_history = [t.get("amount", 0) for t in self.transaction_history
                           if t.get("account_id") == account_id]
        if len(account_history) >= 5:
            mean_amount = statistics.mean(account_history)
            stdev_amount = statistics.stdev(account_history) if len(account_history) > 1 else mean_amount * 0.1
            if stdev_amount > 0 and abs(amount - mean_amount) > self.thresholds["amount_unusual_multiplier"] * stdev_amount:
                z_score = abs(amount - mean_amount) / stdev_amount
                confidence = min(1.0, z_score / (self.thresholds["amount_unusual_multiplier"] * 2))
                triggered.append({
                    "rule": "amount_unusual",
                    "description": f"Amount ${amount:.2f} is {z_score:.1f} std devs from mean ${mean_amount:.2f}",
                    "confidence": confidence,
                    "severity": "high" if z_score > 5 else "medium"
                })
        if amount > 0:
            is_round = (amount % 100 == 0) or (amount % 1000 == 0) or (amount % 10000 == 0)
            if is_round and amount >= 1000:
                confidence = 0.3 + (0.4 if amount >= 10000 else 0)
                triggered.append({
                    "rule": "amount_round",
                    "description": f"Round number amount: ${amount:.2f}",
                    "confidence": confidence,
                    "severity": "low"
                })
        if amount > 10000:
            confidence = min(1.0, (amount - 10000) / 10000)
            triggered.append({
                "rule": "amount_limit",
                "description": f"Amount ${amount:.2f} exceeds $10,000 threshold",
                "confidence": confidence,
                "severity": "high"
            })
        return triggered

    def _check_structuring(self, transaction):
        triggered = []
        account_id = transaction.get("account_id", "")
        current_time = self._parse_timestamp(transaction.get("timestamp", ""))
        window_start = current_time - timedelta(minutes=self.thresholds["structuring_window_minutes"])
        recent_txns = [
            t for t in self.transaction_history
            if t.get("account_id") == account_id
            and self._parse_timestamp(t.get("timestamp", "")) >= window_start
        ]
        if len(recent_txns) >= 3:
            amounts = [t.get("amount", 0) for t in recent_txns]
            limit = 10000
            near_limit = [a for a in amounts if a >= limit * self.thresholds["structuring_threshold_ratio"] and a < limit]
            if len(near_limit) >= 3:
                confidence = min(1.0, len(near_limit) / 5)
                total = sum(near_limit)
                triggered.append({
                    "rule": "structuring",
                    "description": f"{len(near_limit)} near-limit transactions totaling ${total:.2f} in {self.thresholds['structuring_window_minutes']} minutes",
                    "confidence": confidence,
                    "severity": "high"
                })
        return triggered

    def _check_rapid_movement(self, transaction):
        triggered = []
        account_id = transaction.get("account_id", "")
        current_time = self._parse_timestamp(transaction.get("timestamp", ""))
        account_txns = sorted(
            [t for t in self.transaction_history if t.get("account_id") == account_id],
            key=lambda x: self._parse_timestamp(x.get("timestamp", ""))
        )
        if len(account_txns) >= 2:
            last_txn = account_txns[-1]
            time_diff = (current_time - self._parse_timestamp(last_txn.get("timestamp", ""))).total_seconds() / 60
            if 0 < time_diff < self.thresholds["rapid_movement_minutes"]:
                last_amount = last_txn.get("amount", 0)
                current_amount = transaction.get("amount", 0)
                if last_amount > 0 and current_amount > 0:
                    ratio = current_amount / last_amount
                    if ratio > 0.8 or ratio < 0.25:
                        confidence = min(1.0, (self.thresholds["rapid_movement_minutes"] - time_diff) / self.thresholds["rapid_movement_minutes"])
                        triggered.append({
                            "rule": "rapid_movement",
                            "description": f"Rapid fund movement: ${last_amount:.2f} to ${current_amount:.2f} in {time_diff:.0f} minutes",
                            "confidence": confidence,
                            "severity": "high"
                        })
        return triggered

    def _check_behavioral_rules(self, transaction):
        triggered = []
        current_time = self._parse_timestamp(transaction.get("timestamp", ""))
        hour = current_time.hour
        if self.thresholds["time_anomaly_start_hour"] <= hour <= self.thresholds["time_anomaly_end_hour"]:
            account_id = transaction.get("account_id", "")
            account_txns = [t for t in self.transaction_history if t.get("account_id") == account_id]
            if account_txns:
                normal_hours = [self._parse_timestamp(t.get("timestamp", "")).hour for t in account_txns]
                normal_ratio = sum(1 for h in normal_hours
                                   if not (self.thresholds["time_anomaly_start_hour"] <= h <= self.thresholds["time_anomaly_end_hour"])) / len(normal_hours)
                if normal_ratio > 0.8:
                    confidence = 0.5 + (normal_ratio - 0.8) * 2.5
                    triggered.append({
                        "rule": "time_anomaly",
                        "description": f"Transaction at unusual hour {hour}:00 (account typically active during normal hours)",
                        "confidence": min(1.0, confidence),
                        "severity": "medium"
                    })
        current_lat = transaction.get("latitude")
        current_lon = transaction.get("longitude")
        account_id = transaction.get("account_id", "")
        if current_lat is not None and current_lon is not None and account_id in self.geographic_history:
            last_geo = self.geographic_history[account_id]
            last_time = self._parse_timestamp(last_geo.get("timestamp", ""))
            time_diff_hours = (current_time - last_time).total_seconds() / 3600
            if 0 < time_diff_hours < 24:
                distance = self._haversine_distance(
                    last_geo["latitude"], last_geo["longitude"],
                    current_lat, current_lon
                )
                speed = distance / time_diff_hours if time_diff_hours > 0 else 0
                if speed > self.thresholds["geo_impossible_speed_kmh"]:
                    confidence = min(1.0, speed / (self.thresholds["geo_impossible_speed_kmh"] * 2))
                    triggered.append({
                        "rule": "geo_impossible",
                        "description": f"Impossible travel: {distance:.0f}km in {time_diff_hours:.1f}h ({speed:.0f} km/h)",
                        "confidence": confidence,
                        "severity": "high"
                    })
            self.geographic_history[account_id] = {
                "latitude": current_lat,
                "longitude": current_lon,
                "timestamp": current_time.isoformat()
            }
        elif current_lat is not None and current_lon is not None:
            self.geographic_history[account_id] = {
                "latitude": current_lat,
                "longitude": current_lon,
                "timestamp": current_time.isoformat()
            }
        return triggered

    def _check_device_rules(self, transaction):
        triggered = []
        device_id = transaction.get("device_id", "")
        account_id = transaction.get("account_id", "")
        if device_id and account_id:
            if account_id in self.device_history:
                last_device = self.device_history[account_id]["device_id"]
                last_time = self._parse_timestamp(self.device_history[account_id]["timestamp"])
                time_diff = (current_time := self._parse_timestamp(transaction.get("timestamp", "")) - last_time).total_seconds() / 3600
                if device_id != last_device and time_diff < 24:
                    confidence = min(1.0, (24 - time_diff) / 24)
                    triggered.append({
                        "rule": "device_change",
                        "description": f"Device change from {last_device[:8]}... to {device_id[:8]}... within {time_diff:.1f}h",
                        "confidence": confidence,
                        "severity": "medium"
                    })
            self.device_history[account_id] = {
                "device_id": device_id,
                "timestamp": transaction.get("timestamp", datetime.now().isoformat())
            }
        return triggered

    def _check_network_rules(self, transaction):
        triggered = []
        sender = transaction.get("account_id", "")
        receiver = transaction.get("recipient_id", "")
        if not receiver:
            return triggered
        chain = [sender]
        current = receiver
        visited = {sender, receiver}
        for _ in range(self.thresholds["circular_chain_length"] - 1):
            next_txns = [t for t in self.transaction_history
                         if t.get("account_id") == current and t.get("recipient_id")]
            if not next_txns:
                break
            next_receiver = next_txns[-1].get("recipient_id", "")
            if next_receiver in visited:
                if next_receiver == sender:
                    chain.append(current)
                    confidence = min(1.0, len(chain) / self.thresholds["circular_chain_length"])
                    triggered.append({
                        "rule": "circular_transaction",
                        "description": f"Circular transaction chain detected: {' -> '.join(chain)} -> {sender}",
                        "confidence": confidence,
                        "severity": "high"
                    })
                break
            visited.add(next_receiver)
            chain.append(current)
            current = next_receiver
        account_id = transaction.get("account_id", "")
        account_txns = [t for t in self.transaction_history if t.get("account_id") == account_id]
        if account_txns:
            counterparties = set()
            for t in account_txns:
                if t.get("recipient_id"):
                    counterparties.add(t["recipient_id"])
            if len(counterparties) >= self.thresholds["mule_min_counterparties"]:
                incoming = sum(1 for t in self.transaction_history if t.get("recipient_id") == account_id)
                outgoing = len(account_txns)
                balance_ratio = min(incoming, outgoing) / max(incoming, outgoing) if max(incoming, outgoing) > 0 else 0
                if balance_ratio > 0.7 and len(counterparties) >= 8:
                    confidence = min(1.0, balance_ratio * (len(counterparties) / 10))
                    triggered.append({
                        "rule": "mule_pattern",
                        "description": f"Potential mule account: {len(counterparties)} counterparties, balance ratio {balance_ratio:.2f}",
                        "confidence": confidence,
                        "severity": "high"
                    })
        return triggered

    def _calculate_risk_score(self, triggered_rules):
        if not triggered_rules:
            return 0.0
        weighted_sum = 0.0
        for rule in triggered_rules:
            rule_name = rule["rule"]
            weight = self.rule_weights.get(rule_name, 0.05)
            confidence = rule["confidence"]
            weighted_sum += weight * confidence
        return min(1.0, weighted_sum)

    def _determine_action(self, risk_score):
        if risk_score >= 0.8:
            return "block"
        elif risk_score >= 0.5:
            return "review"
        elif risk_score >= 0.3:
            return "flag"
        else:
            return "approve"

    def _extract_risk_factors(self, triggered_rules):
        factors = []
        severity_order = {"high": 0, "medium": 1, "low": 2}
        sorted_rules = sorted(triggered_rules, key=lambda r: severity_order.get(r["severity"], 3))
        for rule in sorted_rules:
            factors.append({
                "factor": rule["rule"],
                "description": rule["description"],
                "severity": rule["severity"],
                "confidence": rule["confidence"]
            })
        return factors

    def score_transaction(self, transaction):
        current_time = self._parse_timestamp(transaction.get("timestamp", datetime.now().isoformat()))
        all_triggered = []
        all_triggered.extend(self._check_velocity_rules(transaction, current_time))
        all_triggered.extend(self._check_amount_rules(transaction))
        all_triggered.extend(self._check_structuring(transaction))
        all_triggered.extend(self._check_rapid_movement(transaction))
        all_triggered.extend(self._check_behavioral_rules(transaction))
        all_triggered.extend(self._check_device_rules(transaction))
        all_triggered.extend(self._check_network_rules(transaction))
        self.transaction_history.append(transaction)
        risk_score = self._calculate_risk_score(all_triggered)
        recommended_action = self._determine_action(risk_score)
        risk_factors = self._extract_risk_factors(all_triggered)
        return {
            "risk_score": round(risk_score, 4),
            "triggered_rules": all_triggered,
            "recommended_action": recommended_action,
            "risk_factors": risk_factors,
            "transaction_id": transaction.get("transaction_id", "unknown"),
            "timestamp": current_time.isoformat()
        }

    def batch_score(self, transactions):
        results = []
        for txn in transactions:
            results.append(self.score_transaction(txn))
        return results


def score_fraud(transaction, transaction_history=None):
    engine = FraudScoringEngine()
    if transaction_history:
        for hist_txn in transaction_history:
            engine.score_transaction(hist_txn)
    return engine.score_transaction(transaction)


if __name__ == "__main__":
    test_txn = {
        "transaction_id": "TXN001",
        "account_id": "ACC123",
        "amount": 9500.00,
        "timestamp": "2024-01-15T14:30:00",
        "recipient_id": "ACC456",
        "device_id": "DEV789",
        "latitude": 40.7128,
        "longitude": -74.0060
    }
    result = score_fraud(test_txn)
    print(f"Risk Score: {result['risk_score']}")
    print(f"Action: {result['recommended_action']}")
    print(f"Triggered Rules: {len(result['triggered_rules'])}")
